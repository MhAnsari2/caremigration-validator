import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { contractDetail, contractFieldLines } from './contractFields.ts'
import type { TargetProfile } from '../types.ts'

const facility: TargetProfile = {
  id: 'profile-facility-v1',
  name: 'Healthcare facility',
  version: 'v1',
  entity: 'Healthcare facility',
  inputContract: 'UTF-8 CSV columns: facility_ref',
  outputContract: 'target.facilities columns: facility_ref',
  keyField: 'facility_ref',
  fieldCount: 2,
  readinessCheckCount: 4,
  outputCheckCount: 4,
  sourceFields: ['facility_ref', 'facility_type'],
  targetFields: [
    {
      name: 'facility_ref',
      typeName: 'text',
      required: true,
      maxLength: 64,
      allowedValues: null,
    },
    {
      name: 'facility_type',
      typeName: 'text',
      required: true,
      maxLength: null,
      allowedValues: ['hospital', 'clinic', 'laboratory'],
    },
  ],
}

describe('contract field lines follow the selected destination', () => {
  it('describes facility constraints without patient wording', () => {
    const lines = contractFieldLines(facility, 'guided')
    const text = lines.map((line) => `${line.title} ${line.detail}`).join('\n')
    assert.match(text, /Facility reference/)
    assert.match(text, /record ID/)
    assert.match(text, /hospital, clinic, laboratory/)
    assert.doesNotMatch(text, /patient/i)
    const professional = contractFieldLines(facility, 'professional')
    assert.equal(professional[1]?.title, 'facility_type')
    assert.match(professional[1]?.detail ?? '', /business key|allowed hospital/)
    assert.match(professional[0]?.detail ?? '', /business key/)
  })

  it('keeps a patient field on the patient contract', () => {
    const detail = contractDetail(
      {
        name: 'administrative_sex',
        typeName: 'text',
        required: true,
        maxLength: null,
        allowedValues: ['F', 'M', 'U'],
      },
      false,
      true,
    )
    assert.match(detail, /F, M, U/)
    assert.match(detail, /Required/)
  })
})
