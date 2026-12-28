import { formatNumber, formatTimestamp } from '../display.ts'
import type { Run, TargetProfile } from '../types.ts'

/** Presentation tones for the approved history status chips. */
export type HistoryTone = 'success' | 'warning' | 'danger' | 'info' | 'neutral'

export interface HistoryStats {
  totalRuns: number
  uploadedRuns: number
  storedTests: number
  migrated: number
  needsAttention: number
}

export interface GuidedStory {
  label: string
  tone: HistoryTone
  icon: 'check' | 'alert' | 'arrow'
}

export interface SampleFile {
  href: string
  title: string
  shortLabel: string
  detail: string
}

/**
 * Synthetic files shared by history and the new migration screen.
 * Downloading one does not upload it.
 */
export const SAMPLE_FILES: readonly SampleFile[] = [
  {
    href: '/demonstrations/successful-migration.csv',
    title: 'Successful migration',
    shortLabel: 'success',
    detail: 'Download, then choose the file on the new migration screen. 2 records move and match.',
  },
  {
    href: '/demonstrations/readiness-rejection.csv',
    title: 'Readiness rejection',
    shortLabel: 'readiness rejection',
    detail: 'Download, then choose the file on the new migration screen. 5 records are invalid and nothing is imported.',
  },
  {
    href: '/demonstrations/transformation-rejection.csv',
    title: 'Transformation rejection',
    shortLabel: 'transformation rejection',
    detail: 'Download, then choose the file on the new migration screen. 2 records have conversion errors and 1 record moves.',
  },
  {
    href: '/demonstrations/patients-1000-mixed.csv',
    title: '1,000 records with errors',
    shortLabel: '1,000 mixed',
    detail: 'Choose this file on the new migration screen. 10 fail readiness, 10 fail conversion and 980 match.',
  },
  {
    href: '/demonstrations/patients-10000-valid.csv',
    title: '10,000 valid records',
    shortLabel: '10,000 valid',
    detail: 'Choose this file on the new migration screen. All 10,000 records should load and match.',
  },
]

function hasRejectedOrBlockedRecords(run: Run): boolean {
  return (
    run.metrics.readinessRejected > 0
    || run.metrics.transformationRejected > 0
    || run.metrics.blockedAtLoad > 0
  )
}

/**
 * One run counts once. Rejected or blocked records count even when verification passed.
 * A failed run, a blocked readiness result, or a failed or differing verification also counts.
 */
export function needsAttention(run: Run): boolean {
  return (
    run.status === 'failed'
    || run.status === 'readiness-blocked'
    || run.verificationStatus === 'issues-found'
    || run.verificationStatus === 'verification-failed'
    || hasRejectedOrBlockedRecords(run)
  )
}

/** Counts come from the runs currently loaded. Nothing here is a prototype fixture total. */
export function historyStats(runs: readonly Run[]): HistoryStats {
  let uploadedRuns = 0
  let storedTests = 0
  let migrated = 0
  let attention = 0
  for (const run of runs) {
    if (run.verificationMode === 'demonstration') {
      storedTests += 1
    } else {
      uploadedRuns += 1
    }
    if (run.status === 'migrated') {
      migrated += 1
    }
    if (needsAttention(run)) {
      attention += 1
    }
  }
  return {
    totalRuns: runs.length,
    uploadedRuns,
    storedTests,
    migrated,
    needsAttention: attention,
  }
}

/**
 * Guided combines the migration stage and the verification outcome into one
 * plain-language status. A completed comparison takes precedence over "Migrated".
 */
export function guidedStory(run: Run): GuidedStory {
  if (run.verificationStatus === 'passed') {
    return { label: 'Verification passed', tone: 'success', icon: 'check' }
  }
  if (run.verificationStatus === 'issues-found') {
    return { label: 'Differences found', tone: 'warning', icon: 'alert' }
  }
  if (run.verificationStatus === 'verification-failed') {
    return { label: 'Verification failed', tone: 'danger', icon: 'alert' }
  }
  if (run.status === 'failed') {
    return { label: 'Could not be completed', tone: 'danger', icon: 'alert' }
  }
  if (run.status === 'readiness-blocked') {
    return { label: 'Nothing to import', tone: 'warning', icon: 'alert' }
  }
  if (run.status === 'ready-to-migrate') {
    return { label: 'Ready for conversion', tone: 'info', icon: 'arrow' }
  }
  if (run.status === 'transformed') {
    return { label: 'Ready to load', tone: 'info', icon: 'arrow' }
  }
  if (run.status === 'migrated') {
    return { label: 'Records moved', tone: 'success', icon: 'check' }
  }
  return { label: 'Created', tone: 'neutral', icon: 'arrow' }
}

export function isUploadedSource(run: Run): boolean {
  return run.verificationMode !== 'demonstration'
}

/** Failed runs and runs that never recorded a read keep the previous "not retained" treatment. */
export function countsRetained(run: Run): boolean {
  return run.status !== 'failed' && run.metrics.recordsRead > 0
}

export function excludedCount(run: Run): number {
  return (
    run.metrics.readinessRejected
    + run.metrics.transformationRejected
    + run.metrics.blockedAtLoad
  )
}

export function metricText(run: Run, value: number): string {
  if (!countsRetained(run)) {
    return '—'
  }
  return formatNumber(value)
}

export function historyTimestamp(value: string): string {
  const formatted = formatTimestamp(value)
  if (/Z$|[+-]00:?00$/.test(value.trim())) {
    return `${formatted} UTC`
  }
  return formatted
}

export function profileLabel(run: Run, profiles: readonly TargetProfile[]): string {
  const profile = profiles.find((item) => item.id === run.profileId)
  const name = profile?.name ?? run.profileId
  const version = run.profileVersion || profile?.version || ''
  return version ? `${name} ${version}` : name
}

export function professionalHint(run: Run): string {
  if (run.verificationMode === 'demonstration') {
    return `Stored test migration · ${run.id} · ${run.profileVersion} · ${run.engineVersion}`
  }
  return `Uploaded source file · ${run.profileId} ${run.profileVersion} · engine ${run.engineVersion}`
}

export function runCountLabel(count: number): string {
  const noun = count === 1 ? 'run' : 'runs'
  return `Newest first · ${formatNumber(count)} ${noun}`
}

export function dashboardKicker(profiles: readonly TargetProfile[], runs: readonly Run[]): string {
  const profileId = profiles[0]?.id ?? runs[0]?.profileId
  return profileId ? `Synthetic demo · ${profileId}` : 'Synthetic demo'
}
