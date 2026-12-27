import type { TargetProfile } from '../types.ts'

/** The formats the mapping module accepts. The review response is authoritative. */
export const DATE_FORMATS = [
  'YYYY-MM-DD',
  'MM/DD/YYYY',
  'DD/MM/YYYY',
  'YYYY/MM/DD',
  'MM-DD-YYYY',
  'DD-MM-YYYY',
  'YYYYMMDD',
] as const

export type EmptyCellChoice = 'unset' | 'null' | 'empty'
export type TokenChoice = 'unset' | 'none' | 'exact'

export interface FieldDraft {
  destinationField: string
  sourceColumn: string
  absent: boolean
  dateFormat: string
}

export interface ExportDraft {
  emptyCell: EmptyCellChoice
  tokenChoice: TokenChoice
  nullToken: string
  ignored: string[]
  fields: FieldDraft[]
}

export interface ExportFieldDocument {
  destination_field: string
  source_column: string | null
  absent: boolean
  date_format: string | null
}

export interface ExportMappingDocument {
  profile_id: string
  profile_version: string
  empty_is_null: boolean
  null_token: string | null
  fields: ExportFieldDocument[]
  ignored_columns: string[]
}

export interface ResponseStamp {
  generation: number
  runId: string
  fileKey: string
}

export function emptyDraft(): ExportDraft {
  return {
    emptyCell: 'unset',
    tokenChoice: 'unset',
    nullToken: '',
    ignored: [],
    fields: [],
  }
}

export function draftForProfile(profile: TargetProfile): ExportDraft {
  return {
    ...emptyDraft(),
    fields: profile.targetFields.map((field) => ({
      destinationField: field.name,
      sourceColumn: '',
      absent: false,
      dateFormat: '',
    })),
  }
}

export function fileKey(file: { name: string; size: number; lastModified: number }): string {
  return `${file.name}\u0000${file.size}\u0000${file.lastModified}`
}

/** A late preview or review must not be applied after the file, run, or mapping changes. */
export function responseIsCurrent(started: ResponseStamp, current: ResponseStamp): boolean {
  return started.generation === current.generation
    && started.runId === current.runId
    && started.fileKey === current.fileKey
}

export function buildExportMapping(
  profile: TargetProfile,
  draft: ExportDraft,
  headers: string[],
): { document: ExportMappingDocument } | { errors: string[] } {
  const errors: string[] = []
  if (draft.emptyCell === 'unset') {
    errors.push('Choose how an empty cell is read. There is no default.')
  }
  if (draft.tokenChoice === 'unset') {
    errors.push('Choose whether a null token is used. There is no default.')
  }
  if (draft.tokenChoice === 'exact' && draft.nullToken === '') {
    errors.push('Enter the exact text that means null, or choose no null token.')
  }

  const byName = new Map(draft.fields.map((field) => [field.destinationField, field]))
  const headerSet = new Set(headers)
  const mapped: string[] = []
  const fields: ExportFieldDocument[] = []

  for (const contract of profile.targetFields) {
    const field = byName.get(contract.name)
    if (!field) {
      errors.push(`${contract.name} must be listed. Map a column or mark an optional field absent.`)
      continue
    }
    const required = contract.required || contract.name === profile.keyField
    const date = contract.typeName === 'date'
    if (field.absent) {
      if (required) {
        const role = contract.name === profile.keyField ? 'the business key' : 'required'
        errors.push(`${contract.name} is ${role} and must be mapped to an export column.`)
      }
      if (field.sourceColumn !== '' || field.dateFormat !== '') {
        errors.push(`${contract.name} is marked absent, so it cannot name a column or a date format.`)
      }
      fields.push({
        destination_field: contract.name,
        source_column: null,
        absent: true,
        date_format: null,
      })
      continue
    }
    if (field.sourceColumn === '') {
      errors.push(
        required
          ? `${contract.name} is ${contract.name === profile.keyField ? 'the business key' : 'required'} and must be mapped to an export column.`
          : `${contract.name} is not mapped. Map an export column or mark this optional field absent.`,
      )
      continue
    }
    if (!headerSet.has(field.sourceColumn)) {
      errors.push(`${contract.name} is mapped to '${field.sourceColumn}', which is not an export column.`)
    }
    mapped.push(field.sourceColumn)
    if (date) {
      if (!DATE_FORMATS.includes(field.dateFormat as (typeof DATE_FORMATS)[number])) {
        errors.push(`${contract.name} needs an explicit date format.`)
      }
    } else if (field.dateFormat !== '') {
      errors.push(`${contract.name} is not a date, so it cannot declare a date format.`)
    }
    fields.push({
      destination_field: contract.name,
      source_column: field.sourceColumn,
      absent: false,
      date_format: date ? field.dateFormat : null,
    })
  }

  if (new Set(mapped).size !== mapped.length) {
    errors.push('Each export column can be mapped to only one destination field.')
  }
  const unknownIgnored = draft.ignored.filter((name) => !headerSet.has(name))
  if (unknownIgnored.length > 0) {
    errors.push(`ignored_columns names columns that are not in the file: ${unknownIgnored.join(', ')}.`)
  }
  const overlap = draft.ignored.filter((name) => mapped.includes(name))
  if (overlap.length > 0) {
    errors.push(`A column cannot be mapped and ignored: ${overlap.join(', ')}.`)
  }
  const accounted = new Set([...mapped, ...draft.ignored])
  const leftover = headers.filter((name) => !accounted.has(name))
  if (leftover.length > 0) {
    errors.push(`Every export column must be mapped or explicitly ignored. Unassigned columns: ${leftover.join(', ')}.`)
  }

  if (errors.length > 0) {
    return { errors }
  }
  return {
    document: {
      profile_id: profile.id,
      profile_version: profile.version,
      empty_is_null: draft.emptyCell === 'null',
      null_token: draft.tokenChoice === 'exact' ? draft.nullToken : null,
      fields,
      ignored_columns: draft.ignored,
    },
  }
}

/** A suggestion for a field that already has a column is redundant. */
export function visibleSuggestions<T extends { destinationField: string }>(
  suggestions: readonly T[],
  fields: readonly FieldDraft[],
): T[] {
  return suggestions.filter((item) => {
    const field = fields.find((candidate) => candidate.destinationField === item.destinationField)
    return field === undefined || field.absent || field.sourceColumn === ''
  })
}
