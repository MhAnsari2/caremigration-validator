import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildSummary, formatShare } from './summaryModel.ts'
import { EMPTY_EXTERNAL_COMPARISON } from '../types.ts'
import type { MigrationIssue, Run, TargetProfile } from '../types.ts'

function run(partial: Partial<Run> & Pick<Run, 'id' | 'status' | 'verificationStatus' | 'verificationMode'>): Run {
  return {
    name: partial.name ?? partial.id,
    createdAt: '2026-12-07T10:34:00Z',
    sourceFileName: 'patients.csv',
    profileId: 'profile-patient-v1',
    profileVersion: 'v1',
    engineVersion: '0.1.0',
    metrics: {
      recordsRead: 0,
      readinessRejected: 0,
      transformationRejected: 0,
      blockedAtLoad: 0,
      loaded: 0,
    },
    verification: null,
    verificationAttempts: [],
    verificationAvailable: true,
    externalComparison: EMPTY_EXTERNAL_COMPARISON,
    ...partial,
  }
}

const profile: TargetProfile = {
  id: 'profile-patient-v1',
  name: 'Patient demographics v1',
  version: 'v1',
  entity: 'patient',
  inputContract: 'patient-demographics-csv',
  outputContract: 'patient-demographics',
  keyField: 'patient_id',
  fieldCount: 8,
  readinessCheckCount: 4,
  outputCheckCount: 4,
  sourceFields: [],
  targetFields: [],
}

const lengthIssue: MigrationIssue = {
  id: 'iss-1',
  runId: 'run-partial',
  recordKey: 'PAT-8302',
  checkId: 'OUT-LEN-01',
  checkName: 'Given name exceeds the maximum length',
  explanation: 'Given name is 41 characters and was not shortened.',
  severity: 'high',
  resolution: 'unreviewed',
  note: '',
  phase: 'transformation',
  field: 'given_name',
  sourceValue: 'A'.repeat(41),
  outputConstraint: 'max length 40',
}

describe('buildSummary', () => {
  it('treats a zero denominator as not applicable', () => {
    assert.equal(formatShare(1, 0), 'N/A')
    assert.equal(formatShare(1, 3), '33.3%')
    assert.equal(formatShare(3, 3), '100%')
  })

  it('does not present readiness as an import result', () => {
    const summary = buildSummary(run({
      id: 'run-ready',
      status: 'ready-to-migrate',
      verificationStatus: 'not-run',
      verificationMode: 'independent',
      metrics: {
        recordsRead: 80,
        readinessRejected: 1,
        transformationRejected: 0,
        blockedAtLoad: 0,
        loaded: 0,
      },
    }), [], profile)

    assert.equal(summary.kind, 'ready')
    assert.equal(summary.ring.caption, 'Ready')
    assert.equal(summary.ring.countLabel, '79 of 80')
    assert.equal(summary.imported, null)
    assert.match(summary.ring.aria, /not an import result/)
    assert.equal(summary.primary, 'migrate')
    assert.equal(summary.verificationChecks.length, 0)
    assert.match(summary.footnote, /Records moved stays 0/)
  })

  it('shows a blocked run as N/A rather than a full import', () => {
    const summary = buildSummary(run({
      id: 'run-blocked',
      status: 'readiness-blocked',
      verificationStatus: 'not-run',
      verificationMode: 'demonstration',
      metrics: {
        recordsRead: 2,
        readinessRejected: 2,
        transformationRejected: 0,
        blockedAtLoad: 0,
        loaded: 0,
      },
    }), [], null)

    assert.equal(summary.kind, 'blocked')
    assert.equal(summary.ring.share, null)
    assert.equal(summary.ring.center, 'N/A')
    assert.equal(summary.primary, 'review')
    assert.equal(summary.secondary, 'new-run')
    assert.equal(summary.demonstration, true)
    assert.doesNotMatch(summary.primaryLabel, /Convert and import/)
  })

  it('keeps a partial import distinct from a passed verification', () => {
    const summary = buildSummary(run({
      id: 'run-partial',
      name: 'Transformation rejection',
      status: 'migrated',
      verificationStatus: 'passed',
      verificationMode: 'independent',
      sourceFileName: 'transformation-rejection.csv',
      metrics: {
        recordsRead: 3,
        readinessRejected: 0,
        transformationRejected: 2,
        blockedAtLoad: 0,
        loaded: 1,
      },
      verification: {
        expectedRecords: 1,
        targetRecordsFound: 1,
        matching: 1,
        missing: 0,
        unexpected: 0,
        changed: 0,
      },
    }), [lengthIssue], profile)

    assert.equal(summary.kind, 'verified')
    assert.equal(summary.ring.center, '33.3%')
    assert.equal(summary.ring.caption, 'Imported')
    assert.equal(summary.imported, 1)
    assert.equal(summary.excluded, 2)
    assert.equal(summary.verificationChecks.every((check) => check.met), true)
    assert.match(summary.verificationNote, /not whether all source records were imported/)
    assert.match(summary.verificationBody, /not the import share/)
    assert.equal(summary.primary, 'review')
    assert.equal(summary.secondary, 'verify-again')
    assert.equal(summary.rules[0]?.checkId, 'OUT-LEN-01')
    assert.equal(summary.kpis[1]?.detail, '33.3% of source')
    assert.equal(summary.kpis[4]?.detail, '100% of expected')
    assert.equal(summary.throughput[3]?.count, 1)
    assert.equal(summary.throughput[4]?.count, 1)
    assert.match(summary.footnote, /3 read = 0 readiness rejected \+ 2 transformation rejected \+ 0 blocked at load \+ 1 loaded/)
  })

  it('does not turn a failed verification into a success ring', () => {
    const summary = buildSummary(run({
      id: 'run-verify-failed',
      status: 'migrated',
      verificationStatus: 'verification-failed',
      verificationMode: 'independent',
      verificationError: 'connection refused',
      metrics: {
        recordsRead: 50,
        readinessRejected: 0,
        transformationRejected: 0,
        blockedAtLoad: 0,
        loaded: 50,
      },
      verification: {
        expectedRecords: 50,
        targetRecordsFound: 50,
        matching: 50,
        missing: 0,
        unexpected: 0,
        changed: 0,
      },
      verificationAttempts: [
        {
          attemptedAt: '2026-08-14T10:20:00Z',
          outcome: 'passed',
          summary: '50 expected records present and unchanged.',
        },
        {
          attemptedAt: '2026-08-14T10:28:00Z',
          outcome: 'verification-failed',
          summary: 'The target schema could not be read.',
        },
      ],
    }), [], profile)

    assert.equal(summary.kind, 'verify-failed')
    assert.equal(summary.verificationChecks.length, 0)
    assert.equal(summary.ring.center, '100%')
    assert.equal(summary.ring.caption, 'Imported')
    assert.match(summary.detail, /not a passed comparison/)
    assert.match(summary.lastCompleted ?? '', /Last completed comparison/)
    assert.equal(summary.kpis[4]?.label, 'Last match')
    assert.equal(summary.kpis[4]?.value, '50')
    assert.match(summary.kpis[4]?.detail ?? '', /not this attempt/)
    assert.equal(summary.throughput[4]?.count, null)
    assert.equal(summary.primary, 'verify')
  })

  it('does not offer verify again on a stored demonstration', () => {
    const summary = buildSummary(run({
      id: 'run-1043',
      status: 'migrated',
      verificationStatus: 'issues-found',
      verificationMode: 'demonstration',
      metrics: {
        recordsRead: 420,
        readinessRejected: 3,
        transformationRejected: 2,
        blockedAtLoad: 1,
        loaded: 414,
      },
      verification: {
        expectedRecords: 414,
        targetRecordsFound: 414,
        matching: 412,
        missing: 1,
        unexpected: 1,
        changed: 1,
      },
    }), [], null)

    assert.equal(summary.kind, 'differences')
    assert.equal(summary.reviewPhase, undefined)
    assert.equal(summary.secondary, null)
    assert.equal(summary.blockedAnomaly, true)
    assert.match(summary.verificationBody, /not the import share/)
    assert.equal(summary.demonstration, true)
  })

  it('keeps a failed run from inventing counts', () => {
    const summary = buildSummary(run({
      id: 'run-1040',
      name: 'Cutover rehearsal 1',
      status: 'failed',
      verificationStatus: 'not-run',
      verificationMode: 'demonstration',
      errorMessage: 'row 14 has 7 columns but the header declares 9',
      metrics: {
        recordsRead: 0,
        readinessRejected: 0,
        transformationRejected: 0,
        blockedAtLoad: 0,
        loaded: 0,
      },
    }), [], null)

    assert.equal(summary.kind, 'failed')
    assert.equal(summary.ring.share, null)
    assert.equal(summary.fileCount, null)
    assert.equal(summary.imported, null)
    assert.equal(summary.primary, 'back')
    assert.equal(summary.kpis[0]?.value, '—')
    assert.equal(summary.kpis[1]?.value, '—')
    assert.equal(summary.kpis[1]?.detail, 'Not retained')
  })

  it('names a revised run without treating the parent as changed', () => {
    const summary = buildSummary(run({
      id: 'run-child',
      status: 'migrated',
      verificationStatus: 'not-run',
      verificationMode: 'independent',
      revisedFromRunId: 'run-parent',
      correctionGeneration: 2,
      metrics: {
        recordsRead: 2,
        readinessRejected: 0,
        transformationRejected: 0,
        blockedAtLoad: 0,
        loaded: 2,
      },
    }), [], profile)

    assert.equal(summary.kind, 'partial')
    assert.match(summary.detail, /run-parent/)
    assert.match(summary.detail, /was not changed/)
    assert.equal(summary.primary, 'verify')
    assert.match(summary.verificationBody, /not a verification result/)
  })
})
