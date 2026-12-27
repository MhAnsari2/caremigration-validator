import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildExportMapping,
  draftForProfile,
  fileKey,
  responseIsCurrent,
  visibleSuggestions,
} from './externalDraft.ts'
import type { TargetProfile } from '../types.ts'

const profile: TargetProfile = {
  id: 'profile-patient-v1',
  name: 'Patient demographics v1',
  version: 'v1',
  entity: 'patient',
  inputContract: 'patient-demographics-csv',
  outputContract: 'patient-demographics',
  keyField: 'patient_id',
  fieldCount: 3,
  readinessCheckCount: 1,
  outputCheckCount: 1,
  sourceFields: [],
  targetFields: [
    { name: 'patient_id', typeName: 'text', required: true, maxLength: null, allowedValues: null },
    { name: 'birth_date', typeName: 'date', required: true, maxLength: null, allowedValues: null },
    { name: 'middle_name', typeName: 'text', required: false, maxLength: null, allowedValues: null },
  ],
}

function readyDraft() {
  const draft = draftForProfile(profile)
  draft.emptyCell = 'null'
  draft.tokenChoice = 'none'
  draft.fields[0]!.sourceColumn = 'MRN'
  draft.fields[1]!.sourceColumn = 'Born'
  draft.fields[1]!.dateFormat = 'YYYY-MM-DD'
  draft.fields[2]!.absent = true
  return draft
}

describe('export mapping draft', () => {
  it('refuses to invent a null rule', () => {
    const result = buildExportMapping(profile, draftForProfile(profile), ['MRN'])
    assert.ok('errors' in result)
    assert.match(result.errors.join(' '), /empty cell/)
    assert.match(result.errors.join(' '), /null token/)
  })

  it('builds an explicit document and does not apply a suggestion by itself', () => {
    const result = buildExportMapping(profile, readyDraft(), ['MRN', 'Born', 'Note'])
    assert.ok('errors' in result)
    assert.match(result.errors.join(' '), /Note/)

    const draft = readyDraft()
    draft.ignored = ['Note']
    const accepted = buildExportMapping(profile, draft, ['MRN', 'Born', 'Note'])
    assert.ok('document' in accepted)
    assert.equal(accepted.document.empty_is_null, true)
    assert.equal(accepted.document.null_token, null)
    assert.deepEqual(accepted.document.fields[2], {
      destination_field: 'middle_name',
      source_column: null,
      absent: true,
      date_format: null,
    })
    assert.deepEqual(accepted.document.ignored_columns, ['Note'])
    assert.equal(JSON.stringify(accepted.document).includes('suggestion'), false)
  })

  it('keeps an exact null token and requires a date format', () => {
    const draft = readyDraft()
    draft.emptyCell = 'empty'
    draft.tokenChoice = 'exact'
    draft.nullToken = '(null)'
    draft.fields[1]!.dateFormat = ''
    draft.ignored = []
    const missingDate = buildExportMapping(profile, draft, ['MRN', 'Born'])
    assert.ok('errors' in missingDate)
    assert.match(missingDate.errors.join(' '), /birth_date/)

    draft.fields[1]!.dateFormat = 'MM/DD/YYYY'
    const accepted = buildExportMapping(profile, draft, ['MRN', 'Born'])
    assert.ok('document' in accepted)
    assert.equal(accepted.document.empty_is_null, false)
    assert.equal(accepted.document.null_token, '(null)')
    assert.equal(accepted.document.fields[1]?.date_format, 'MM/DD/YYYY')
  })

  it('requires the business key and rejects a column used twice', () => {
    const draft = readyDraft()
    draft.fields[0]!.absent = true
    draft.fields[0]!.sourceColumn = ''
    const result = buildExportMapping(profile, draft, ['Born'])
    assert.ok('errors' in result)
    assert.match(result.errors.join(' '), /business key/)

    const duplicated = readyDraft()
    duplicated.fields[2]!.absent = false
    duplicated.fields[2]!.sourceColumn = 'MRN'
    const overlap = buildExportMapping(profile, duplicated, ['MRN', 'Born'])
    assert.ok('errors' in overlap)
    assert.match(overlap.errors.join(' '), /only one destination field/)
  })

  it('hides suggestions for fields that already have a column', () => {
    const draft = readyDraft()
    const suggestions = [
      { destinationField: 'patient_id', sourceColumn: 'MRN', reason: 'Names match.' },
      { destinationField: 'birth_date', sourceColumn: 'Other', reason: 'Another column.' },
      { destinationField: 'middle_name', sourceColumn: 'Middle', reason: 'Optional name.' },
    ]
    const visible = visibleSuggestions(suggestions, draft.fields)
    assert.deepEqual(visible.map((item) => item.destinationField), ['middle_name'])
  })

  it('treats a changed file, run, or mapping generation as stale', () => {
    const started = { generation: 2, runId: 'run-1', fileKey: fileKey({ name: 'a.csv', size: 4, lastModified: 9 }) }
    assert.equal(responseIsCurrent(started, started), true)
    assert.equal(responseIsCurrent(started, { ...started, generation: 3 }), false)
    assert.equal(responseIsCurrent(started, { ...started, runId: 'run-2' }), false)
    assert.equal(
      responseIsCurrent(started, { ...started, fileKey: fileKey({ name: 'b.csv', size: 4, lastModified: 9 }) }),
      false,
    )
  })
})
