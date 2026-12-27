import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { columnNameList, discoveryStatus, sourceContractFit, uploadLimitText } from './sourceDiscovery.ts'

const fields = ['patient_ref', 'family_name', 'given_name']

describe('sourceContractFit', () => {
  it('matches the same names in a different order', () => {
    const fit = sourceContractFit(['given_name', 'patient_ref', 'family_name'], fields)
    assert.equal(fit.matches, true)
    assert.deepEqual(fit.missing, [])
    assert.deepEqual(fit.unexpected, [])
  })

  it('compares the names it is given, including surrounding spaces', () => {
    const fit = sourceContractFit([' patient_ref ', 'family_name', 'given_name'], fields)
    assert.equal(fit.matches, false)
    assert.deepEqual(fit.unexpected, [' patient_ref '])
  })

  it('keeps letter case distinct and lists missing and unexpected names', () => {
    const fit = sourceContractFit(['Patient_Ref', 'family_name'], fields)
    assert.equal(fit.matches, false)
    assert.deepEqual(fit.missing, ['patient_ref', 'given_name'])
    assert.deepEqual(fit.unexpected, ['Patient_Ref'])
  })
})

describe('discoveryStatus', () => {
  it('keeps the guided and professional sentences on the same facts', () => {
    const shared = {
      hasName: true,
      hasFile: true,
      phase: 'ready' as const,
      fit: sourceContractFit(['mrn'], fields),
      mapping: 'needed' as const,
      submitting: false,
    }
    assert.match(discoveryStatus({ ...shared, mode: 'guided' }), /can be inspected/)
    assert.match(discoveryStatus({ ...shared, mode: 'professional' }), /Discovery accepted/)
    assert.match(
      discoveryStatus({
        ...shared,
        mode: 'guided',
        fit: sourceContractFit(fields, fields),
        mapping: 'strict',
      }),
      /does not import/,
    )
  })

  it('describes an empty form before a file is read', () => {
    assert.match(
      discoveryStatus({
        mode: 'guided',
        hasName: false,
        hasFile: false,
        phase: 'idle',
        fit: null,
        mapping: 'idle',
        submitting: false,
      }),
      /name and a source file/,
    )
  })
})

describe('uploadLimitText', () => {
  it('states the preview column cap separately from the row cap', () => {
    assert.match(
      uploadLimitText({
        engineVersion: '0.1.0',
        maxFileSizeMb: 5,
        maxRows: 10000,
        maxDiscoveryColumns: 200,
      }),
      /10,000 rows.*200 columns/,
    )
  })
})

describe('columnNameList', () => {
  it('stops after six names', () => {
    assert.equal(
      columnNameList(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']),
      'a, b, c, d, e, f, and 2 more',
    )
  })
})
