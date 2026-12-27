import type {
  IssuePhase,
  LoadingIssue,
  MigrationIssue,
  MigrationMetrics,
  ReadinessIssue,
  ResolutionStatus,
  Run,
  RunStatus,
  DiscoveredColumn,
  DiscoverySampleRow,
  ObservedType,
  ServiceMeta,
  Severity,
  SourceDiscovery,
  TargetProfile,
  ColumnMappingDocument,
  CompatibilityReport,
  ConfigurationDetail,
  ConfigurationRevision,
  ConfigurationSummary,
  FieldDifference,
  MappingCodeInventory,
  MappingDestinationField,
  MappingFieldDocument,
  MappingReview,
  RevisionDifference,
  MappingSuggestion,
  TransformationIssue,
  AuditEvent,
  AuditEventType,
  AuditValue,
  ExternalComparison,
  ExternalComparisonAttempt,
  ExternalComparisonIssue,
  ExternalFieldRule,
  ExternalRepresentation,
  ExternalReview,
  ExternalSuggestion,
  CorrectionContext,
  CorrectionDraft,
  CorrectionItem,
  RevisedMigration,
  RevisedRunLink,
  SourceCell,
  VerificationAttempt,
  VerificationFinding,
  VerificationIssue,
  VerificationMetrics,
  VerificationMode,
  VerificationStatus,
} from '../types.ts'

export class MapError extends Error {
  constructor(field: string, detail: string) {
    super(`Could not read ${field}: ${detail}`)
    this.name = 'MapError'
  }
}

const RUN_STATUSES: readonly RunStatus[] = [
  'created',
  'readiness-blocked',
  'ready-to-migrate',
  'transformed',
  'migrated',
  'failed',
]

const VERIFICATION_STATUSES: readonly VerificationStatus[] = [
  'not-run',
  'passed',
  'issues-found',
  'verification-failed',
]

const VERIFICATION_MODES: readonly VerificationMode[] = ['independent', 'demonstration']

const ISSUE_PHASES: readonly IssuePhase[] = [
  'readiness',
  'transformation',
  'loading',
  'verification',
  'external-comparison',
]

const FINDINGS: readonly VerificationFinding[] = ['missing', 'unexpected', 'changed']

const SEVERITIES: readonly Severity[] = ['high', 'medium', 'low']

const RESOLUTIONS: readonly ResolutionStatus[] = [
  'unreviewed',
  'confirmed-defect',
  'false-positive',
  'accepted',
]

const OBSERVED_TYPES: readonly ObservedType[] = [
  'empty',
  'integer',
  'decimal',
  'date',
  'boolean',
  'text',
]

const AUDIT_EVENTS: readonly AuditEventType[] = [
  'run_created',
  'readiness_completed',
  'migration_completed',
  'verification_attempted',
  'resolution_changed',
  'correction_draft_saved',
  'revised_run_created',
  'external_comparison_attempted',
]

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function readRecord(value: unknown, field: string): Record<string, unknown> {
  if (!isRecord(value)) {
    throw new MapError(field, 'expected an object')
  }
  return value
}

function readStringOrNull(record: Record<string, unknown>, field: string): string | null {
  if (!(field in record)) {
    throw new MapError(field, 'expected a string or null')
  }
  if (record[field] === null) {
    return null
  }
  return readString(record, field)
}

function readNullableString(record: Record<string, unknown>, field: string): string | null {
  if (!(field in record) || record[field] === null) {
    return null
  }
  return readString(record, field)
}

function readNullableNumber(record: Record<string, unknown>, field: string): number | null {
  if (!(field in record) || record[field] === null) {
    return null
  }
  return readNumber(record, field)
}

function readString(record: Record<string, unknown>, field: string): string {
  const value = record[field]
  if (typeof value !== 'string') {
    throw new MapError(field, 'expected a string')
  }
  return value
}

function readNumber(record: Record<string, unknown>, field: string): number {
  const value = record[field]
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new MapError(field, 'expected a number')
  }
  return value
}

function readStringList(record: Record<string, unknown>, field: string): string[] {
  const value = record[field]
  if (!Array.isArray(value) || value.some((item) => typeof item !== 'string')) {
    throw new MapError(field, 'expected a list of strings')
  }
  return value
}

function readBoolean(record: Record<string, unknown>, field: string): boolean {
  const value = record[field]
  if (typeof value !== 'boolean') {
    throw new MapError(field, 'expected a boolean')
  }
  return value
}

function readEnum<T extends string>(
  record: Record<string, unknown>,
  field: string,
  allowed: readonly T[],
): T {
  const value = readString(record, field)
  if (!allowed.includes(value as T)) {
    throw new MapError(field, `expected one of ${allowed.join(', ')}`)
  }
  return value as T
}

function readOptionalString(
  record: Record<string, unknown>,
  field: string,
): string | undefined {
  if (!(field in record) || record[field] === null) {
    return undefined
  }
  return readString(record, field)
}

function mapMetrics(value: unknown): MigrationMetrics {
  const record = readRecord(value, 'metrics')
  return {
    recordsRead: readNumber(record, 'records_read'),
    readinessRejected: readNumber(record, 'readiness_rejected'),
    transformationRejected: readNumber(record, 'transformation_rejected'),
    blockedAtLoad: readNumber(record, 'blocked_at_load'),
    loaded: readNumber(record, 'loaded'),
  }
}

function mapVerification(value: unknown): VerificationMetrics | null {
  if (value === null || value === undefined) {
    return null
  }
  const record = readRecord(value, 'verification')
  return {
    expectedRecords: readNumber(record, 'expected_records'),
    targetRecordsFound: readNumber(record, 'target_records_found'),
    matching: readNumber(record, 'matching'),
    missing: readNumber(record, 'missing'),
    unexpected: readNumber(record, 'unexpected'),
    changed: readNumber(record, 'changed'),
  }
}

function mapAttempt(value: unknown, index: number): VerificationAttempt {
  const record = readRecord(value, `verification_attempts[${index}]`)
  return {
    attemptedAt: readString(record, 'attempted_at'),
    outcome: readEnum(record, 'outcome', VERIFICATION_STATUSES),
    summary: readString(record, 'summary'),
  }
}

export function mapRun(value: unknown): Run {
  const record = readRecord(value, 'run')
  const attempts = record.verification_attempts
  if (attempts !== undefined && !Array.isArray(attempts)) {
    throw new MapError('verification_attempts', 'expected a list')
  }

  if (!('source_file_name' in record)) {
    throw new MapError('source_file_name', 'expected a string or null')
  }
  const sourceFileName = record.source_file_name
  if (sourceFileName !== null && typeof sourceFileName !== 'string') {
    throw new MapError('source_file_name', 'expected a string or null')
  }

  return {
    id: readString(record, 'id'),
    name: readString(record, 'name'),
    status: readEnum(record, 'status', RUN_STATUSES),
    createdAt: readString(record, 'created_at'),
    sourceFileName,
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    engineVersion: readString(record, 'engine_version'),
    metrics: mapMetrics(record.metrics),
    verificationStatus: readEnum(record, 'verification_status', VERIFICATION_STATUSES),
    verification: mapVerification(record.verification),
    verificationAttempts: (attempts ?? []).map((attempt, index) => mapAttempt(attempt, index)),
    errorMessage: readOptionalString(record, 'error_message'),
    verificationError: readOptionalString(record, 'verification_error'),
    verificationAvailable: readBoolean(record, 'verification_available'),
    verificationMode: readEnum(record, 'verification_mode', VERIFICATION_MODES),
    configurationId: readNullableString(record, 'configuration_id'),
    configurationRevisionId: readNullableString(record, 'configuration_revision_id'),
    configurationRevisionNumber: readNullableNumber(record, 'configuration_revision_number'),
    configurationContentHash: readNullableString(record, 'configuration_content_hash'),
    revisedFromRunId: readNullableString(record, 'revised_from_run_id'),
    revisedInputId: readNullableString(record, 'revised_input_id'),
    correctionGeneration: readNullableNumber(record, 'correction_generation'),
    externalComparison: mapExternalComparison(record.external_comparison),
  }
}

function mapExternalComparison(value: unknown): ExternalComparison {
  const record = readRecord(value, 'external_comparison')
  const attempts = record.attempts
  if (!Array.isArray(attempts)) {
    throw new MapError('external_comparison.attempts', 'expected a list')
  }
  return {
    latestAttempt: mapOptionalAttempt(record.latest_attempt, 'external_comparison.latest_attempt'),
    lastCompleted: mapOptionalAttempt(record.last_completed, 'external_comparison.last_completed'),
    attempts: attempts.map((item, index) => mapExternalAttempt(item, `external_comparison.attempts[${index}]`)),
  }
}

function mapOptionalAttempt(value: unknown, field: string): ExternalComparisonAttempt | null {
  if (value === null) return null
  return mapExternalAttempt(value, field)
}

function mapExternalAttempt(value: unknown, field: string): ExternalComparisonAttempt {
  const record = readRecord(value, field)
  const source = readString(record, 'comparison_source')
  if (source !== 'external-csv') {
    throw new MapError(`${field}.comparison_source`, 'expected external-csv')
  }
  return {
    attemptedAt: readString(record, 'attempted_at'),
    outcome: readEnum(record, 'outcome', VERIFICATION_STATUSES),
    summary: readString(record, 'summary'),
    fileName: readString(record, 'file_name'),
    byteSize: readNumber(record, 'byte_size'),
    contentHash: readString(record, 'content_hash'),
    mappingHash: readString(record, 'mapping_hash'),
    snapshotContentHash: readNullableString(record, 'snapshot_content_hash'),
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    keyField: readString(record, 'key_field'),
    comparisonSource: 'external-csv',
    representation: mapRepresentation(record.representation, field),
    metrics: mapVerification(record.metrics),
  }
}

function mapRepresentation(value: unknown, field: string): ExternalRepresentation {
  const record = readRecord(value, `${field}.representation`)
  const fields = record.fields
  const ignored = record.ignored_columns
  if (!Array.isArray(fields)) throw new MapError(`${field}.fields`, 'expected a list')
  if (!Array.isArray(ignored) || !ignored.every((item) => typeof item === 'string')) {
    throw new MapError(`${field}.ignored_columns`, 'expected a list of strings')
  }
  return {
    emptyIsNull: readBoolean(record, 'empty_is_null'),
    nullToken: readNullableString(record, 'null_token'),
    ignoredColumns: ignored,
    fields: fields.map((item, index) => mapExternalField(item, `${field}.fields[${index}]`)),
  }
}

function mapExternalField(value: unknown, field: string): ExternalFieldRule {
  const record = readRecord(value, field)
  return {
    destinationField: readString(record, 'destination_field'),
    sourceColumn: readNullableString(record, 'source_column'),
    absent: readBoolean(record, 'absent'),
    dateFormat: readNullableString(record, 'date_format'),
  }
}

export function mapExternalReview(value: unknown): ExternalReview {
  const record = readRecord(value, 'external_review')
  const errors = record.errors
  const suggestions = record.suggestions
  if (!Array.isArray(errors) || !errors.every((item) => typeof item === 'string')) {
    throw new MapError('errors', 'expected a list of strings')
  }
  if (!Array.isArray(suggestions)) {
    throw new MapError('suggestions', 'expected a list')
  }
  const formats = record.date_formats
  if (!Array.isArray(formats) || !formats.every((item) => typeof item === 'string')) {
    throw new MapError('date_formats', 'expected a list of strings')
  }
  return {
    accepted: readBoolean(record, 'accepted'),
    errors,
    suggestions: suggestions.map((item, index) => mapExternalSuggestion(item, index)),
    headers: readStringList(record, 'headers'),
    originalHeaders: readStringList(record, 'original_headers'),
    recordCount: readNumber(record, 'record_count'),
    byteSize: readNumber(record, 'byte_size'),
    contentHash: readString(record, 'content_hash'),
    mappingHash: readNullableString(record, 'mapping_hash'),
    representation: record.representation === null
      ? null
      : mapRepresentation(record.representation, 'external_review'),
    dateFormats: formats,
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    keyField: readString(record, 'key_field'),
  }
}

function mapExternalSuggestion(value: unknown, index: number): ExternalSuggestion {
  const record = readRecord(value, `suggestions[${index}]`)
  return {
    destinationField: readString(record, 'destination_field'),
    sourceColumn: readString(record, 'source_column'),
    reason: readString(record, 'reason'),
  }
}

export function mapProfile(value: unknown): TargetProfile {
  const record = readRecord(value, 'profile')
  return {
    id: readString(record, 'id'),
    name: readString(record, 'name'),
    version: readString(record, 'version'),
    entity: readString(record, 'entity'),
    inputContract: readString(record, 'input_contract'),
    outputContract: readString(record, 'output_contract'),
    keyField: readString(record, 'key_field'),
    fieldCount: readNumber(record, 'field_count'),
    readinessCheckCount: readNumber(record, 'readiness_check_count'),
    outputCheckCount: readNumber(record, 'output_check_count'),
    sourceFields: readStringList(record, 'source_fields'),
    targetFields: readTargetFields(record.target_fields),
  }
}

function readTargetFields(value: unknown): TargetProfile['targetFields'] {
  if (!Array.isArray(value)) {
    throw new MapError('target_fields', 'expected a list')
  }
  return value.map((item, index) => {
    const record = readRecord(item, `target_fields[${index}]`)
    const allowed = record.allowed_values
    return {
      name: readString(record, 'name'),
      typeName: readString(record, 'type'),
      required: readBoolean(record, 'required'),
      maxLength: readNullableNumber(record, 'max_length'),
      allowedValues: allowed === null ? null : readStringList(record, 'allowed_values'),
    }
  })
}

function mapDiscoveredColumn(value: unknown, index: number): DiscoveredColumn {
  const record = readRecord(value, `columns[${index}]`)
  return {
    name: readString(record, 'name'),
    originalName: readString(record, 'original_name'),
    columnIndex: readNumber(record, 'column_index'),
    nonEmptyCount: readNumber(record, 'non_empty_count'),
    emptyCount: readNumber(record, 'empty_count'),
    distinctCount: readNumber(record, 'distinct_count'),
    maxLength: readNumber(record, 'max_length'),
    observedType: readEnum(record, 'observed_type', OBSERVED_TYPES),
    suggestion: readString(record, 'suggestion'),
    examples: readStringList(record, 'examples'),
  }
}

function mapSampleRow(value: unknown, index: number): DiscoverySampleRow {
  const record = readRecord(value, `sample_rows[${index}]`)
  return {
    recordNumber: readNumber(record, 'record_number'),
    sourceLine: readNumber(record, 'source_line'),
    values: readStringList(record, 'values'),
  }
}

export function mapDiscovery(value: unknown): SourceDiscovery {
  const record = readRecord(value, 'source_discovery')
  const columns = record.columns
  const sampleRows = record.sample_rows
  if (!Array.isArray(columns) || !Array.isArray(sampleRows)) {
    throw new MapError('source_discovery', 'expected column and sample lists')
  }
  return {
    byteSize: readNumber(record, 'byte_size'),
    recordCount: readNumber(record, 'record_count'),
    headers: readStringList(record, 'headers'),
    originalHeaders: readStringList(record, 'original_headers'),
    columns: columns.map((item, index) => mapDiscoveredColumn(item, index)),
    sampleRows: sampleRows.map((item, index) => mapSampleRow(item, index)),
    sampleRowLimit: readNumber(record, 'sample_row_limit'),
    exampleLimit: readNumber(record, 'example_limit'),
    previewTruncated: readBoolean(record, 'preview_truncated'),
  }
}

function mapMappingFieldInfo(value: unknown, index: number): MappingDestinationField {
  const record = readRecord(value, `destination_fields[${index}]`)
  const allowed = record.allowed_values
  if (allowed !== null && (!Array.isArray(allowed) || allowed.some((item) => typeof item !== 'string'))) {
    throw new MapError(`destination_fields[${index}].allowed_values`, 'expected a list of strings or null')
  }
  const maxLength = record.max_length
  if (maxLength !== null && (typeof maxLength !== 'number' || !Number.isFinite(maxLength))) {
    throw new MapError(`destination_fields[${index}].max_length`, 'expected a number or null')
  }
  return {
    name: readString(record, 'name'),
    required: readBoolean(record, 'required'),
    businessKey: readBoolean(record, 'business_key'),
    typeName: readString(record, 'type_name'),
    maxLength,
    allowedValues: allowed,
    operation: readString(record, 'operation'),
  }
}

function mapSuggestion(value: unknown, index: number): MappingSuggestion {
  const record = readRecord(value, `suggestions[${index}]`)
  return {
    destinationField: readString(record, 'destination_field'),
    sourceColumn: readString(record, 'source_column'),
    reason: readString(record, 'reason'),
  }
}

function mapCodeInventory(value: unknown, index: number): MappingCodeInventory {
  const record = readRecord(value, `code_values[${index}]`)
  return {
    sourceColumn: readString(record, 'source_column'),
    values: readStringList(record, 'values'),
    distinctCount: readNumber(record, 'distinct_count'),
    truncated: readBoolean(record, 'truncated'),
  }
}

function mapMappingFieldDocument(value: unknown, index: number): MappingFieldDocument {
  const record = readRecord(value, `fields[${index}]`)
  const codes = record.code_values
  if (!Array.isArray(codes)) {
    throw new MapError(`fields[${index}].code_values`, 'expected a list')
  }
  return {
    destinationField: readString(record, 'destination_field'),
    sourceColumn: readStringOrNull(record, 'source_column'),
    absent: readBoolean(record, 'absent'),
    dateFormat: readStringOrNull(record, 'date_format'),
    codesReviewed: readBoolean(record, 'codes_reviewed'),
    codeValues: codes.map((item, codeIndex) => {
      const code = readRecord(item, `fields[${index}].code_values[${codeIndex}]`)
      return {
        sourceValue: readString(code, 'source_value'),
        destinationValue: readString(code, 'destination_value'),
      }
    }),
  }
}

export function mapColumnMapping(value: unknown): ColumnMappingDocument {
  const record = readRecord(value, 'column_mapping')
  const fields = record.fields
  if (!Array.isArray(fields)) {
    throw new MapError('fields', 'expected a list')
  }
  return {
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    ignoredColumns: readStringList(record, 'ignored_columns'),
    fields: fields.map((item, index) => mapMappingFieldDocument(item, index)),
  }
}

function mapFieldDifference(value: unknown, index: number): FieldDifference {
  const record = readRecord(value, `field_changes[${index}]`)
  return {
    destinationField: readString(record, 'destination_field'),
    aspect: readString(record, 'aspect'),
    previous: readString(record, 'previous'),
    current: readString(record, 'current'),
  }
}

function mapRevisionDifference(value: unknown): RevisionDifference {
  const record = readRecord(value, 'difference_from_previous')
  const changes = record.field_changes
  if (!Array.isArray(changes)) {
    throw new MapError('field_changes', 'expected a list')
  }
  return {
    previousRevisionId: readStringOrNull(record, 'previous_revision_id'),
    nameChanged: readBoolean(record, 'name_changed'),
    contentChanged: readBoolean(record, 'content_changed'),
    headersAdded: readStringList(record, 'headers_added'),
    headersRemoved: readStringList(record, 'headers_removed'),
    headerOrderChanged: readBoolean(record, 'header_order_changed'),
    originalHeadersChanged: readBoolean(record, 'original_headers_changed'),
    ignoredAdded: readStringList(record, 'ignored_added'),
    ignoredRemoved: readStringList(record, 'ignored_removed'),
    fieldChanges: changes.map((item, index) => mapFieldDifference(item, index)),
  }
}

function mapConfigurationRevision(value: unknown, index: number): ConfigurationRevision {
  const record = readRecord(value, `revisions[${index}]`)
  return {
    id: readString(record, 'id'),
    configurationId: readString(record, 'configuration_id'),
    revisionNumber: readNumber(record, 'revision_number'),
    name: readString(record, 'name'),
    createdAt: readString(record, 'created_at'),
    contentHash: readString(record, 'content_hash'),
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    sourceHeaders: readStringList(record, 'source_headers'),
    originalHeaders: readStringList(record, 'original_headers'),
    columnMapping: mapColumnMapping(record.column_mapping),
    parentRevisionId: readStringOrNull(record, 'parent_revision_id'),
    copiedFromRevisionId: readStringOrNull(record, 'copied_from_revision_id'),
    differenceFromPrevious: mapRevisionDifference(record.difference_from_previous),
  }
}

export function mapConfigurationDetail(value: unknown): ConfigurationDetail {
  const record = readRecord(value, 'configuration')
  const revisions = record.revisions
  if (!Array.isArray(revisions)) {
    throw new MapError('revisions', 'expected a list')
  }
  return {
    id: readString(record, 'id'),
    createdAt: readString(record, 'created_at'),
    revisions: revisions.map((item, index) => mapConfigurationRevision(item, index)),
  }
}

export function mapConfigurationList(value: unknown): { items: ConfigurationSummary[] } {
  const record = readRecord(value, 'configurations')
  if (!Array.isArray(record.items)) {
    throw new MapError('items', 'expected a list')
  }
  return {
    items: record.items.map((item, index) => {
      const row = readRecord(item, `items[${index}]`)
      return {
        id: readString(row, 'id'),
        name: readString(row, 'name'),
        createdAt: readString(row, 'created_at'),
        latestRevisionId: readString(row, 'latest_revision_id'),
        latestRevisionNumber: readNumber(row, 'latest_revision_number'),
        latestRevisedAt: readString(row, 'latest_revised_at'),
        contentHash: readString(row, 'content_hash'),
        profileId: readString(row, 'profile_id'),
        profileVersion: readString(row, 'profile_version'),
      }
    }),
  }
}

export function mapCompatibility(value: unknown): CompatibilityReport {
  const record = readRecord(value, 'compatibility')
  const errors = record.errors
  if (!Array.isArray(errors) || errors.some((item) => typeof item !== 'string')) {
    throw new MapError('errors', 'expected a list of strings')
  }
  return {
    configurationId: readString(record, 'configuration_id'),
    revisionId: readString(record, 'revision_id'),
    revisionNumber: readNumber(record, 'revision_number'),
    contentHash: readString(record, 'content_hash'),
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    compatible: readBoolean(record, 'compatible'),
    headers: readStringList(record, 'headers'),
    originalHeaders: readStringList(record, 'original_headers'),
    missingColumns: readStringList(record, 'missing_columns'),
    unexpectedColumns: readStringList(record, 'unexpected_columns'),
    errors,
  }
}

export function mapMappingReview(value: unknown): MappingReview {
  const record = readRecord(value, 'mapping_review')
  const fields = record.destination_fields
  const suggestions = record.suggestions
  const codes = record.code_values
  const formats = record.date_formats
  if (!Array.isArray(fields) || !Array.isArray(suggestions) || !Array.isArray(codes) || !Array.isArray(formats)) {
    throw new MapError('mapping_review', 'expected field, suggestion, code, and format lists')
  }
  const validation = readRecord(record.validation, 'validation')
  const errors = validation.errors
  if (!Array.isArray(errors) || errors.some((item) => typeof item !== 'string')) {
    throw new MapError('validation.errors', 'expected a list of strings')
  }
  return {
    profileId: readString(record, 'profile_id'),
    profileVersion: readString(record, 'profile_version'),
    headers: readStringList(record, 'headers'),
    originalHeaders: readStringList(record, 'original_headers'),
    recordCount: readNumber(record, 'record_count'),
    destinationFields: fields.map((item, index) => mapMappingFieldInfo(item, index)),
    dateFormats: formats.map((item, index) => {
      if (typeof item !== 'string') {
        throw new MapError(`date_formats[${index}]`, 'expected a string')
      }
      return item
    }),
    suggestions: suggestions.map((item, index) => mapSuggestion(item, index)),
    codeValues: codes.map((item, index) => mapCodeInventory(item, index)),
    validation: {
      accepted: readBoolean(validation, 'accepted'),
      errors,
    },
  }
}

export function mapMeta(value: unknown): ServiceMeta {
  const record = readRecord(value, 'meta')
  return {
    engineVersion: readString(record, 'engine_version'),
    maxFileSizeMb: readNumber(record, 'max_file_size_mb'),
    maxRows: readNumber(record, 'max_rows'),
    maxDiscoveryColumns: readNumber(record, 'max_discovery_columns'),
  }
}

function mapIssueBase(record: Record<string, unknown>) {
  return {
    id: readString(record, 'id'),
    runId: readString(record, 'run_id'),
    recordKey: readString(record, 'record_key'),
    checkId: readString(record, 'check_id'),
    checkName: readString(record, 'check_name'),
    explanation: readString(record, 'explanation'),
    severity: readEnum(record, 'severity', SEVERITIES),
    resolution: readEnum(record, 'resolution', RESOLUTIONS),
    note: readString(record, 'note'),
    field: readString(record, 'field'),
    recordNumber: readNullableNumber(record, 'record_number'),
    sourceLine: readNullableNumber(record, 'source_line'),
  }
}

export function mapIssue(value: unknown): MigrationIssue {
  const record = readRecord(value, 'issue')
  const phase = readEnum(record, 'phase', ISSUE_PHASES)
  const base = mapIssueBase(record)

  if (phase === 'readiness') {
    const issue: ReadinessIssue = {
      ...base,
      phase,
      sourceValue: readString(record, 'source_value'),
    }
    return issue
  }
  if (phase === 'transformation') {
    const issue: TransformationIssue = {
      ...base,
      phase,
      sourceValue: readString(record, 'source_value'),
      outputConstraint: readString(record, 'output_constraint'),
    }
    return issue
  }
  if (phase === 'loading') {
    const issue: LoadingIssue = {
      ...base,
      phase,
      databaseConstraint: readString(record, 'database_constraint'),
      attemptedValue: readString(record, 'attempted_value'),
    }
    return issue
  }
  if (phase === 'verification' || phase === 'external-comparison') {
    const compared = {
      ...base,
      phase,
      finding: readEnum(record, 'finding', FINDINGS),
      expectedValue: readString(record, 'expected_value'),
      foundValue: readString(record, 'found_value'),
      current: readBoolean(record, 'current'),
    }
    return phase === 'verification'
      ? (compared as VerificationIssue)
      : (compared as ExternalComparisonIssue)
  }
  throw new MapError('phase', 'expected a known issue phase')
}

function readAuditValue(value: unknown, field: string): AuditValue {
  if (value === null || typeof value === 'string') {
    return value
  }
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value
  }
  if (Array.isArray(value) && value.every((item) => typeof item === 'string')) {
    return value
  }
  throw new MapError(field, 'expected a string, number, null, or list of strings')
}

function readAuditValues(
  record: Record<string, unknown>,
  field: string,
): Record<string, AuditValue> | null {
  if (!(field in record) || record[field] === null) {
    return null
  }
  const value = readRecord(record[field], field)
  return Object.fromEntries(
    Object.entries(value).map(([key, item]) => [key, readAuditValue(item, `${field}.${key}`)]),
  )
}

export function mapAuditEvent(value: unknown): AuditEvent {
  const record = readRecord(value, 'audit_event')
  const issueId = record.issue_id
  if (issueId !== null && typeof issueId !== 'string') {
    throw new MapError('issue_id', 'expected a string or null')
  }
  return {
    id: readNumber(record, 'id'),
    occurredAt: readString(record, 'occurred_at'),
    eventType: readEnum(record, 'event_type', AUDIT_EVENTS),
    runId: readString(record, 'run_id'),
    issueId,
    summary: readString(record, 'summary'),
    previousValues: readAuditValues(record, 'previous_values'),
    newValues: readAuditValues(record, 'new_values'),
  }
}

export function mapAuditList(value: unknown): { items: AuditEvent[] } {
  const record = readRecord(value, 'audit_events')
  if (!Array.isArray(record.items)) {
    throw new MapError('items', 'expected a list')
  }
  return { items: record.items.map((item) => mapAuditEvent(item)) }
}

export function mapRunList(value: unknown): {
  items: Run[]
  total: number
  limit: number
  offset: number
} {
  const record = readRecord(value, 'runs')
  if (!Array.isArray(record.items)) {
    throw new MapError('items', 'expected a list')
  }
  return {
    items: record.items.map((item) => mapRun(item)),
    total: readNumber(record, 'total'),
    limit: readNumber(record, 'limit'),
    offset: readNumber(record, 'offset'),
  }
}

function mapCorrectionItem(value: unknown, index: number): CorrectionItem {
  const record = readRecord(value, `corrections[${index}]`)
  return {
    recordNumber: readNumber(record, 'record_number'),
    sourceLine: readNumber(record, 'source_line'),
    fieldName: readString(record, 'field_name'),
    originalValue: readString(record, 'original_value'),
    correctedValue: readString(record, 'corrected_value'),
    reason: readString(record, 'reason'),
  }
}

function mapRevisedLink(value: unknown, index: number): RevisedRunLink {
  const record = readRecord(value, `revised_runs[${index}]`)
  return {
    generation: readNumber(record, 'generation'),
    revisedRunId: readString(record, 'revised_run_id'),
    revisedInputId: readString(record, 'revised_input_id'),
    contentHash: readString(record, 'content_hash'),
  }
}

export function mapCorrectionDraft(value: unknown): CorrectionDraft {
  const record = readRecord(value, 'correction_draft')
  if (!Array.isArray(record.items) || !Array.isArray(record.revised_runs)) {
    throw new MapError('items', 'expected a list')
  }
  return {
    runId: readString(record, 'run_id'),
    sourceAvailable: readBoolean(record, 'source_available'),
    generation: readNumber(record, 'generation'),
    items: record.items.map((item, index) => mapCorrectionItem(item, index)),
    appliedRunId: readNullableString(record, 'applied_run_id'),
    revisedRuns: record.revised_runs.map((item, index) => mapRevisedLink(item, index)),
  }
}

export function mapRevisedMigration(value: unknown): RevisedMigration {
  const record = readRecord(value, 'revised_migration')
  if (!Array.isArray(record.corrections)) {
    throw new MapError('corrections', 'expected a list')
  }
  return {
    run: mapRun(record.run),
    sourceRunId: readString(record, 'source_run_id'),
    generation: readNumber(record, 'generation'),
    revisedInputId: readString(record, 'revised_input_id'),
    migrationStarted: readBoolean(record, 'migration_started'),
    corrections: record.corrections.map((item, index) => mapCorrectionItem(item, index)),
  }
}

function mapSourceCell(value: unknown, index: number): SourceCell {
  const record = readRecord(value, `fields[${index}]`)
  return {
    name: readString(record, 'name'),
    value: readString(record, 'value'),
    destinationField: readNullableString(record, 'destination_field'),
  }
}

export function mapCorrectionContext(value: unknown): CorrectionContext {
  const record = readRecord(value, 'correction_context')
  if (!Array.isArray(record.matches)) {
    throw new MapError('matches', 'expected a list')
  }
  return {
    sourceAvailable: readBoolean(record, 'source_available'),
    message: readString(record, 'message'),
    matches: record.matches.map((item, index) => {
      const match = readRecord(item, `matches[${index}]`)
      if (!Array.isArray(match.fields)) {
        throw new MapError('fields', 'expected a list')
      }
      return {
        recordNumber: readNumber(match, 'record_number'),
        sourceLine: readNumber(match, 'source_line'),
        suggestedField: readNullableString(match, 'suggested_field'),
        suggestedValue: readNullableString(match, 'suggested_value'),
        fields: match.fields.map((field, fieldIndex) => mapSourceCell(field, fieldIndex)),
      }
    }),
  }
}

export function mapProfileList(value: unknown): { items: TargetProfile[] } {
  const record = readRecord(value, 'profiles')
  if (!Array.isArray(record.items)) {
    throw new MapError('items', 'expected a list')
  }
  return { items: record.items.map((item) => mapProfile(item)) }
}

export function mapIssueList(value: unknown): {
  items: MigrationIssue[]
  total: number
  limit: number
  offset: number
} {
  const record = readRecord(value, 'issues')
  if (!Array.isArray(record.items)) {
    throw new MapError('items', 'expected a list')
  }
  return {
    items: record.items.map((item) => mapIssue(item)),
    total: readNumber(record, 'total'),
    limit: readNumber(record, 'limit'),
    offset: readNumber(record, 'offset'),
  }
}
