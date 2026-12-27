import { useEffect, useId, useRef, useState } from 'react'
import Badge from '../components/Badge'
import Drawer from '../components/Drawer'
import EmptyState from '../components/EmptyState'
import ExceptionDetail from '../components/ExceptionDetail'
import SourceCorrection from '../components/SourceCorrection'
import { phaseTone, resolutionTone, severityTone } from '../display'
import type { CorrectionController } from '../hooks/useCorrectionDraft'
import type { PresentationMode } from '../presentation/mode'
import {
  PHASE_LABELS,
  isComparisonIssue,
  PHASE_ORDER,
  RESOLUTION_LABELS,
  RESOLUTION_ORDER,
  SEVERITY_LABELS,
  SEVERITY_ORDER,
} from '../types'
import type {
  AuditEvent,
  IssueFilters,
  IssuePhase,
  MigrationIssue,
  ResolutionStatus,
  Run,
  Severity,
  View,
} from '../types'

interface ExceptionExplorerViewProps {
  mode: PresentationMode
  run: Run
  issues: MigrationIssue[]
  runIssues: MigrationIssue[]
  totalIssues: number
  corrections: CorrectionController
  issuesLoading: boolean
  issuesError: string | null
  initialPhase?: IssuePhase
  initialSeverity?: Severity
  onNavigate: (view: View) => void
  onFiltersChange: (filters: IssueFilters) => void
  onRetry: () => void
  onResolutionChange: (id: string, resolution: ResolutionStatus) => void
  onNoteChange: (id: string, note: string) => void
  auditEvents: AuditEvent[]
  auditLoading: boolean
  auditError: string | null
  onExport: (filters: IssueFilters) => Promise<void>
}

function guidedPhase(phase: IssuePhase): string {
  if (phase === 'readiness') return 'Invalid source records'
  if (phase === 'transformation') return 'Conversion errors'
  if (phase === 'loading') return 'Failed to import'
  if (phase === 'external-comparison') return 'Exported file'
  return 'Verification'
}

function valuePair(issue: MigrationIssue): { leftLabel: string; left: string; rightLabel: string; right: string } {
  if (issue.phase === 'readiness') {
    return { leftLabel: 'Source value', left: issue.sourceValue || '—', rightLabel: 'Check', right: issue.field }
  }
  if (issue.phase === 'transformation') {
    return { leftLabel: 'Source value', left: issue.sourceValue || '—', rightLabel: 'Constraint', right: issue.outputConstraint }
  }
  if (issue.phase === 'loading') {
    return { leftLabel: 'Attempted value', left: issue.attemptedValue || '—', rightLabel: 'Constraint', right: issue.databaseConstraint }
  }
  if (issue.phase === 'external-comparison') {
    return {
      leftLabel: 'Expected in the snapshot',
      left: issue.expectedValue || '—',
      rightLabel: 'Found in the exported file',
      right: issue.foundValue || '—',
    }
  }
  return { leftLabel: 'Expected', left: issue.expectedValue || '—', rightLabel: 'Found', right: issue.foundValue || '—' }
}

function issueSubtitle(issue: MigrationIssue): string {
  if (issue.phase === 'verification') {
    return issue.finding === 'missing'
      ? 'Missing from target'
      : issue.finding === 'unexpected'
        ? 'Unexpected in target'
        : 'Changed in target'
  }
  if (issue.phase === 'external-comparison') {
    return issue.finding === 'missing'
      ? 'Missing from the exported file'
      : issue.finding === 'unexpected'
        ? 'Unexpected in the exported file'
        : 'Changed in the exported file'
  }
  return PHASE_LABELS[issue.phase]
}

function ExceptionExplorerView({
  mode,
  run,
  issues,
  runIssues,
  totalIssues,
  corrections,
  issuesLoading,
  issuesError,
  initialPhase,
  initialSeverity,
  onNavigate,
  onFiltersChange,
  onRetry,
  onResolutionChange,
  onNoteChange,
  auditEvents,
  auditLoading,
  auditError,
  onExport,
}: ExceptionExplorerViewProps) {
  const baseId = useId()
  const resolutionFilterRef = useRef<HTMLSelectElement>(null)
  const focusedRequest = useRef(0)
  const [focusRequest, setFocusRequest] = useState(0)
  const [filters, setFilters] = useState<IssueFilters>({
    search: '',
    phase: initialPhase ?? 'all',
    severity: initialSeverity ?? 'all',
    resolution: 'all',
  })
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)

  useEffect(() => {
    onFiltersChange(filters)
  }, [filters, onFiltersChange])

  if (selectedId !== null && !issues.some((issue) => issue.id === selectedId)) {
    setSelectedId(null)
    setFocusRequest(focusRequest + 1)
  }

  useEffect(() => {
    if (focusRequest === 0 || focusRequest === focusedRequest.current) {
      return
    }
    focusedRequest.current = focusRequest
    resolutionFilterRef.current?.focus()
  }, [focusRequest])

  const selectedIssue = issues.find((issue) => issue.id === selectedId) ?? null

  const moreFiltersActive = filters.severity !== 'all'
  const filtersActive =
    moreFiltersActive ||
    filters.search.trim().length > 0 ||
    filters.resolution !== 'all' ||
    filters.phase !== 'all'
  const waitingForIssues = issuesLoading && issues.length === 0

  function clearFilters() {
    setFilters({ search: '', phase: 'all', severity: 'all', resolution: 'all' })
  }

  async function exportResults() {
    setExporting(true)
    setExportError(null)
    try {
      await onExport(filters)
    } catch (error) {
      setExportError(error instanceof Error && error.message ? error.message : 'The export failed.')
    } finally {
      setExporting(false)
    }
  }

  const guided = mode === 'guided'
  const unreviewed = runIssues.filter((issue) => issue.resolution === 'unreviewed').length
  const high = runIssues.filter((issue) => issue.severity === 'high').length
  const historical = runIssues.filter((issue) => isComparisonIssue(issue) && !issue.current).length

  return (
    <div className={`issue-explorer${guided ? ' issue-explorer--guided' : ' issue-explorer--professional'}`}>
      <div className="view__header">
        <div>
          <button
            type="button"
            className="back-link"
            onClick={() => onNavigate({ name: 'summary', runId: run.id })}
          >
            {guided ? 'Back to results' : 'Run summary'}
          </button>
          <h1 className="view__title">{guided ? 'Review issues' : 'Exception explorer'}</h1>
          <p className="view__lede">
            {guided
              ? `${run.name}. Review what happened and record a decision. A decision does not change the source.`
              : `${run.name} · ${totalIssues} stored issues. Open a row to inspect values, the rule, and the resolution.`}
          </p>
        </div>
        <div className="export-slot">
          <button
            type="button"
            className="button"
            onClick={() => void exportResults()}
            disabled={exporting}
          >
            {exporting ? 'Preparing export…' : 'Export results'}
          </button>
          <p className="export-slot__note">
            {exportError ??
              'Downloads every stored issue matching these filters, including issues past the first page.'}
          </p>
        </div>
      </div>

      <div className="issue-metrics" aria-label="Issue counts">
        <div><span>Stored issues</span><strong>{issuesLoading ? '—' : totalIssues}</strong></div>
        <div><span>{guided ? 'Unreviewed' : 'Unreviewed'}</span><strong>{issuesLoading ? '—' : unreviewed}</strong></div>
        <div><span>High severity</span><strong>{issuesLoading ? '—' : high}</strong></div>
        <div><span>{guided ? 'Earlier findings' : 'Historical findings'}</span><strong>{issuesLoading ? '—' : historical}</strong></div>
      </div>

      <div className="toolbar">
        <div className="toolbar__field toolbar__field--search">
          <label className="field__label" htmlFor={`${baseId}-search`}>
            Search
          </label>
          <input
            id={`${baseId}-search`}
            type="search"
            className="text-input"
            placeholder="Record, check or field"
            value={filters.search}
            onChange={(event) =>
              setFilters((current) => ({ ...current, search: event.target.value }))
            }
          />
        </div>

        <div className="toolbar__field">
          <label className="field__label" htmlFor={`${baseId}-phase`}>
            {guided ? 'What happened' : 'Stage'}
          </label>
          <select
            id={`${baseId}-phase`}
            className="select-input"
            value={filters.phase}
            onChange={(event) =>
              setFilters((current) => ({
                ...current,
                phase: event.target.value as IssueFilters['phase'],
              }))
            }
          >
            <option value="all">All stages</option>
            {PHASE_ORDER.map((phase) => (
              <option key={phase} value={phase}>
                {guided ? guidedPhase(phase) : PHASE_LABELS[phase]}
              </option>
            ))}
          </select>
        </div>

        <div className="toolbar__field">
          <label className="field__label" htmlFor={`${baseId}-resolution`}>
            {guided ? 'Review decision' : 'Resolution'}
          </label>
          <select
            id={`${baseId}-resolution`}
            ref={resolutionFilterRef}
            className="select-input"
            value={filters.resolution}
            onChange={(event) =>
              setFilters((current) => ({
                ...current,
                resolution: event.target.value as IssueFilters['resolution'],
              }))
            }
          >
            <option value="all">All</option>
            {RESOLUTION_ORDER.map((status) => (
              <option key={status} value={status}>
                {RESOLUTION_LABELS[status]}
              </option>
            ))}
          </select>
        </div>

        <details className="more-filters" open={moreFiltersActive}>
          <summary className="more-filters__summary">
            More filters
            {moreFiltersActive ? (
              <span className="more-filters__dot" aria-hidden="true" />
            ) : null}
          </summary>
          <div className="more-filters__body">
            <div className="toolbar__field">
              <label className="field__label" htmlFor={`${baseId}-severity`}>
                Severity
              </label>
              <select
                id={`${baseId}-severity`}
                className="select-input"
                value={filters.severity}
                onChange={(event) =>
                  setFilters((current) => ({
                    ...current,
                    severity: event.target.value as IssueFilters['severity'],
                  }))
                }
              >
                <option value="all">All severities</option>
                {SEVERITY_ORDER.map((severity) => (
                  <option key={severity} value={severity}>
                    {SEVERITY_LABELS[severity]}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </details>

        <div className="toolbar__end">
          <p className="result-count" aria-live="polite">
            {issuesLoading ? 'Loading issues' : `${issues.length} of ${totalIssues} issues`}
          </p>
          <button
            type="button"
            className="button button--subtle"
            onClick={clearFilters}
            disabled={!filtersActive}
          >
            Clear filters
          </button>
        </div>
      </div>

      {issuesError ? (
        <EmptyState
          title="Issues could not be loaded"
          description={issuesError}
          action={
            <button type="button" className="button" onClick={onRetry}>
              Try again
            </button>
          }
        />
      ) : waitingForIssues ? (
        <EmptyState
          title="Loading issues"
          description="Fetching the issues that need review."
        />
      ) : issues.length === 0 ? (
        <EmptyState
          title="Nothing matches these filters"
          description="Adjust or clear the filters to see more issues."
          action={
            <button type="button" className="button" onClick={clearFilters}>
              Clear filters
            </button>
          }
        />
      ) : (
        guided ? (
          <div className="issue-list">
            {issues.map((issue) => {
              const values = valuePair(issue)
              return (
                <article key={issue.id} className="issue-card">
                  <div>
                    <h2>{issue.checkName}</h2>
                    <p>
                      Record <code>{issue.recordKey}</code>
                      {' · '}
                      {issue.field}
                      {' · '}
                      {RESOLUTION_LABELS[issue.resolution]}
                      {isComparisonIssue(issue) && !issue.current ? ' · Earlier finding' : ''}
                    </p>
                    <div className="value-compare">
                      <span>{values.leftLabel} <b>{values.left}</b></span>
                      <span>{values.rightLabel} <b>{values.right}</b></span>
                    </div>
                    <p className="issue-card__rule"><code>{issue.checkId}</code></p>
                  </div>
                  <button type="button" className="button" onClick={() => setSelectedId(issue.id)}>
                    Review record
                    <span className="visually-hidden"> {issue.recordKey}</span>
                  </button>
                </article>
              )
            })}
          </div>
        ) : (
          <>
            <p className="scroll-note">Scroll horizontally to see every column.</p>
            <div className="table-scroll" tabIndex={0} aria-label="Issues, scrolls horizontally">
              <table className="data-table data-table--selectable">
                <caption className="visually-hidden">Issues matching the current filters</caption>
                <thead>
                  <tr>
                    <th scope="col">Record key</th>
                    <th scope="col">Phase</th>
                    <th scope="col">Rule</th>
                    <th scope="col">Field</th>
                    <th scope="col">Severity</th>
                    <th scope="col">Resolution</th>
                    <th scope="col">State</th>
                    <th scope="col"><span className="visually-hidden">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {issues.map((issue) => (
                    <tr key={issue.id} className={issue.id === selectedId ? 'is-selected' : undefined}>
                      <th scope="row"><code>{issue.recordKey}</code></th>
                      <td><Badge tone={phaseTone[issue.phase]}>{PHASE_LABELS[issue.phase]}</Badge></td>
                      <td><code>{issue.checkId}</code></td>
                      <td><code>{issue.field}</code></td>
                      <td><Badge tone={severityTone[issue.severity]}>{SEVERITY_LABELS[issue.severity]}</Badge></td>
                      <td><Badge tone={resolutionTone[issue.resolution]}>{RESOLUTION_LABELS[issue.resolution]}</Badge></td>
                      <td>{isComparisonIssue(issue) && !issue.current ? 'Historical' : 'Current'}</td>
                      <td>
                        <button type="button" className="button button--small" onClick={() => setSelectedId(issue.id)}>
                          Open
                          <span className="visually-hidden"> {issue.recordKey}</span>
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="results-footnote">
              A historical finding is a comparison result that the latest check no longer reports. It stays out of the current missing, unexpected, and changed counts. Database verification and exported-file comparison keep separate histories.
            </p>
          </>
        )
      )}

      {selectedIssue ? (
        <Drawer
          title={selectedIssue.recordKey}
          subtitle={issueSubtitle(selectedIssue)}
          onClose={() => setSelectedId(null)}
        >
          <ExceptionDetail
            issue={selectedIssue}
            mode={mode}
            auditEvents={auditEvents.filter((event) => event.issueId === selectedIssue.id)}
            auditLoading={auditLoading}
            auditError={auditError}
            onResolutionChange={onResolutionChange}
            onNoteChange={onNoteChange}
          />
          <SourceCorrection
            runId={run.id}
            issue={selectedIssue}
            draft={corrections}
            mode={mode}
            onOpenRun={(runId) => onNavigate({ name: 'summary', runId })}
          />
        </Drawer>
      ) : null}
    </div>
  )
}

export default ExceptionExplorerView
