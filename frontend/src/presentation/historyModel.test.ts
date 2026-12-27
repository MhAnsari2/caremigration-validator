import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  SAMPLE_FILES,
  countsRetained,
  excludedCount,
  guidedStory,
  historyStats,
  metricText,
  needsAttention,
} from './historyModel.ts'
import { EMPTY_EXTERNAL_COMPARISON } from '../types.ts'
import type { Run } from '../types.ts'

const here = dirname(fileURLToPath(import.meta.url))

function run(partial: Partial<Run> & Pick<Run, 'id' | 'status' | 'verificationStatus' | 'verificationMode'>): Run {
  return {
    name: partial.id,
    createdAt: '2026-12-07T10:34:00Z',
    sourceFileName: null,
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

describe('history dashboard stats', () => {
  it('counts the approved attention cases from the runs it is given', () => {
    const runs = [
      run({
        id: 'uploaded',
        status: 'migrated',
        verificationStatus: 'passed',
        verificationMode: 'independent',
        metrics: { recordsRead: 3, readinessRejected: 0, transformationRejected: 2, blockedAtLoad: 0, loaded: 1 },
      }),
      run({
        id: 'differences',
        status: 'migrated',
        verificationStatus: 'issues-found',
        verificationMode: 'demonstration',
        metrics: { recordsRead: 420, readinessRejected: 3, transformationRejected: 2, blockedAtLoad: 1, loaded: 414 },
      }),
      run({
        id: 'clean',
        status: 'migrated',
        verificationStatus: 'passed',
        verificationMode: 'demonstration',
        metrics: { recordsRead: 415, readinessRejected: 0, transformationRejected: 0, blockedAtLoad: 0, loaded: 415 },
      }),
      run({
        id: 'blocked',
        status: 'readiness-blocked',
        verificationStatus: 'not-run',
        verificationMode: 'demonstration',
        metrics: { recordsRead: 2, readinessRejected: 2, transformationRejected: 0, blockedAtLoad: 0, loaded: 0 },
      }),
      run({ id: 'failed', status: 'failed', verificationStatus: 'not-run', verificationMode: 'demonstration' }),
      run({
        id: 'ready',
        status: 'ready-to-migrate',
        verificationStatus: 'not-run',
        verificationMode: 'demonstration',
        metrics: { recordsRead: 80, readinessRejected: 1, transformationRejected: 0, blockedAtLoad: 0, loaded: 0 },
      }),
      run({
        id: 'verify-failed',
        status: 'migrated',
        verificationStatus: 'verification-failed',
        verificationMode: 'demonstration',
        metrics: { recordsRead: 50, readinessRejected: 0, transformationRejected: 0, blockedAtLoad: 0, loaded: 50 },
      }),
    ]

    assert.deepEqual(historyStats(runs), {
      totalRuns: 7,
      uploadedRuns: 1,
      storedTests: 6,
      migrated: 4,
      needsAttention: 6,
    })
    assert.equal(needsAttention(runs[0]), true)
    assert.equal(needsAttention(runs[2]), false)
    assert.equal(needsAttention(runs[5]), true)
    assert.equal(guidedStory(runs[0]).label, 'Verification passed')
    assert.equal(guidedStory(runs[1]).label, 'Differences found')
    assert.equal(guidedStory(runs[3]).label, 'Nothing to import')
    assert.equal(guidedStory(runs[4]).label, 'Could not be completed')
    assert.equal(guidedStory(runs[5]).label, 'Ready for conversion')
    assert.equal(excludedCount(runs[1]), 6)
    assert.equal(countsRetained(runs[4]), false)
    assert.equal(metricText(runs[4], 3), '—')
    assert.equal(metricText(runs[5], 0), '0')
  })

  it('counts a passed verification with rejected or blocked records once', () => {
    const passedWithRejects = run({
      id: 'passed-rejects',
      status: 'migrated',
      verificationStatus: 'passed',
      verificationMode: 'independent',
      metrics: { recordsRead: 3, readinessRejected: 0, transformationRejected: 2, blockedAtLoad: 0, loaded: 1 },
    })
    const passedWithBlocked = run({
      id: 'passed-blocked',
      status: 'migrated',
      verificationStatus: 'passed',
      verificationMode: 'independent',
      metrics: { recordsRead: 4, readinessRejected: 0, transformationRejected: 0, blockedAtLoad: 1, loaded: 3 },
    })
    const passedWithReadinessRejects = run({
      id: 'passed-readiness',
      status: 'migrated',
      verificationStatus: 'passed',
      verificationMode: 'independent',
      metrics: { recordsRead: 5, readinessRejected: 1, transformationRejected: 0, blockedAtLoad: 0, loaded: 4 },
    })
    const passedClean = run({
      id: 'passed-clean',
      status: 'migrated',
      verificationStatus: 'passed',
      verificationMode: 'independent',
      metrics: { recordsRead: 2, readinessRejected: 0, transformationRejected: 0, blockedAtLoad: 0, loaded: 2 },
    })
    const issuesAndRejects = run({
      id: 'both',
      status: 'migrated',
      verificationStatus: 'issues-found',
      verificationMode: 'demonstration',
      metrics: { recordsRead: 6, readinessRejected: 1, transformationRejected: 1, blockedAtLoad: 1, loaded: 3 },
    })

    assert.equal(needsAttention(passedWithRejects), true)
    assert.equal(needsAttention(passedWithReadinessRejects), true)
    assert.equal(needsAttention(passedWithBlocked), true)
    assert.equal(needsAttention(passedClean), false)
    assert.equal(historyStats([issuesAndRejects]).needsAttention, 1)
    assert.equal(historyStats([
      passedWithRejects,
      passedWithBlocked,
      passedClean,
      issuesAndRejects,
    ]).needsAttention, 3)
  })

  it('points sample downloads at the new migration screen', () => {
    for (const sample of SAMPLE_FILES) {
      assert.doesNotMatch(sample.detail, /above/i)
      assert.match(sample.detail, /new migration screen/)
    }
  })

  it('uses zeros for an empty history and does not invent a populated workspace', () => {
    assert.deepEqual(historyStats([]), {
      totalRuns: 0,
      uploadedRuns: 0,
      storedTests: 0,
      migrated: 0,
      needsAttention: 0,
    })
  })

  it('keeps the approved guided headline, illustration, and history surfaces in the app', () => {
    const guided = readFileSync(join(here, '../views/GuidedHistory.tsx'), 'utf8')
    const illustration = readFileSync(join(here, '../views/HistoryIllustration.tsx'), 'utf8')
    const professional = readFileSync(join(here, '../views/ProfessionalHistory.tsx'), 'utf8')
    const css = readFileSync(join(here, 'dashboard.css'), 'utf8')
    assert.match(guided, /Move data/)
    assert.match(guided, /with confidence\./)
    assert.match(guided, /HistoryIllustration/)
    assert.match(illustration, /history-route/)
    assert.match(illustration, /Source checked/)
    assert.match(illustration, /Count reconciled/)
    assert.match(professional, /history-metrics/)
    assert.match(professional, /history-table/)
    assert.match(css, /--history-deep: #103f3b/)
    assert.match(css, /\.history-hero/)
    assert.match(css, /\.history-run:first-child/)
  })
})
