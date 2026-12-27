import type { CorrectionItem } from '../types.ts'

export function correctionKey(item: Pick<CorrectionItem, 'recordNumber' | 'fieldName'>): string {
  return `${item.recordNumber}\u0000${item.fieldName}`
}

export function draftsDiffer(server: readonly CorrectionItem[], pending: readonly CorrectionItem[]): boolean {
  return canonical(server) !== canonical(pending)
}

export function upsertCorrection(items: readonly CorrectionItem[], item: CorrectionItem): CorrectionItem[] {
  const key = correctionKey(item)
  return [...items.filter((existing) => correctionKey(existing) !== key), item]
}

export function chooseCorrectionRecord<T extends { recordNumber: number; sourceLine: number }>(
  matches: readonly T[],
  selected: { recordNumber: number; sourceLine: number } | null,
): T | null {
  if (matches.length === 1) return matches[0]
  if (selected === null) return null
  return matches.find((match) => (
    match.recordNumber === selected.recordNumber && match.sourceLine === selected.sourceLine
  )) ?? null
}

export function removeCorrection(
  items: readonly CorrectionItem[],
  recordNumber: number,
  fieldName: string,
): CorrectionItem[] {
  const key = correctionKey({ recordNumber, fieldName })
  return items.filter((existing) => correctionKey(existing) !== key)
}

function canonical(items: readonly CorrectionItem[]): string {
  const ordered = [...items].sort((left, right) => correctionKey(left).localeCompare(correctionKey(right)))
  return JSON.stringify(ordered.map((item) => [
    item.recordNumber,
    item.sourceLine,
    item.fieldName,
    item.originalValue,
    item.correctedValue,
    item.reason,
  ]))
}
