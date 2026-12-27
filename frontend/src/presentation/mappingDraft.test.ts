import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  assignColumn,
  draftFromDocument,
  draftIsUntouched,
  emptyDraft,
  ignoreColumn,
  ignoreUnmatched,
  mappingDocument,
  mappingDocumentsMatch,
  mappingProgress,
  markAbsent,
  setCodeValue,
  setCodesReviewed,
  setDateFormat,
} from './mappingDraft.ts'

const names = ['patient_ref', 'family_name', 'middle_name']

describe('mapping draft', () => {
  it('starts unconfirmed, including when a suggestion exists', () => {
    const draft = emptyDraft(names)
    assert.equal(draftIsUntouched(draft), true)
    assert.equal(draft.fields.every((field) => field.state === 'open'), true)
    assert.deepEqual(draft.ignoredColumns, [])
  })

  it('confirms one column without applying the others', () => {
    const draft = assignColumn(emptyDraft(names), 'family_name', 'LAST')
    assert.equal(draftIsUntouched(draft), false)
    assert.equal(draft.fields[0].state, 'open')
    assert.equal(draft.fields[1].sourceColumn, 'LAST')
    assert.equal(draft.fields[1].dateFormat, null)
    assert.equal(draft.fields[1].codesReviewed, false)
    assert.equal(draft.fields[2].state, 'open')
  })

  it('keeps a date format and code review only for the same confirmed column', () => {
    let draft = assignColumn(emptyDraft(names), 'family_name', 'LAST')
    draft = setDateFormat(draft, 'family_name', 'YYYY-MM-DD')
    draft = setCodesReviewed(draft, 'family_name', true)
    draft = setCodeValue(draft, 'family_name', 'F', 'F')
    const same = assignColumn(draft, 'family_name', 'LAST')
    assert.equal(same.fields[1].dateFormat, 'YYYY-MM-DD')
    assert.equal(same.fields[1].codesReviewed, true)
    const moved = assignColumn(same, 'family_name', 'SURNAME')
    assert.equal(moved.fields[1].dateFormat, null)
    assert.equal(moved.fields[1].codesReviewed, false)
    assert.deepEqual(moved.fields[1].codeValues, [])
  })

  it('does not leave a column both mapped and ignored', () => {
    let draft = assignColumn(emptyDraft(names), 'family_name', 'LAST')
    draft = ignoreColumn(draft, 'LAST')
    assert.deepEqual(draft.ignoredColumns, ['LAST'])
    assert.equal(draft.fields[1].state, 'open')
    draft = assignColumn(draft, 'patient_ref', 'LAST')
    assert.deepEqual(draft.ignoredColumns, [])
    assert.equal(draft.fields[0].sourceColumn, 'LAST')
  })

  it('marks an optional field absent without inventing a column', () => {
    const draft = markAbsent(emptyDraft(names), 'middle_name')
    assert.equal(draft.fields[2].state, 'absent')
    assert.equal(draft.fields[2].sourceColumn, null)
    const document = mappingDocument(draft, 'profile-patient-v1', 'v1')
    assert.equal(document.fields[2].absent, true)
    assert.equal(document.fields[2].sourceColumn, null)
    assert.equal(document.profileId, 'profile-patient-v1')
  })

  it('ignores only the columns that are still unmatched', () => {
    let draft = assignColumn(emptyDraft(names), 'patient_ref', 'Id')
    draft = ignoreUnmatched(draft, ['Id', 'SSN', 'NOTES'])
    assert.deepEqual(draft.ignoredColumns, ['SSN', 'NOTES'])
    assert.equal(draft.fields[0].sourceColumn, 'Id')
  })

  it('counts required, optional, ignored, and unmatched fields separately', () => {
    let draft = assignColumn(emptyDraft(names), 'patient_ref', 'Id')
    draft = markAbsent(draft, 'middle_name')
    draft = ignoreColumn(draft, 'SSN')
    const progress = mappingProgress(
      draft,
      [
        { name: 'patient_ref', required: true, businessKey: true, typeName: 'text', maxLength: 64, allowedValues: null, operation: 'copy' },
        { name: 'family_name', required: true, businessKey: false, typeName: 'text', maxLength: 80, allowedValues: null, operation: 'trim' },
        { name: 'middle_name', required: false, businessKey: false, typeName: 'text', maxLength: 40, allowedValues: null, operation: 'trim' },
      ],
      ['Id', 'LAST', 'SSN'],
    )
    assert.equal(progress.requiredMapped, 1)
    assert.equal(progress.requiredTotal, 2)
    assert.equal(progress.optionalAbsent, 1)
    assert.equal(progress.optionalOpen, 0)
    assert.equal(progress.ignored, 1)
    assert.deepEqual(progress.unmatched, ['LAST'])
  })

  it('restores a saved mapping and treats the same document as unchanged', () => {
    let draft = assignColumn(emptyDraft(names), 'patient_ref', 'MRN')
    draft = markAbsent(draft, 'middle_name')
    draft = setDateFormat(draft, 'patient_ref', null)
    const document = mappingDocument(draft, 'profile-patient-v1', 'v1')
    const restored = draftFromDocument(document, names)
    assert.equal(restored.fields[0].state, 'mapped')
    assert.equal(restored.fields[0].sourceColumn, 'MRN')
    assert.equal(restored.fields[2].state, 'absent')
    assert.equal(mappingDocumentsMatch(document, mappingDocument(restored, 'profile-patient-v1', 'v1')), true)
    const changed = mappingDocument(assignColumn(restored, 'family_name', 'Last'), 'profile-patient-v1', 'v1')
    assert.equal(mappingDocumentsMatch(document, changed), false)
    const reordered = { ...document, ignoredColumns: [...document.ignoredColumns].reverse() }
    document.ignoredColumns = ['Notes', 'Comment']
    reordered.ignoredColumns = ['Comment', 'Notes']
    assert.equal(mappingDocumentsMatch(document, reordered), true)
  })
})
