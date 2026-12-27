import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  MapError,
  mapAuditList,
  mapDiscovery,
  mapIssue,
  mapIssueList,
  mapMeta,
  mapProfile,
  mapRun,
  mapRunList,
} from './map.ts'

const migratedRun = {
  id: 'run-1043',
  name: 'Cutover rehearsal 3',
  status: 'migrated',
  created_at: '2026-09-04T14:12:00Z',
  source_file_name: 'legacy-patients-rehearsal-3.csv',
  profile_id: 'profile-patient-v1',
  profile_version: 'v1',
  engine_version: '0.1.0',
  metrics: {
    records_read: 420,
    readiness_rejected: 3,
    transformation_rejected: 2,
    blocked_at_load: 1,
    loaded: 414,
  },
  verification_status: 'issues-found',
  verification: {
    expected_records: 414,
    target_records_found: 414,
    matching: 412,
    missing: 1,
    unexpected: 1,
    changed: 1,
  },
  verification_attempts: [
    {
      attempted_at: '2026-09-04T14:18:00Z',
      outcome: 'issues-found',
      summary: '3 discrepancies found against 414 expected records.',
    },
  ],
  verification_available: true,
  verification_mode: 'demonstration',
  external_comparison: {
    latest_attempt: null,
    last_completed: null,
    attempts: [],
  },
  extra_ignored: true,
}

describe('mapRun', () => {
  it('maps a migrated run and ignores unknown fields', () => {
    const run = mapRun(migratedRun)

    assert.equal(run.id, 'run-1043')
    assert.equal(run.createdAt, '2026-09-04T14:12:00Z')
    assert.equal(run.sourceFileName, 'legacy-patients-rehearsal-3.csv')
    assert.equal(run.profileId, 'profile-patient-v1')
    assert.equal(run.profileVersion, 'v1')
    assert.equal(run.engineVersion, '0.1.0')
    assert.deepEqual(run.metrics, {
      recordsRead: 420,
      readinessRejected: 3,
      transformationRejected: 2,
      blockedAtLoad: 1,
      loaded: 414,
    })
    assert.equal(run.verificationStatus, 'issues-found')
    assert.equal(run.verification?.matching, 412)
    assert.equal(run.verificationAttempts[0]?.attemptedAt, '2026-09-04T14:18:00Z')
    assert.equal(run.errorMessage, undefined)
    assert.equal(run.verificationError, undefined)
    assert.equal(run.verificationAvailable, true)
    assert.equal(run.verificationMode, 'demonstration')
    assert.equal(run.externalComparison.latestAttempt, null)
    assert.deepEqual(run.externalComparison.attempts, [])
  })

  it('keeps an external comparison apart from internal verification', () => {
    const attempt = {
      attempted_at: '2026-09-04T15:00:00Z',
      outcome: 'issues-found',
      summary: 'One record is missing from the exported file.',
      file_name: 'export.csv',
      byte_size: 40,
      content_hash: 'a'.repeat(64),
      mapping_hash: 'b'.repeat(64),
      snapshot_content_hash: 'c'.repeat(64),
      profile_id: 'profile-patient-v1',
      profile_version: 'v1',
      key_field: 'patient_id',
      comparison_source: 'external-csv',
      representation: {
        empty_is_null: true,
        null_token: null,
        fields: [
          {
            destination_field: 'patient_id',
            source_column: 'MRN',
            absent: false,
            date_format: null,
          },
        ],
        ignored_columns: [],
      },
      metrics: {
        expected_records: 2,
        target_records_found: 1,
        matching: 1,
        missing: 1,
        unexpected: 0,
        changed: 0,
      },
    }
    const run = mapRun({
      ...migratedRun,
      external_comparison: {
        latest_attempt: {
          ...attempt,
          outcome: 'verification-failed',
          metrics: null,
          summary: 'The date did not match.',
        },
        last_completed: attempt,
        attempts: [attempt],
      },
    })

    assert.equal(run.verificationStatus, 'issues-found')
    assert.equal(run.externalComparison.latestAttempt?.outcome, 'verification-failed')
    assert.equal(run.externalComparison.latestAttempt?.metrics, null)
    assert.equal(run.externalComparison.lastCompleted?.metrics?.missing, 1)
    assert.equal(run.externalComparison.lastCompleted?.comparisonSource, 'external-csv')
    assert.equal(run.externalComparison.lastCompleted?.representation.emptyIsNull, true)
  })

  it('maps a transformed run that is waiting to be loaded', () => {
    const run = mapRun({
      ...migratedRun,
      status: 'transformed',
      metrics: {
        records_read: 3,
        readiness_rejected: 1,
        transformation_rejected: 1,
        blocked_at_load: 0,
        loaded: 0,
      },
      verification_status: 'not-run',
      verification: null,
      verification_attempts: [],
      verification_available: true,
      verification_mode: 'independent',
    })

    assert.equal(run.status, 'transformed')
    assert.equal(run.metrics.loaded, 0)
    assert.equal(run.metrics.transformationRejected, 1)
    assert.equal(run.verification, null)
    assert.equal(run.verificationAvailable, true)
    assert.equal(run.verificationMode, 'independent')
  })

  it('keeps optional failure fields and a null verification block', () => {
    const run = mapRun({
      ...migratedRun,
      status: 'migrated',
      verification_status: 'verification-failed',
      verification: null,
      verification_attempts: [],
      verification_error: 'The target schema could not be read.',
      error_message: null,
    })

    assert.equal(run.verification, null)
    assert.deepEqual(run.verificationAttempts, [])
    assert.equal(run.verificationError, 'The target schema could not be read.')
    assert.equal(run.errorMessage, undefined)
  })

  it('rejects a missing required field', () => {
    const { source_file_name: removed, ...payload } = migratedRun
    assert.equal(typeof removed, 'string')

    assert.throws(() => mapRun(payload), MapError)
  })
})

describe('mapIssue', () => {
  it('maps each issue phase', () => {
    const readiness = mapIssue({
      id: 'iss-001',
      run_id: 'run-1043',
      phase: 'readiness',
      record_key: 'PAT-1001',
      check_id: 'RDY-KEY-01',
      check_name: 'Record identifier is missing',
      explanation: 'A patient_ref is required.',
      severity: 'high',
      resolution: 'confirmed-defect',
      note: 'Raised with the source team.',
      field: 'patient_ref',
      source_value: '(empty)',
    })
    assert.equal(readiness.phase, 'readiness')
    assert.equal(readiness.sourceValue, '(empty)')

    const transformation = mapIssue({
      ...issueBase('transformation'),
      source_value: 'X',
      output_constraint: "administrative_sex IN ('F', 'M', 'U')",
    })
    assert.equal(transformation.phase, 'transformation')
    assert.equal(transformation.outputConstraint, "administrative_sex IN ('F', 'M', 'U')")

    const loading = mapIssue({
      ...issueBase('loading'),
      database_constraint: 'UNIQUE (patient_ref)',
      attempted_value: 'PAT-1021',
    })
    assert.equal(loading.phase, 'loading')
    assert.equal(loading.databaseConstraint, 'UNIQUE (patient_ref)')
    assert.equal(loading.attemptedValue, 'PAT-1021')

    const verification = mapIssue({
      ...issueBase('verification'),
      finding: 'changed',
      expected_value: 'Northgate',
      found_value: 'Northgat',
      current: false,
    })
    assert.equal(verification.phase, 'verification')
    assert.equal(verification.finding, 'changed')
    assert.equal(verification.expectedValue, 'Northgate')
    assert.equal(verification.foundValue, 'Northgat')
    assert.equal(verification.current, false)

    const external = mapIssue({
      ...issueBase('external-comparison'),
      finding: 'missing',
      expected_value: 'PAT-1',
      found_value: '(absent)',
      current: true,
    })
    assert.equal(external.phase, 'external-comparison')
    if (external.phase === 'external-comparison') {
      assert.equal(external.finding, 'missing')
      assert.equal(external.foundValue, '(absent)')
    }
  })

  it('rejects an unknown phase', () => {
    assert.throws(() => mapIssue({ ...issueBase('readiness'), phase: 'export' }), MapError)
  })
})

describe('mapRunList and mapIssueList', () => {
  it('maps a run page, including limit and offset', () => {
    const page = mapRunList({
      items: [migratedRun],
      total: 2,
      limit: 1,
      offset: 1,
    })
    assert.equal(page.total, 2)
    assert.equal(page.limit, 1)
    assert.equal(page.offset, 1)
    assert.equal(page.items[0]?.id, 'run-1043')
    assert.throws(() => mapRunList({ items: [migratedRun], total: 1 }), MapError)
  })
})

describe('mapIssueList and reference payloads', () => {
  it('maps an issue page', () => {
    const page = mapIssueList({
      items: [
        {
          ...issueBase('readiness'),
          source_value: '(empty)',
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    })

    assert.equal(page.total, 1)
    assert.equal(page.items[0]?.phase, 'readiness')
  })

  it('maps profile and meta payloads', () => {
    const profile = mapProfile({
      id: 'profile-patient-v1',
      name: 'Patient demographics',
      version: 'v1',
      entity: 'Patient',
      input_contract: 'Legacy CSV extract',
      output_contract: 'Target patient table',
      key_field: 'patient_ref',
      field_count: 9,
      readiness_check_count: 6,
      output_check_count: 5,
      source_fields: ['patient_ref', 'family_name'],
      target_fields: [
        {
          name: 'patient_ref',
          type: 'text',
          required: true,
          max_length: 64,
          allowed_values: null,
        },
      ],
    })
    assert.equal(profile.keyField, 'patient_ref')
    assert.equal(profile.inputContract, 'Legacy CSV extract')
    assert.deepEqual(profile.sourceFields, ['patient_ref', 'family_name'])
    assert.equal(profile.targetFields[0]?.name, 'patient_ref')
    assert.equal(profile.targetFields[0]?.maxLength, 64)
    assert.equal(profile.targetFields[0]?.allowedValues, null)

    const discovery = mapDiscovery({
      byte_size: 32,
      record_count: 1,
      headers: ['mrn'],
      original_headers: [' mrn '],
      columns: [
        {
          name: 'mrn',
          original_name: ' mrn ',
          column_index: 0,
          non_empty_count: 1,
          empty_count: 0,
          distinct_count: 1,
          max_length: 3,
          observed_type: 'text',
          suggestion: 'Observed from the values in this file. Not a confirmed field type.',
          examples: ['A-1'],
        },
      ],
      sample_rows: [{ record_number: 1, source_line: 2, values: ['A-1'] }],
      sample_row_limit: 8,
      example_limit: 5,
      preview_truncated: false,
    })
    assert.equal(discovery.columns[0]?.observedType, 'text')
    assert.equal(discovery.columns[0]?.originalName, ' mrn ')
    assert.deepEqual(discovery.originalHeaders, [' mrn '])
    assert.equal(discovery.sampleRows[0]?.sourceLine, 2)
    assert.equal(discovery.previewTruncated, false)

    const meta = mapMeta({
      engine_version: '0.1.0',
      max_file_size_mb: 5,
      max_rows: 10000,
      max_discovery_columns: 200,
    })
    assert.deepEqual(meta, {
      engineVersion: '0.1.0',
      maxFileSizeMb: 5,
      maxRows: 10000,
      maxDiscoveryColumns: 200,
    })
  })
})

describe('mapAuditList', () => {
  it('maps an audit event and rejects a missing value shape', () => {
    const page = mapAuditList({
      items: [
        {
          id: 4,
          occurred_at: '2026-12-03T15:08:00Z',
          event_type: 'resolution_changed',
          run_id: 'run-9',
          issue_id: 'iss-5',
          summary: 'Issue iss-5 (PAT-5). Resolution changed from Unreviewed to Accepted.',
          previous_values: { resolution: 'unreviewed', note: '' },
          new_values: { resolution: 'accepted', note: 'Signed off.', removed_issue_ids: ['iss-1'] },
        },
      ],
    })
    assert.equal(page.items[0]?.eventType, 'resolution_changed')
    assert.equal(page.items[0]?.issueId, 'iss-5')
    assert.deepEqual(page.items[0]?.previousValues, { resolution: 'unreviewed', note: '' })
    assert.deepEqual(page.items[0]?.newValues?.removed_issue_ids, ['iss-1'])
    assert.throws(
      () =>
        mapAuditList({
          items: [
            {
              id: 4,
              occurred_at: '2026-12-03T15:08:00Z',
              event_type: 'resolution_changed',
              run_id: 'run-9',
              issue_id: 'iss-5',
              summary: 'Changed.',
              previous_values: { note: { nested: true } },
              new_values: null,
            },
          ],
        }),
      MapError,
    )
  })
})

function issueBase(phase: string) {
  return {
    id: 'iss-001',
    run_id: 'run-1043',
    phase,
    record_key: 'PAT-1001',
    check_id: 'CHK-01',
    check_name: 'Example check',
    explanation: 'Example explanation.',
    severity: 'medium',
    resolution: 'unreviewed',
    note: '',
    field: 'patient_ref',
  }
}
