import type { KeyboardEvent } from 'react'
import { formatNumber, runStatusTone, verificationStatusTone } from '../display'
import {
  SAMPLE_FILES,
  dashboardKicker,
  historyStats,
  historyTimestamp,
  metricText,
  professionalHint,
  runCountLabel,
} from '../presentation/historyModel'
import { RUN_STATUS_LABELS, VERIFICATION_STATUS_LABELS } from '../types'
import { AlertIcon, ArrowIcon, CheckIcon, DatabaseIcon, LayersIcon, StatusChip } from './historyBits'
import type { HistoryViewProps } from './GuidedHistory'

function scrollHistoryTable(event: KeyboardEvent<HTMLDivElement>) {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  const region = event.currentTarget
  const max = region.scrollWidth - region.clientWidth
  if (max <= 0) return
  const next = event.key === 'ArrowRight'
    ? Math.min(max, region.scrollLeft + 120)
    : Math.max(0, region.scrollLeft - 120)
  if (next === region.scrollLeft) return
  event.preventDefault()
  region.scrollLeft = next
}

function proofValue(ready: boolean, value: number): string {
  return ready ? formatNumber(value) : '—'
}

function ProfessionalHistory({
  runs,
  profiles,
  catalogState,
  catalogError,
  onRetry,
  onNavigate,
}: HistoryViewProps) {
  const ready = catalogState === 'ready'
  const visible = ready ? runs : []
  const stats = historyStats(visible)
  const openRun = (runId: string) => onNavigate({ name: 'summary', runId })

  return (
    <div className="history-dashboard">
      <div className="page-head history-head">
        <div>
          <p className="page-kicker">{dashboardKicker(profiles, visible)}</p>
          <h1 className="page-title">Migration runs</h1>
          <p className="page-purpose">
            Technical run history with stage counts and verification outcomes kept distinct.
          </p>
        </div>
        <button
          type="button"
          className="button button--primary"
          onClick={() => onNavigate({ name: 'new-run' })}
        >
          New migration run
          <ArrowIcon />
        </button>
      </div>

      <div className="history-metrics" aria-label="Migration history summary">
        <div className="panel">
          <span className="icon-tile tone-blue"><LayersIcon /></span>
          <span>Total runs</span>
          <strong>{proofValue(ready, stats.totalRuns)}</strong>
        </div>
        <div className="panel">
          <span className="icon-tile tone-green"><CheckIcon /></span>
          <span>Migrated</span>
          <strong>{proofValue(ready, stats.migrated)}</strong>
        </div>
        <div className="panel">
          <span className="icon-tile tone-amber"><AlertIcon /></span>
          <span>Needs attention</span>
          <strong>{proofValue(ready, stats.needsAttention)}</strong>
          <small>Issues, blocked or failed</small>
        </div>
        <div className="panel">
          <span className="icon-tile tone-teal"><DatabaseIcon /></span>
          <span>Uploaded runs</span>
          <strong>{proofValue(ready, stats.uploadedRuns)}</strong>
        </div>
      </div>
      {catalogState === 'loading' ? (
        <p className="visually-hidden" role="status">Loading migration history.</p>
      ) : null}

      <section className="panel history-table-panel" aria-labelledby="all-runs-title">
        <div className="table-toolbar">
          <div>
            <h2 id="all-runs-title">All migration runs</h2>
            <p>
              {catalogState === 'loading'
                ? 'Loading history'
                : catalogState === 'error'
                  ? 'History unavailable'
                  : runCountLabel(runs.length)}
            </p>
          </div>
          <p className="sample-inline">
            Samples:{' '}
            {SAMPLE_FILES.map((sample, index) => (
              <span key={sample.href}>
                {index > 0 ? ' · ' : null}
                <a href={sample.href} download>{sample.shortLabel}</a>
              </span>
            ))}
          </p>
        </div>
        {catalogState === 'error' ? (
          <div className="history-state history-state--error" role="alert">
            <h3>The rehearsal API could not be reached</h3>
            <p>{catalogError ?? 'Start the API and try again.'}</p>
            <button type="button" className="button button--primary" onClick={onRetry}>
              Try again
            </button>
          </div>
        ) : (
          <>
            <p className="scroll-note">Scroll horizontally to see every column.</p>
            <div
              className="table-scroll"
              tabIndex={0}
              aria-label="All migration runs. This region scrolls horizontally. Arrow keys move it."
              onKeyDown={scrollHistoryTable}
            >
              <table className="data-table history-table">
                <caption className="visually-hidden">All migration runs</caption>
                <colgroup>
                  <col style={{ width: '16%' }} />
                  <col style={{ width: '14%' }} />
                  <col style={{ width: '12%' }} />
                  <col style={{ width: '6%' }} />
                  <col style={{ width: '9%' }} />
                  <col style={{ width: '10%' }} />
                  <col style={{ width: '8%' }} />
                  <col style={{ width: '7%' }} />
                  <col style={{ width: '9%' }} />
                  <col style={{ width: '9%' }} />
                </colgroup>
                <thead>
                  <tr>
                    <th scope="col">Run</th>
                    <th scope="col">Status</th>
                    <th scope="col">Created</th>
                    <th scope="col" className="num">Read</th>
                    <th scope="col" className="num">Readiness<br />rejected</th>
                    <th scope="col" className="num">Transformation<br />rejected</th>
                    <th scope="col" className="num">Blocked<br />at load</th>
                    <th scope="col" className="num">Loaded</th>
                    <th scope="col">Verification</th>
                    <th scope="col" className="open-cell">Open</th>
                  </tr>
                </thead>
                <tbody>
                  {catalogState === 'loading' ? (
                    <tr>
                      <td colSpan={10}>
                        <p role="status">Loading migrations. Fetching rehearsal history.</p>
                      </td>
                    </tr>
                  ) : null}
                  {ready && runs.length === 0 ? (
                    <tr>
                      <td colSpan={10}>
                        <p>No migration runs yet. Start by uploading a synthetic patient-demographics extract.</p>
                        <button
                          type="button"
                          className="button button--primary"
                          onClick={() => onNavigate({ name: 'new-run' })}
                        >
                          New migration run
                          <ArrowIcon />
                        </button>
                      </td>
                    </tr>
                  ) : null}
                  {ready
                    ? runs.map((run) => (
                      <tr key={run.id} className="row-clickable" onClick={() => openRun(run.id)}>
                        <th scope="row">
                          <strong>{run.name}</strong>
                          <div className="hint">{professionalHint(run)}</div>
                        </th>
                        <td>
                          <StatusChip tone={runStatusTone[run.status]}>
                            {RUN_STATUS_LABELS[run.status]}
                          </StatusChip>
                        </td>
                        <td className="mono">{historyTimestamp(run.createdAt)}</td>
                        <td className="num">{metricText(run, run.metrics.recordsRead)}</td>
                        <td className="num">{metricText(run, run.metrics.readinessRejected)}</td>
                        <td className="num">{metricText(run, run.metrics.transformationRejected)}</td>
                        <td className="num">{metricText(run, run.metrics.blockedAtLoad)}</td>
                        <td className="num">{metricText(run, run.metrics.loaded)}</td>
                        <td>
                          <StatusChip tone={verificationStatusTone[run.verificationStatus]}>
                            {VERIFICATION_STATUS_LABELS[run.verificationStatus]}
                          </StatusChip>
                        </td>
                        <td className="open-cell">
                          <button
                            type="button"
                            className="button button--primary"
                            aria-label={`Open migration: ${run.name}`}
                            onClick={(event) => {
                              event.stopPropagation()
                              openRun(run.id)
                            }}
                          >
                            Open
                          </button>
                        </td>
                      </tr>
                    ))
                    : null}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  )
}

export default ProfessionalHistory
