import { formatTimestamp } from '../display'
import {
  RESOLUTION_LABELS,
  RUN_STATUS_LABELS,
  VERIFICATION_STATUS_LABELS,
} from '../types'
import type { AuditEvent, AuditValue, ResolutionStatus, RunStatus, VerificationStatus } from '../types'

interface AuditHistoryProps {
  events: AuditEvent[]
  loading: boolean
  error: string | null
  emptyText: string
}

const VALUE_LABELS: Record<string, string> = {
  name: 'Name',
  source_file_name: 'Source file',
  profile_id: 'Profile',
  profile_version: 'Profile version',
  engine_version: 'Engine version',
  status: 'Status',
  records_read: 'Records read',
  readiness_rejected: 'Readiness rejected',
  records_eligible: 'Eligible records',
  transformation_rejected: 'Transformation rejected',
  blocked_at_load: 'Blocked at load',
  loaded: 'Loaded',
  verification_status: 'Verification',
  outcome: 'Outcome',
  comparison_source: 'Comparison source',
  content_hash: 'Content hash',
  mapping_hash: 'Mapping hash',
  snapshot_content_hash: 'Expectation hash',
  summary: 'Summary',
  expected_records: 'Expected records',
  target_records_found: 'Target records found',
  matching: 'Matching',
  missing: 'Missing',
  unexpected: 'Unexpected',
  changed: 'Changed',
  removed_issue_ids: 'Removed issues',
  historical_issue_ids: 'Historical findings',
  resolution: 'Resolution',
  note: 'Note',
}

function AuditHistory({ events, loading, error, emptyText }: AuditHistoryProps) {
  if (loading && events.length === 0) {
    return <p className="audit-status">Loading audit history.</p>
  }
  if (error) {
    return <p className="audit-status">{error}</p>
  }
  if (events.length === 0) {
    return <p className="audit-status">{emptyText}</p>
  }
  return (
    <ol className="audit-list">
      {events.map((event) => (
        <li key={event.id} className="audit-list__item">
          <p className="audit-list__time">
            <time dateTime={event.occurredAt}>{formatTimestamp(event.occurredAt)} UTC</time>
          </p>
          <p className="audit-list__summary">{event.summary}</p>
          <AuditValues event={event} />
        </li>
      ))}
    </ol>
  )
}

function AuditValues({ event }: { event: AuditEvent }) {
  const rows = changedRows(event.previousValues, event.newValues)
  if (rows.length === 0) {
    return null
  }
  return (
    <dl className="audit-values">
      {rows.map((row) => (
        <div key={row.key} className="audit-values__row">
          <dt>{VALUE_LABELS[row.key] ?? row.key}</dt>
          <dd>{row.text}</dd>
        </div>
      ))}
    </dl>
  )
}

function changedRows(
  previous: Record<string, AuditValue> | null,
  next: Record<string, AuditValue> | null,
): { key: string; text: string }[] {
  if (!previous && !next) {
    return []
  }
  const keys = [...new Set([...(previous ? Object.keys(previous) : []), ...(next ? Object.keys(next) : [])])]
  return keys.flatMap((key) => {
    const before = previous?.[key]
    const after = next?.[key]
    if (previous && next) {
      if (sameValue(before, after)) {
        return []
      }
      return [{ key, text: `${formatAuditValue(key, before)} → ${formatAuditValue(key, after)}` }]
    }
    const value = next ? after : before
    if (Array.isArray(value) && value.length === 0) {
      return []
    }
    return [{ key, text: formatAuditValue(key, value) }]
  })
}

function sameValue(left: AuditValue | undefined, right: AuditValue | undefined): boolean {
  if (Array.isArray(left) || Array.isArray(right)) {
    return JSON.stringify(left ?? null) === JSON.stringify(right ?? null)
  }
  return left === right
}

function formatAuditValue(key: string, value: AuditValue | undefined): string {
  if (value === undefined || value === null || value === '') {
    return '—'
  }
  if (Array.isArray(value)) {
    return value.length === 0 ? '—' : value.join(', ')
  }
  if (typeof value !== 'string') {
    return String(value)
  }
  if (key === 'resolution' && isResolution(value)) {
    return RESOLUTION_LABELS[value]
  }
  if ((key === 'verification_status' || key === 'outcome') && isVerificationStatus(value)) {
    return VERIFICATION_STATUS_LABELS[value]
  }
  if (key === 'status' && isRunStatus(value)) {
    return RUN_STATUS_LABELS[value]
  }
  return value
}

function isResolution(value: string): value is ResolutionStatus {
  return value in RESOLUTION_LABELS
}

function isVerificationStatus(value: string): value is VerificationStatus {
  return value in VERIFICATION_STATUS_LABELS
}

function isRunStatus(value: string): value is RunStatus {
  return value in RUN_STATUS_LABELS
}

export default AuditHistory
