import { useId } from 'react'
import Badge from './Badge'
import { phaseTone, resolutionTone, severityTone } from '../display'
import AuditHistory from './AuditHistory'
import {
  FINDING_LABELS,
  PHASE_LABELS,
  RESOLUTION_LABELS,
  isComparisonIssue,
  RESOLUTION_ORDER,
  SEVERITY_LABELS,
} from '../types'
import type { PresentationMode } from '../presentation/mode'
import type { AuditEvent, MigrationIssue, ResolutionStatus } from '../types'

interface ExceptionDetailProps {
  issue: MigrationIssue
  mode: PresentationMode
  auditEvents: AuditEvent[]
  auditLoading: boolean
  auditError: string | null
  onResolutionChange: (id: string, resolution: ResolutionStatus) => void
  onNoteChange: (id: string, note: string) => void
}

function ExceptionDetail({
  mode,
  issue,
  auditEvents,
  auditLoading,
  auditError,
  onResolutionChange,
  onNoteChange,
}: ExceptionDetailProps) {
  const baseId = useId()

  return (
    <>
      <div className="detail-badges">
        <Badge tone={severityTone[issue.severity]}>{SEVERITY_LABELS[issue.severity]}</Badge>
        <Badge tone={phaseTone[issue.phase]}>{PHASE_LABELS[issue.phase]}</Badge>
        <Badge tone={resolutionTone[issue.resolution]}>
          {RESOLUTION_LABELS[issue.resolution]}
        </Badge>
        {isComparisonIssue(issue) ? (
          <Badge tone={issue.current ? 'info' : 'neutral'}>
            {issue.current ? 'Current finding' : 'Historical finding'}
          </Badge>
        ) : null}
      </div>

      <h3 className="detail-heading">{mode === 'guided' ? 'What happened' : 'What went wrong'}</h3>
      <p className="detail-rule">{issue.checkName}</p>
      <p className="detail-explanation"><code>{issue.checkId}</code></p>
      <p className="detail-explanation">{issue.explanation}</p>

      {issue.phase === 'readiness' ? (
        <>
          <h3 className="detail-heading">
            Source value <code className="detail-field">{issue.field}</code>
          </h3>
          <div className="compare-grid">
            <div className="compare-cell compare-cell--source">
              <span className="compare-cell__label">In the source file</span>
              <span className="compare-cell__value">{issue.sourceValue}</span>
            </div>
          </div>
        </>
      ) : null}

      {issue.phase === 'transformation' ? (
        <>
          <h3 className="detail-heading">
            Why a valid target record could not be produced{' '}
            <code className="detail-field">{issue.field}</code>
          </h3>
          <div className="compare-grid">
            <div className="compare-cell compare-cell--source">
              <span className="compare-cell__label">Source value</span>
              <span className="compare-cell__value">{issue.sourceValue}</span>
            </div>
            <div className="compare-cell compare-cell--target">
              <span className="compare-cell__label">Output contract violated</span>
              <span className="compare-cell__value">{issue.outputConstraint}</span>
            </div>
          </div>
        </>
      ) : null}

      {issue.phase === 'loading' ? (
        <>
          <h3 className="detail-heading">
            Database constraint that refused the record{' '}
            <code className="detail-field">{issue.field}</code>
          </h3>
          <div className="compare-grid">
            <div className="compare-cell compare-cell--target">
              <span className="compare-cell__label">Constraint</span>
              <span className="compare-cell__value">{issue.databaseConstraint}</span>
            </div>
            <div className="compare-cell compare-cell--source">
              <span className="compare-cell__label">Value attempted</span>
              <span className="compare-cell__value">{issue.attemptedValue}</span>
            </div>
          </div>
          <p className="detail-explanation">
            This record already passed target-format validation. A refusal at load means the
            profile and the target schema disagree — treat it as an anomaly, not a routine
            rejection.
          </p>
        </>
      ) : null}

      {isComparisonIssue(issue) ? (
        <>
          <h3 className="detail-heading">
            {FINDING_LABELS[issue.finding]}{' '}
            <code className="detail-field">{issue.field}</code>
          </h3>
          <div className="compare-grid">
            <div className="compare-cell compare-cell--source">
              <span className="compare-cell__label">
                {issue.phase === 'external-comparison' ? 'Expected in the snapshot' : 'Expected in target'}
              </span>
              <span className="compare-cell__value">{issue.expectedValue}</span>
            </div>
            <div className="compare-cell compare-cell--target">
              <span className="compare-cell__label">
                {issue.phase === 'external-comparison' ? 'Found in the exported file' : 'Found in target'}
              </span>
              <span className="compare-cell__value">{issue.foundValue}</span>
            </div>
          </div>
        </>
      ) : null}

      <h3 className="detail-heading">{mode === 'guided' ? 'Review decision' : 'Resolution'}</h3>
      <p className="detail-explanation">
        Saving this decision records a review note. It does not change the source and it does not create a revised migration.
      </p>

      <div className="field">
        <label className="field__label" htmlFor={`${baseId}-status`}>
          {mode === 'guided' ? 'Decision' : 'Resolution'}
        </label>
        <select
          id={`${baseId}-status`}
          className="select-input"
          value={issue.resolution}
          onChange={(event) =>
            onResolutionChange(issue.id, event.target.value as ResolutionStatus)
          }
        >
          {RESOLUTION_ORDER.map((status) => (
            <option key={status} value={status}>
              {RESOLUTION_LABELS[status]}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={`${baseId}-note`}>
          Note
        </label>
        <textarea
          id={`${baseId}-note`}
          className="textarea-input"
          rows={3}
          value={issue.note}
          placeholder="What did you decide, and why?"
          onChange={(event) => onNoteChange(issue.id, event.target.value)}
        />
      </div>

      <h3 className="detail-heading">Decision history</h3>
      <AuditHistory
        events={auditEvents}
        loading={auditLoading}
        error={auditError}
        emptyText="No resolution changes are recorded for this issue."
      />

      <div className="detail-footer">
        <p className="detail-footnote">
          Check <code>{issue.checkId}</code>. Saved with this run. The history does not name a
          person.
        </p>
      </div>
    </>
  )
}

export default ExceptionDetail
