import type {
  IssuePhase,
  ResolutionStatus,
  RunStatus,
  Severity,
  VerificationStatus,
} from './types.ts'

type BadgeTone = 'neutral' | 'success' | 'danger' | 'warning' | 'info'

export const runStatusTone: Record<RunStatus, BadgeTone> = {
  'created': 'neutral',
  'readiness-blocked': 'warning',
  'ready-to-migrate': 'info',
  'transformed': 'info',
  'migrated': 'success',
  'failed': 'danger',
}

export const verificationStatusTone: Record<VerificationStatus, BadgeTone> = {
  'not-run': 'neutral',
  'passed': 'success',
  'issues-found': 'warning',
  'verification-failed': 'danger',
}

export const phaseTone: Record<IssuePhase, BadgeTone> = {
  readiness: 'info',
  transformation: 'warning',
  loading: 'danger',
  verification: 'info',
  'external-comparison': 'info',
}

export const severityTone: Record<Severity, BadgeTone> = {
  high: 'danger',
  medium: 'warning',
  low: 'neutral',
}

export const resolutionTone: Record<ResolutionStatus, BadgeTone> = {
  'unreviewed': 'neutral',
  'confirmed-defect': 'danger',
  'false-positive': 'info',
  'accepted': 'success',
}

export function formatNumber(value: number): string {
  return value.toLocaleString('en-GB')
}

/** Show an ISO UTC timestamp as `YYYY-MM-DD HH:MM` without shifting the clock time. */
export function formatTimestamp(value: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(value)
  if (!match) {
    return value
  }
  return `${match[1]} ${match[2]}`
}
