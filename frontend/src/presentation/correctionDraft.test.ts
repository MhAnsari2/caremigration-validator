import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { chooseCorrectionRecord, draftsDiffer, removeCorrection, upsertCorrection } from './correctionDraft.ts'
import type { CorrectionItem } from '../types.ts'

function item(partial: Partial<CorrectionItem>): CorrectionItem {
  return {
    recordNumber: 2,
    sourceLine: 3,
    fieldName: 'given_name',
    originalValue: '',
    correctedValue: 'Ada',
    reason: 'The given name was blank.',
    ...partial,
  }
}

describe('correction drafts', () => {
  it('treats the same cells in a different order as unchanged', () => {
    const first = item({})
    const second = item({ recordNumber: 1, sourceLine: 2, fieldName: 'family_name' })
    assert.equal(draftsDiffer([first, second], [second, first]), false)
  })

  it('notices a changed reason or value', () => {
    assert.equal(draftsDiffer([item({})], [item({ reason: 'A different reason.' })]), true)
    assert.equal(draftsDiffer([item({})], [item({ correctedValue: 'Ann' })]), true)
  })

  it('does not choose the first of several matching records', () => {
    const matches = [
      { recordNumber: 1, sourceLine: 2 },
      { recordNumber: 2, sourceLine: 3 },
    ]
    assert.equal(chooseCorrectionRecord(matches, null), null)
    assert.deepEqual(chooseCorrectionRecord(matches, { recordNumber: 2, sourceLine: 3 }), matches[1])
    assert.equal(chooseCorrectionRecord(matches, { recordNumber: 9, sourceLine: 9 }), null)
    assert.deepEqual(chooseCorrectionRecord([matches[0]], null), matches[0])
  })

  it('replaces one field and leaves the others', () => {
    const other = item({ fieldName: 'family_name', correctedValue: 'Lovelace' })
    const next = upsertCorrection([item({}), other], item({ correctedValue: 'Ann' }))
    assert.equal(next.length, 2)
    assert.equal(next.find((entry) => entry.fieldName === 'given_name')?.correctedValue, 'Ann')
    assert.equal(removeCorrection(next, 2, 'family_name').length, 1)
  })
})
