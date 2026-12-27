import type {
  ColumnMappingDocument,
  DiscoveredColumn,
  MappingDestinationField,
  MappingReview,
} from '../types.ts'

export type FieldState = 'open' | 'mapped' | 'absent'

export interface FieldDraft {
  destinationField: string
  state: FieldState
  sourceColumn: string | null
  dateFormat: string | null
  codesReviewed: boolean
  codeValues: { sourceValue: string; destinationValue: string }[]
}

export interface MappingDraft {
  fields: FieldDraft[]
  ignoredColumns: string[]
}

export interface MappingProgress {
  requiredMapped: number
  requiredTotal: number
  optionalMapped: number
  optionalAbsent: number
  optionalOpen: number
  ignored: number
  unmatched: string[]
}

const FIELD_GUIDE: Record<string, { label: string; detail: string }> = {
  patient_ref: {
    label: 'Patient reference',
    detail: 'The business key. Each person needs a unique reference, such as CL-100.',
  },
  family_name: {
    label: 'Family name',
    detail: 'The family name to store. An empty required name is rejected.',
  },
  given_name: {
    label: 'Given name',
    detail: 'The given name to store. An empty cell is different from a column that is not in the file.',
  },
  middle_name: {
    label: 'Middle name',
    detail: 'Optional. Mark it absent when the file has no middle name.',
  },
  date_of_birth: {
    label: 'Date of birth',
    detail: 'Choose the date format used in the file. A value that does not match is rejected and left unchanged.',
  },
  administrative_sex: {
    label: 'Administrative sex',
    detail: 'Review each code. Only codes you map to F, M, or U are accepted.',
  },
  postal_code: {
    label: 'Postal code',
    detail: 'Optional. An empty cell stays empty. A missing column must be marked absent.',
  },
  city: {
    label: 'City',
    detail: 'Optional city name.',
  },
  phone_number: {
    label: 'Phone number',
    detail: 'Optional. Mark it absent when the file has no phone number.',
  },
  facility_ref: {
    label: 'Facility reference',
    detail: 'The business key. Each facility needs a unique reference, such as FAC-100.',
  },
  facility_name: {
    label: 'Facility name',
    detail: 'The facility name to store. An empty required name is rejected.',
  },
  facility_type: {
    label: 'Facility type',
    detail: 'Review each code. Only codes you map to hospital, clinic, or laboratory are accepted.',
  },
  licensed_on: {
    label: 'Licensed on',
    detail: 'Choose the date format used in the file. A value that does not match is rejected and left unchanged.',
  },
}

export function fieldGuide(name: string): { label: string; detail: string } {
  return FIELD_GUIDE[name] ?? {
    label: name,
    detail: 'Match this destination field to one source column, or mark an optional field absent.',
  }
}

export function emptyDraft(fieldNames: readonly string[]): MappingDraft {
  return {
    fields: fieldNames.map((destinationField) => ({
      destinationField,
      state: 'open',
      sourceColumn: null,
      dateFormat: null,
      codesReviewed: false,
      codeValues: [],
    })),
    ignoredColumns: [],
  }
}

export function draftIsUntouched(draft: MappingDraft): boolean {
  return draft.ignoredColumns.length === 0
    && draft.fields.every((field) => field.state === 'open')
}

function openField(field: FieldDraft): FieldDraft {
  return {
    ...field,
    state: 'open',
    sourceColumn: null,
    dateFormat: null,
    codesReviewed: false,
    codeValues: [],
  }
}

export function assignColumn(
  draft: MappingDraft,
  destinationField: string,
  sourceColumn: string,
): MappingDraft {
  return {
    ignoredColumns: draft.ignoredColumns.filter((name) => name !== sourceColumn),
    fields: draft.fields.map((field) => {
      if (field.destinationField === destinationField) {
        const same = field.state === 'mapped' && field.sourceColumn === sourceColumn
        return {
          ...field,
          state: 'mapped',
          sourceColumn,
          dateFormat: same ? field.dateFormat : null,
          codesReviewed: same ? field.codesReviewed : false,
          codeValues: same ? field.codeValues : [],
        }
      }
      if (field.state === 'mapped' && field.sourceColumn === sourceColumn) {
        return openField(field)
      }
      return field
    }),
  }
}

export function markAbsent(draft: MappingDraft, destinationField: string): MappingDraft {
  return {
    ...draft,
    fields: draft.fields.map((field) => (
      field.destinationField === destinationField
        ? {
          destinationField,
          state: 'absent',
          sourceColumn: null,
          dateFormat: null,
          codesReviewed: false,
          codeValues: [],
        }
        : field
    )),
  }
}

export function clearField(draft: MappingDraft, destinationField: string): MappingDraft {
  return {
    ...draft,
    fields: draft.fields.map((field) => (
      field.destinationField === destinationField ? openField(field) : field
    )),
  }
}

export function ignoreColumn(draft: MappingDraft, sourceColumn: string): MappingDraft {
  if (draft.ignoredColumns.includes(sourceColumn)) {
    return draft
  }
  return {
    ignoredColumns: [...draft.ignoredColumns, sourceColumn],
    fields: draft.fields.map((field) => (
      field.sourceColumn === sourceColumn ? openField(field) : field
    )),
  }
}

export function restoreColumn(draft: MappingDraft, sourceColumn: string): MappingDraft {
  return {
    ...draft,
    ignoredColumns: draft.ignoredColumns.filter((name) => name !== sourceColumn),
  }
}

export function ignoreUnmatched(draft: MappingDraft, headers: readonly string[]): MappingDraft {
  const used = new Set(
    draft.fields.flatMap((field) => (
      field.state === 'mapped' && field.sourceColumn ? [field.sourceColumn] : []
    )),
  )
  const extra = headers.filter(
    (header) => !used.has(header) && !draft.ignoredColumns.includes(header),
  )
  if (extra.length === 0) {
    return draft
  }
  return { ...draft, ignoredColumns: [...draft.ignoredColumns, ...extra] }
}

export function setDateFormat(
  draft: MappingDraft,
  destinationField: string,
  dateFormat: string | null,
): MappingDraft {
  return {
    ...draft,
    fields: draft.fields.map((field) => (
      field.destinationField === destinationField ? { ...field, dateFormat } : field
    )),
  }
}

export function setCodeValue(
  draft: MappingDraft,
  destinationField: string,
  sourceValue: string,
  destinationValue: string | null,
): MappingDraft {
  return {
    ...draft,
    fields: draft.fields.map((field) => {
      if (field.destinationField !== destinationField) {
        return field
      }
      const rest = field.codeValues.filter((item) => item.sourceValue !== sourceValue)
      if (!destinationValue) {
        return { ...field, codeValues: rest }
      }
      return {
        ...field,
        codeValues: [...rest, { sourceValue, destinationValue }],
      }
    }),
  }
}

export function setCodesReviewed(
  draft: MappingDraft,
  destinationField: string,
  codesReviewed: boolean,
): MappingDraft {
  return {
    ...draft,
    fields: draft.fields.map((field) => (
      field.destinationField === destinationField ? { ...field, codesReviewed } : field
    )),
  }
}

export function draftFromDocument(
  document: ColumnMappingDocument,
  fieldNames: readonly string[],
): MappingDraft {
  const byName = new Map(document.fields.map((field) => [field.destinationField, field]))
  return {
    fields: fieldNames.map((destinationField) => {
      const field = byName.get(destinationField)
      if (!field || (!field.absent && !field.sourceColumn)) {
        return {
          destinationField,
          state: 'open' as const,
          sourceColumn: null,
          dateFormat: null,
          codesReviewed: false,
          codeValues: [],
        }
      }
      if (field.absent) {
        return {
          destinationField,
          state: 'absent' as const,
          sourceColumn: null,
          dateFormat: null,
          codesReviewed: false,
          codeValues: [],
        }
      }
      return {
        destinationField,
        state: 'mapped' as const,
        sourceColumn: field.sourceColumn,
        dateFormat: field.dateFormat,
        codesReviewed: field.codesReviewed,
        codeValues: field.codeValues.map((item) => ({
          sourceValue: item.sourceValue,
          destinationValue: item.destinationValue,
        })),
      }
    }),
    ignoredColumns: [...document.ignoredColumns],
  }
}

export function mappingDocumentsMatch(
  left: ColumnMappingDocument,
  right: ColumnMappingDocument,
): boolean {
  return JSON.stringify(normalizedMapping(left)) === JSON.stringify(normalizedMapping(right))
}

function normalizedMapping(document: ColumnMappingDocument) {
  return {
    profileId: document.profileId,
    profileVersion: document.profileVersion,
    ignoredColumns: [...document.ignoredColumns].sort(),
    fields: document.fields.map((field) => ({
      destinationField: field.destinationField,
      sourceColumn: field.sourceColumn,
      absent: field.absent,
      dateFormat: field.dateFormat,
      codesReviewed: field.codesReviewed,
      codeValues: field.codeValues.map((item) => ({
        sourceValue: item.sourceValue,
        destinationValue: item.destinationValue,
      })),
    })),
  }
}

export function mappingDocument(
  draft: MappingDraft,
  profileId: string,
  profileVersion: string,
): ColumnMappingDocument {
  return {
    profileId,
    profileVersion,
    fields: draft.fields.map((field) => ({
      destinationField: field.destinationField,
      sourceColumn: field.state === 'mapped' ? field.sourceColumn : null,
      absent: field.state === 'absent',
      dateFormat: field.state === 'mapped' ? field.dateFormat : null,
      codesReviewed: field.state === 'mapped' ? field.codesReviewed : false,
      codeValues: field.state === 'mapped'
        ? field.codeValues.map((item) => ({
          sourceValue: item.sourceValue,
          destinationValue: item.destinationValue,
        }))
        : [],
    })),
    ignoredColumns: draft.ignoredColumns,
  }
}

export function mappingProgress(
  draft: MappingDraft,
  fields: readonly MappingDestinationField[],
  headers: readonly string[],
): MappingProgress {
  const byName = new Map(draft.fields.map((field) => [field.destinationField, field]))
  const required = fields.filter((field) => field.required || field.businessKey)
  const optional = fields.filter((field) => !field.required && !field.businessKey)
  const stateOf = (field: MappingDestinationField) => byName.get(field.name)?.state ?? 'open'
  const used = new Set(
    draft.fields.flatMap((field) => (
      field.state === 'mapped' && field.sourceColumn ? [field.sourceColumn] : []
    )),
  )
  return {
    requiredMapped: required.filter((field) => stateOf(field) === 'mapped').length,
    requiredTotal: required.length,
    optionalMapped: optional.filter((field) => stateOf(field) === 'mapped').length,
    optionalAbsent: optional.filter((field) => stateOf(field) === 'absent').length,
    optionalOpen: optional.filter((field) => stateOf(field) === 'open').length,
    ignored: draft.ignoredColumns.length,
    unmatched: headers.filter((header) => !used.has(header) && !draft.ignoredColumns.includes(header)),
  }
}

export function columnExamples(
  columns: readonly DiscoveredColumn[],
  sourceColumn: string | null,
): string[] {
  if (!sourceColumn) {
    return []
  }
  return columns.find((column) => column.name === sourceColumn)?.examples ?? []
}

export function suggestionFor(review: MappingReview | null, destinationField: string) {
  return review?.suggestions.find((item) => item.destinationField === destinationField) ?? null
}
