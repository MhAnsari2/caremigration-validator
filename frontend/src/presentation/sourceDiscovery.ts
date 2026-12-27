import { formatNumber } from '../display.ts'
import type { ServiceMeta } from '../types.ts'
import type { PresentationMode } from './mode.ts'

export interface ContractFit {
  matches: boolean
  missing: string[]
  unexpected: string[]
}

/** Exact column names, in any order. Letter case is significant. */
export function sourceContractFit(
  headers: readonly string[],
  sourceFields: readonly string[],
): ContractFit {
  const present = new Set(headers)
  const expected = new Set(sourceFields)
  return {
    matches: sourceFields.every((name) => present.has(name))
      && headers.every((name) => expected.has(name)),
    missing: sourceFields.filter((name) => !present.has(name)),
    unexpected: headers.filter((name) => !expected.has(name)),
  }
}

export function columnNameList(names: readonly string[], limit = 6): string {
  if (names.length === 0) {
    return ''
  }
  if (names.length <= limit) {
    return names.join(', ')
  }
  const shown = names.slice(0, limit).join(', ')
  return `${shown}, and ${names.length - limit} more`
}

export interface DiscoveryStatusInput {
  mode: PresentationMode
  hasName: boolean
  hasFile: boolean
  phase: 'idle' | 'reading' | 'ready' | 'error'
  fit: ContractFit | null
  mapping: 'idle' | 'needed' | 'confirmed' | 'strict'
  submitting: boolean
}

/** One status sentence for the new-migration form. The alert carries the server detail. */
export function discoveryStatus(input: DiscoveryStatusInput): string {
  if (input.submitting) {
    return input.mode === 'guided'
      ? 'Checking the source file. Nothing is imported during this check.'
      : 'Running source-readiness checks. The destination is not written yet.'
  }
  if (!input.hasName && !input.hasFile) {
    return input.mode === 'guided'
      ? 'Add a name and a source file to continue.'
      : 'A run name and a legacy source extract are required.'
  }
  if (!input.hasName) {
    return input.mode === 'guided'
      ? 'Name this migration to continue.'
      : 'A run name is required.'
  }
  if (!input.hasFile) {
    return input.mode === 'guided'
      ? 'Choose a source file to continue.'
      : 'Choose a legacy source extract to continue.'
  }
  if (input.phase === 'reading') {
    return 'Reading the source file.'
  }
  if (input.phase === 'error') {
    return 'The file was not accepted. Nothing was stored.'
  }
  if (input.mapping === 'confirmed') {
    return input.mode === 'guided'
      ? 'Column matching is confirmed. Checking does not import anything.'
      : 'The column mapping is accepted. Source-readiness checks have not started.'
  }
  if (input.mapping === 'needed' || (input.fit && !input.fit.matches)) {
    return input.mode === 'guided'
      ? 'This file can be inspected. Confirm a column match before checking. A suggestion is not used until you confirm it.'
      : 'Discovery accepted this extract. Confirm a source-to-target mapping before readiness checks. Suggestions are not applied automatically.'
  }
  return input.mode === 'guided'
    ? 'Ready to check data. Checking does not import anything.'
    : 'Ready for source-readiness checks. Loading has not started.'
}

export function sourceFileHint(
  fileName: string | null,
  phase: 'idle' | 'reading' | 'ready' | 'error',
  recordCount: number | null,
): string {
  if (!fileName) {
    return 'UTF-8 CSV. Synthetic data only.'
  }
  if (phase === 'reading') {
    return 'Reading this file.'
  }
  if (phase === 'error') {
    return 'This file could not be read.'
  }
  if (phase === 'ready' && recordCount !== null) {
    return `${formatNumber(recordCount)} ${recordCount === 1 ? 'row' : 'rows'} · UTF-8 CSV · synthetic`
  }
  return 'UTF-8 CSV. Synthetic data only.'
}

export function uploadLimitText(limits: ServiceMeta): string {
  return (
    `UTF-8 CSV, up to ${limits.maxFileSizeMb} MB and ${formatNumber(limits.maxRows)} rows. `
    + `A preview accepts at most ${formatNumber(limits.maxDiscoveryColumns)} columns.`
  )
}

export const OBSERVED_LABELS = {
  empty: 'No values',
  integer: 'Whole numbers',
  decimal: 'Decimal numbers',
  date: 'Calendar dates',
  boolean: 'Yes or no',
  text: 'Text',
} as const
