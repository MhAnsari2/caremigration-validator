import type { CSSProperties, ReactNode } from 'react'
import AuditHistory from '../components/AuditHistory'
import Collapsible from '../components/Collapsible'
import ProfileDetails from '../components/ProfileDetails'
import { formatNumber, formatTimestamp } from '../display'
import { SummaryButtons, SummaryProgress } from '../presentation/summaryParts'
import { phaseLabel } from '../presentation/summaryModel'
import type { SummaryModel } from '../presentation/summaryModel'
import { VERIFICATION_STATUS_LABELS } from '../types'
import type { AuditEvent, Run, TargetProfile } from '../types'

interface ProfessionalSummaryProps {
  run: Run
  profile: TargetProfile | null
  model: SummaryModel
  issuesLoading: boolean
  issuesError: string | null
  actionPending: boolean
  actionError: string | null
  auditEvents: AuditEvent[]
  auditLoading: boolean
  auditError: string | null
  onBack: () => void
  onPrimary: () => void
  onSecondary: () => void
  onReview: () => void
  externalPanel: ReactNode
}

function ProfessionalSummary({
  run,
  profile,
  model,
  issuesLoading,
  issuesError,
  actionPending,
  actionError,
  auditEvents,
  auditLoading,
  auditError,
  onBack,
  onPrimary,
  onSecondary,
  onReview,
  externalPanel,
}: ProfessionalSummaryProps) {
  const progress = model.progress.map((step, index) => ({
    ...step,
    label: ['Source-readiness checks', 'Transformation and load', 'Post-load verification'][index] ?? step.label,
  }))
  const issueTotal = model.rules.reduce((sum, rule) => sum + rule.count, 0)
  const reconciliation = model.reconciliation
  const hero = model.kind === 'failed' || model.kind === 'verify-failed'
  const lastAttempt = run.verificationAttempts.at(-1)

  return (
    <div className="results-screen results-screen--professional">
      <header className="results-head results-head--pro">
        <div>
          <p className="results-crumb">
            <button type="button" className="back-link" onClick={onBack}>Migration runs</button>
            <span aria-hidden="true"> › </span>
            Run summary
          </p>
          <div className="results-title-line">
            <h1>{run.name}</h1>
            <span className={`results-status results-status--${statusTone(model.kind)}`}>
              {statusText(run, model)}
            </span>
          </div>
          <p>
            {profile?.name ?? run.profileId}
            <span className="results-dot" aria-hidden="true"> · </span>
            {model.context}
            <span className="results-dot" aria-hidden="true"> · </span>
            {formatTimestamp(run.createdAt)} UTC
          </p>
        </div>
        <button type="button" className="button" onClick={onReview}>Exception explorer</button>
      </header>

      <SummaryProgress steps={progress} />

      {hero ? (
        <section className="results-hero" role="alert">
          <h2>{model.kind === 'failed' ? 'Run failed' : 'Verification could not be completed'}</h2>
          <p>{model.detail}</p>
        </section>
      ) : null}

      <div className="summary-kpis">
        {model.kpis.map((kpi) => (
          <article key={kpi.label} className={`results-panel summary-kpi is-${kpi.tone}`}>
            <span>{kpi.label}</span>
            <strong>{kpi.value}</strong>
            <p>{kpi.detail}</p>
          </article>
        ))}
      </div>

      {model.kind !== 'failed' ? (
        <div className="professional-summary">
          <article className="results-panel">
            <h2>Migration pipeline throughput</h2>
            <p>
              Record counts and share of the {model.fileCount === null ? 'unread' : formatNumber(model.fileCount)} source records.
              A blank bar has not run. It is not a zero result.
            </p>
            <ul className="throughput-chart">
              {model.throughput.map((row) => (
                <li key={row.label}>
                  <span>{row.label}</span>
                  <div className="throughput-track" aria-hidden="true">
                    <span style={percentWidth(row.share)} />
                  </div>
                  <b>
                    {row.count === null ? '—' : formatNumber(row.count)}
                    {' '}
                    <span>({formatBar(row.share)})</span>
                  </b>
                </li>
              ))}
            </ul>
            <p className="results-footnote">{model.footnote}</p>
          </article>

          <article className="results-panel">
            <h2 id="summary-rules">Exception distribution by rule</h2>
            <p>Issue counts, not unique record counts.</p>
            {issuesLoading ? <p>Loading issues.</p> : null}
            {issuesError ? <p role="alert">{issuesError}</p> : null}
            <div className="table-scroll" role="region" aria-labelledby="summary-rules" tabIndex={0}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">Phase</th>
                    <th scope="col">Rule ID</th>
                    <th scope="col">Description</th>
                    <th scope="col" className="num">Issues</th>
                  </tr>
                </thead>
                <tbody>
                  {model.rules.length === 0 ? (
                    <tr><td colSpan={4}>No current issues are recorded.</td></tr>
                  ) : model.rules.map((rule) => (
                    <tr key={`${rule.phase}-${rule.checkId}`}>
                      <td>{phaseLabel(rule.phase)}</td>
                      <td><code>{rule.checkId}</code></td>
                      <td>{rule.description}</td>
                      <td className="num">{formatNumber(rule.count)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <th colSpan={3} scope="row">Total issues</th>
                    <td className="num">{issuesLoading ? '—' : formatNumber(issueTotal)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </article>

          <article className="results-panel">
            <h2>Independent reconciliation</h2>
            {reconciliation ? (
              <>
                <p>
                  Expected and found: {formatNumber(reconciliation.found)} / {formatNumber(reconciliation.expected)} records.
                  {' '}
                  {model.verificationNote}
                </p>
                <div className="reconciliation-body">
                  <div
                    className={`results-ring${reconciliation.applicable ? ' results-ring--match' : ' results-ring--na'}`}
                    style={percentWidth(reconciliation.share)}
                    role="img"
                    aria-label={reconciliation.aria}
                  >
                    <div className="results-ring__label">
                      <b>{reconciliation.center}</b>
                      <small>{reconciliation.caption}</small>
                    </div>
                  </div>
                  <dl className="reconciliation-legend">
                    <div><dt>Matching</dt><dd>{formatNumber(reconciliation.matching)}</dd></div>
                    <div><dt>Missing</dt><dd>{formatNumber(reconciliation.missing)}</dd></div>
                    <div><dt>Changed</dt><dd>{formatNumber(reconciliation.changed)}</dd></div>
                    <div><dt>Unexpected</dt><dd>{formatNumber(reconciliation.unexpected)}</dd></div>
                  </dl>
                </div>
                {model.lastCompleted ? <p>{model.lastCompleted}</p> : null}
              </>
            ) : (
              <p>{model.verificationBody}</p>
            )}
            {model.blockedAnomaly ? (
              <p role="status">
                Blocked at load is {formatNumber(run.metrics.blockedAtLoad)}. A non-zero blocked count is an anomaly.
                {model.demonstration ? ' This stored result did not write the destination.' : ''}
              </p>
            ) : null}
          </article>

          <article className="results-panel">
            <h2>Run details</h2>
            <dl className="results-definition">
              <div><dt>Source file</dt><dd><code>{run.sourceFileName ?? '—'}</code></dd></div>
              <div><dt>Verification</dt><dd>{run.verificationMode === 'independent' ? 'Independent comparison' : 'Stored demonstration'}</dd></div>
              <div><dt>Status</dt><dd><code>{run.status}</code> · <code>{run.verificationStatus}</code></dd></div>
              <div>
                <dt>Last attempt</dt>
                <dd>
                  {lastAttempt
                    ? `${formatTimestamp(lastAttempt.attemptedAt)} UTC — ${VERIFICATION_STATUS_LABELS[lastAttempt.outcome]}. ${lastAttempt.summary}`
                    : 'Not run'}
                </dd>
              </div>
              <div><dt>Target profile</dt><dd><code>{run.profileId}</code> {run.profileVersion}</dd></div>
              <div><dt>Engine</dt><dd><code>{run.engineVersion}</code></dd></div>
              {model.revisedFromRunId ? (
                <div>
                  <dt>Revised from</dt>
                  <dd><code>{model.revisedFromRunId}</code> generation {model.correctionGeneration}</dd>
                </div>
              ) : null}
              {run.configurationRevisionId ? (
                <div>
                  <dt>Configuration</dt>
                  <dd><code>{run.configurationId}</code> revision <code>{run.configurationRevisionId}</code></dd>
                </div>
              ) : null}
            </dl>
            {profile ? (
              <Collapsible title="Destination contract" summary={`${profile.name}, ${profile.fieldCount} fields`}>
                <ProfileDetails profile={profile} />
              </Collapsible>
            ) : null}
            <CollapsibleAudit events={auditEvents} loading={auditLoading} error={auditError} />
          </article>

          <article className="results-panel results-rejected">
            <div className="rejected-head">
              <h2 id="summary-rejected">Rejected records <span>{formatNumber(model.rejected.length)}</span></h2>
              <button type="button" className="button" onClick={onReview}>Open exception explorer</button>
            </div>
            <div className="table-scroll" role="region" aria-labelledby="summary-rejected" tabIndex={0}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">Record key</th>
                    <th scope="col">Phase</th>
                    <th scope="col">Rule ID</th>
                    <th scope="col">Issue</th>
                    <th scope="col">Source detail</th>
                  </tr>
                </thead>
                <tbody>
                  {model.rejected.length === 0 ? (
                    <tr><td colSpan={5}>No rejected records are recorded.</td></tr>
                  ) : model.rejected.map((row, index) => (
                    <tr key={`${row.recordKey}-${row.checkId}-${index}`}>
                      <td><code>{row.recordKey}</code></td>
                      <td>{phaseLabel(row.phase)}</td>
                      <td><code>{row.checkId}</code></td>
                      <td>{row.issue}</td>
                      <td>{row.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>
        </div>
      ) : (
        <article className="results-panel">
          <dl className="results-definition">
            <div><dt>Status</dt><dd><code>{run.status}</code></dd></div>
            <div><dt>Records read</dt><dd>{model.kind === 'failed' ? 'Not applicable.' : model.verificationBody}</dd></div>
            <div><dt>Verify again</dt><dd>{model.secondary === 'verify-again' ? 'Available. It reads the destination again.' : 'Not offered for this run.'}</dd></div>
          </dl>
          {model.lastCompleted ? <p>{model.lastCompleted}</p> : null}
          <CollapsibleAudit events={auditEvents} loading={auditLoading} error={auditError} />
        </article>
      )}

      {externalPanel}

      <article className="results-panel results-next">
        <h2>Next</h2>
        <h3>{model.nextTitle}</h3>
        <p>{model.nextBody}</p>
        <SummaryButtons
          model={model}
          actionPending={actionPending}
          onPrimary={onPrimary}
          onSecondary={onSecondary}
        />
      </article>

      {actionError ? (
        <div className="alert" role="alert">
          <p className="alert__title">That action could not be completed</p>
          <p>{actionError}</p>
        </div>
      ) : null}
    </div>
  )
}

function CollapsibleAudit({
  events,
  loading,
  error,
}: {
  events: AuditEvent[]
  loading: boolean
  error: string | null
}) {
  return (
    <details className="results-audit">
      <summary>Audit</summary>
      <AuditHistory
        events={events}
        loading={loading}
        error={error}
        emptyText="No events are recorded for this run yet."
      />
    </details>
  )
}

function percentWidth(share: number | null): CSSProperties {
  return { '--share': share === null ? '0%' : `${share}%` } as CSSProperties
}

function formatBar(share: number | null): string {
  if (share === null) return 'Not run'
  return `${share.toFixed(1)}%`
}

function statusText(run: Run, model: SummaryModel): string {
  if (model.kind === 'failed') return 'Failed'
  if (model.kind === 'verify-failed') return 'Verification failed'
  if (model.kind === 'verified') return 'Verification passed'
  if (model.kind === 'differences') return 'Issues found'
  if (model.kind === 'partial') return 'Verification not run'
  if (model.kind === 'ready') return 'Ready to migrate'
  if (model.kind === 'blocked') return 'Readiness blocked'
  if (model.kind === 'waiting') return 'Waiting to load'
  if (model.kind === 'created') return 'Created'
  return VERIFICATION_STATUS_LABELS[run.verificationStatus]
}

function statusTone(kind: SummaryModel['kind']): string {
  if (kind === 'verified') return 'success'
  if (kind === 'failed' || kind === 'verify-failed') return 'danger'
  if (kind === 'differences' || kind === 'blocked') return 'warning'
  return 'neutral'
}

export default ProfessionalSummary
