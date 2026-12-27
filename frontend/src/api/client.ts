import {
  mapAuditList,
  mapCompatibility,
  mapCorrectionContext,
  mapCorrectionDraft,
  mapRevisedMigration,
  mapConfigurationDetail,
  mapConfigurationList,
  mapDiscovery,
  mapExternalReview,
  mapIssue,
  mapIssueList,
  mapMappingReview,
  mapMeta,
  mapProfileList,
  mapRun,
  mapRunList,
} from './map.ts'
import { readAllPages } from './pages.ts'
import type {
  AuditEvent,
  IssuePhase,
  MigrationIssue,
  ResolutionStatus,
  Run,
  ServiceMeta,
  Severity,
  SourceDiscovery,
  ExternalReview,
  TargetProfile,
  ColumnMappingDocument,
  CompatibilityReport,
  ConfigurationDetail,
  ConfigurationSummary,
  MappingReview,
  CorrectionContext,
  CorrectionDraft,
  CorrectionItem,
  RevisedMigration,
} from '../types.ts'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
  }
}

export interface IssueQuery {
  phase?: IssuePhase
  severity?: Severity
  resolution?: ResolutionStatus
  search?: string
  limit?: number
  offset?: number
}

export interface IssuePage {
  items: MigrationIssue[]
  total: number
  limit: number
  offset: number
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function detailFrom(body: unknown, status: number): string {
  if (isRecord(body) && 'detail' in body) {
    const detail = body.detail
    if (typeof detail === 'string' && detail.trim().length > 0) {
      return detail
    }
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (isRecord(item) && typeof item.msg === 'string' && item.msg.trim().length > 0) {
          return [item.msg]
        }
        return []
      })
      if (messages.length > 0) {
        return messages.join(' ')
      }
    }
  }
  if (status === 0 || status === 502 || status === 503 || status === 504) {
    return 'The API could not be reached.'
  }
  return 'The request failed.'
}

async function request(path: string, init?: RequestInit): Promise<unknown> {
  let response: Response
  try {
    response = await fetch(path, init)
  } catch {
    throw new ApiError(0, 'The API could not be reached.')
  }

  const text = await response.text()
  let body: unknown = null
  if (text.length > 0) {
    try {
      body = JSON.parse(text) as unknown
    } catch {
      body = null
    }
  }

  if (!response.ok) {
    throw new ApiError(response.status, detailFrom(body, response.status))
  }
  return body
}

function issueQuery(query: IssueQuery): string {
  const params = new URLSearchParams()
  if (query.phase) {
    params.set('phase', query.phase)
  }
  if (query.severity) {
    params.set('severity', query.severity)
  }
  if (query.resolution) {
    params.set('resolution', query.resolution)
  }
  const search = query.search?.trim()
  if (search) {
    params.set('search', search)
  }
  if (query.limit !== undefined) {
    params.set('limit', String(query.limit))
  }
  if (query.offset !== undefined) {
    params.set('offset', String(query.offset))
  }
  const text = params.toString()
  return text.length > 0 ? `?${text}` : ''
}

export async function getMeta(): Promise<ServiceMeta> {
  return mapMeta(await request('/api/meta'))
}

export async function listProfiles(): Promise<TargetProfile[]> {
  return mapProfileList(await request('/api/profiles')).items
}

export async function listRuns(): Promise<Run[]> {
  return readAllPages(async (offset, limit) => {
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    })
    return mapRunList(await request(`/api/runs?${params}`))
  }, { key: (run) => run.id })
}

export async function getRun(runId: string): Promise<Run> {
  return mapRun(await request(`/api/runs/${encodeURIComponent(runId)}`))
}

export async function discoverSource(file: File): Promise<SourceDiscovery> {
  const body = new FormData()
  body.set('source', file, file.name)
  return mapDiscovery(await request('/api/source-discovery', { method: 'POST', body }))
}

function mappingBody(document: ColumnMappingDocument) {
  return {
    profile_id: document.profileId,
    profile_version: document.profileVersion,
    ignored_columns: document.ignoredColumns,
    fields: document.fields.map((field) => ({
      destination_field: field.destinationField,
      source_column: field.sourceColumn,
      absent: field.absent,
      date_format: field.dateFormat,
      codes_reviewed: field.codesReviewed,
      code_values: field.codeValues.map((item) => ({
        source_value: item.sourceValue,
        destination_value: item.destinationValue,
      })),
    })),
  }
}

function mappingPayload(document: ColumnMappingDocument): string {
  return JSON.stringify(mappingBody(document))
}

export interface ConfigurationWriteInput {
  name: string
  sourceHeaders: string[]
  originalHeaders: string[]
  columnMapping: ColumnMappingDocument
}

function configurationBody(input: ConfigurationWriteInput) {
  return {
    name: input.name,
    source_headers: input.sourceHeaders,
    original_headers: input.originalHeaders,
    column_mapping: mappingBody(input.columnMapping),
  }
}

export async function listConfigurations(): Promise<{ items: ConfigurationSummary[] }> {
  return mapConfigurationList(await request('/api/configurations'))
}

export async function getConfiguration(configurationId: string): Promise<ConfigurationDetail> {
  return mapConfigurationDetail(
    await request(`/api/configurations/${encodeURIComponent(configurationId)}`),
  )
}

export async function createConfiguration(input: ConfigurationWriteInput): Promise<ConfigurationDetail> {
  return mapConfigurationDetail(await request('/api/configurations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(configurationBody(input)),
  }))
}

export async function reviseConfiguration(
  configurationId: string,
  input: ConfigurationWriteInput,
): Promise<ConfigurationDetail> {
  return mapConfigurationDetail(await request(
    `/api/configurations/${encodeURIComponent(configurationId)}/revisions`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(configurationBody(input)),
    },
  ))
}

export async function duplicateConfiguration(
  configurationId: string,
  input: { name: string; revisionId?: string | null },
): Promise<ConfigurationDetail> {
  return mapConfigurationDetail(await request(
    `/api/configurations/${encodeURIComponent(configurationId)}/duplicate`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: input.name,
        revision_id: input.revisionId ?? null,
      }),
    },
  ))
}

export async function checkCompatibility(input: {
  configurationId: string
  file: File
  revisionId?: string | null
  profileId?: string | null
}): Promise<CompatibilityReport> {
  const body = new FormData()
  body.set('source', input.file, input.file.name)
  if (input.revisionId) {
    body.set('revision_id', input.revisionId)
  }
  if (input.profileId) {
    body.set('profile_id', input.profileId)
  }
  return mapCompatibility(await request(
    `/api/configurations/${encodeURIComponent(input.configurationId)}/compatibility`,
    { method: 'POST', body },
  ))
}

export async function reviewMapping(input: {
  profileId: string
  file: File
  columnMapping?: ColumnMappingDocument | null
}): Promise<MappingReview> {
  const body = new FormData()
  body.set('profile_id', input.profileId)
  body.set('source', input.file, input.file.name)
  if (input.columnMapping) {
    body.set('column_mapping', mappingPayload(input.columnMapping))
  }
  return mapMappingReview(await request('/api/mapping-review', { method: 'POST', body }))
}

export async function createRun(input: {
  name: string
  profileId: string
  file: File
  columnMapping?: ColumnMappingDocument | null
  configurationRevisionId?: string | null
  configurationConfirmed?: boolean
}): Promise<Run> {
  const body = new FormData()
  body.set('name', input.name)
  body.set('profile_id', input.profileId)
  body.set('source', input.file, input.file.name)
  if (input.columnMapping) {
    body.set('column_mapping', mappingPayload(input.columnMapping))
  }
  if (input.configurationRevisionId) {
    body.set('configuration_revision_id', input.configurationRevisionId)
    body.set('configuration_confirmed', input.configurationConfirmed ? 'true' : 'false')
  }
  return mapRun(await request('/api/runs', { method: 'POST', body }))
}

export async function migrateRun(runId: string): Promise<Run> {
  return mapRun(
    await request(`/api/runs/${encodeURIComponent(runId)}/migrate`, { method: 'POST' }),
  )
}

export async function verifyRun(runId: string): Promise<Run> {
  return mapRun(
    await request(`/api/runs/${encodeURIComponent(runId)}/verify`, { method: 'POST' }),
  )
}

function exportBody(file: File, mapping?: string): FormData {
  const body = new FormData()
  body.set('source', file, file.name)
  if (mapping !== undefined) {
    body.set('export_mapping', mapping)
  }
  return body
}

/** Preview an exported target CSV. Does not compare or store a result. */
export async function previewExternalComparison(runId: string, file: File): Promise<SourceDiscovery> {
  return mapDiscovery(
    await request(`/api/runs/${encodeURIComponent(runId)}/external-comparison/preview`, {
      method: 'POST',
      body: exportBody(file),
    }),
  )
}

/** Check an explicit export mapping. Suggestions are not applied. */
export async function reviewExternalComparison(
  runId: string,
  file: File,
  mapping: string,
): Promise<ExternalReview> {
  return mapExternalReview(
    await request(`/api/runs/${encodeURIComponent(runId)}/external-comparison/review`, {
      method: 'POST',
      body: exportBody(file, mapping),
    }),
  )
}

/** Compare an exported CSV with the stored expectation. Returns the updated run. */
export async function compareExternalTarget(
  runId: string,
  file: File,
  mapping: string,
): Promise<Run> {
  return mapRun(
    await request(`/api/runs/${encodeURIComponent(runId)}/external-comparison`, {
      method: 'POST',
      body: exportBody(file, mapping),
    }),
  )
}

/** One issue page. Complete lists are assembled with readAllPages. */
export async function listIssues(runId: string, query: IssueQuery = {}): Promise<IssuePage> {
  return mapIssueList(
    await request(`/api/runs/${encodeURIComponent(runId)}/issues${issueQuery(query)}`),
  )
}

export function issueExportPath(runId: string, query: IssueQuery = {}): string {
  return `/api/runs/${encodeURIComponent(runId)}/export${issueQuery({
    phase: query.phase,
    severity: query.severity,
    resolution: query.resolution,
    search: query.search,
  })}`
}

export async function listAudit(runId: string): Promise<AuditEvent[]> {
  return mapAuditList(await request(`/api/runs/${encodeURIComponent(runId)}/audit`)).items
}

/** Download every stored issue matching the filters, not one page. */
export async function downloadIssues(runId: string, query: IssueQuery = {}): Promise<void> {
  const path = issueExportPath(runId, query)
  let response: Response
  try {
    response = await fetch(path)
  } catch {
    throw new ApiError(0, 'The API could not be reached.')
  }
  if (!response.ok) {
    const text = await response.text()
    let body: unknown = null
    if (text.length > 0) {
      try {
        body = JSON.parse(text) as unknown
      } catch {
        body = null
      }
    }
    throw new ApiError(response.status, detailFrom(body, response.status))
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${runId}-issues.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export async function getCorrectionDraft(runId: string): Promise<CorrectionDraft> {
  return mapCorrectionDraft(await request(`/api/runs/${encodeURIComponent(runId)}/corrections`))
}

export async function saveCorrectionDraft(
  runId: string,
  expectedGeneration: number,
  items: CorrectionItem[],
): Promise<CorrectionDraft> {
  return mapCorrectionDraft(
    await request(`/api/runs/${encodeURIComponent(runId)}/corrections`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_generation: expectedGeneration,
        items: items.map((item) => ({
          record_number: item.recordNumber,
          field_name: item.fieldName,
          original_value: item.originalValue,
          corrected_value: item.correctedValue,
          reason: item.reason,
        })),
      }),
    }),
  )
}

export async function createRevisedRun(
  runId: string,
  generation: number,
): Promise<RevisedMigration> {
  return mapRevisedMigration(
    await request(`/api/runs/${encodeURIComponent(runId)}/revised-runs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ generation }),
    }),
  )
}

export async function getCorrectionContext(
  runId: string,
  issueId: string,
): Promise<CorrectionContext> {
  const params = new URLSearchParams({ issue_id: issueId })
  return mapCorrectionContext(
    await request(`/api/runs/${encodeURIComponent(runId)}/correction-context?${params}`),
  )
}

export async function updateIssue(
  issueId: string,
  change: { resolution?: ResolutionStatus; note?: string },
): Promise<MigrationIssue> {
  return mapIssue(
    await request(`/api/issues/${encodeURIComponent(issueId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(change),
    }),
  )
}
