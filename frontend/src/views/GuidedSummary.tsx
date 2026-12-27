import type { ReactNode } from 'react'
import AuditHistory from '../components/AuditHistory'
import Collapsible from '../components/Collapsible'
import { formatNumber, formatTimestamp } from '../display'
import {
  BlockedMotif,
  CheckIcon,
  FlowMotif,
  ImportRing,
  SuccessMotif,
  SummaryButtons,
  SummaryProgress,
} from '../presentation/summaryParts'
import type { SummaryModel } from '../presentation/summaryModel'
import type { AuditEvent, Run, TargetProfile } from '../types'

interface GuidedSummaryProps {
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
  onReviewPhase: (phase: SummaryModel['reviewPhase']) => void
  externalPanel: ReactNode
}

function GuidedSummary({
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
  onReviewPhase,
  externalPanel,
}: GuidedSummaryProps) {
  const full = model.kind === 'verified' || model.kind === 'differences'
  const hero = model.kind === 'failed' || model.kind === 'verify-failed'
  const maxRule = Math.max(1, ...model.rules.map((rule) => rule.count))

  return (
    <div className="results-screen results-screen--guided">
      {full ? (
        <header className="results-head">
          <span className={`results-tile results-tile--${model.kind === 'verified' ? 'green' : 'amber'}`} aria-hidden="true"><CheckIcon /></span>
          <div>
            <h1>
              {run.name}
              <span> · {profile?.name ?? 'Records'}</span>
            </h1>
            <p>
              {model.context}
              <span className="results-dot" aria-hidden="true"> · </span>
              {formatTimestamp(run.createdAt)} UTC
            </p>
          </div>
        </header>
      ) : (
        <div className="results-toolbar">
          <button type="button" className="back-link" onClick={onBack}>Back to migrations</button>
        </div>
      )}

      {!full ? <SummaryProgress steps={model.progress} /> : null}

      {hero ? (
        <section className="results-hero" role="alert">
          <BlockedMotif />
          <div>
            <h2>{model.headline}</h2>
            <p>{model.detail}</p>
          </div>
        </section>
      ) : null}

      {full ? (
        <div className="guided-summary">
          <article className="results-panel results-import">
            <FlowMotif />
            <h2>Your migration at a glance</h2>
            <p>{model.headline}</p>
            <div className="import-visual">
              <ImportRing ring={model.ring} />
              <div className="import-stats">
                <div className="import-total">
                  <strong>{model.fileCount === null ? '—' : formatNumber(model.fileCount)}</strong>
                  <span>Total source records</span>
                </div>
                <div className="import-split">
                  <div>
                    <strong className="is-green">{model.imported === null ? '—' : formatNumber(model.imported)}</strong>
                    <span>Imported</span>
                  </div>
                  <div>
                    <strong className="is-amber">{model.excluded === null ? '—' : formatNumber(model.excluded)}</strong>
                    <span>Excluded</span>
                  </div>
                </div>
              </div>
            </div>
          </article>

          <article className="results-panel results-verify">
            <SuccessMotif />
            <h2>{model.verificationTitle}</h2>
            <p>{model.verificationBody}</p>
            {model.verificationChecks.length > 0 ? (
              <ul className="verified-checks">
                {model.verificationChecks.map((check) => (
                  <li key={check.label}>
                    {check.met ? <CheckIcon /> : <span className="results-unmet" aria-hidden="true">!</span>}
                    <span>{check.met ? check.label : `${check.label} — not met`}</span>
                  </li>
                ))}
              </ul>
            ) : null}
            <p className="verification-note">{model.verificationNote}</p>
          </article>

          <article className="results-panel">
            <h2>What needs your attention?</h2>
            {issuesLoading ? <p>Loading issues.</p> : null}
            {issuesError ? <p role="alert">{issuesError}</p> : null}
            {!issuesLoading && !issuesError && model.rules.length === 0 ? (
              <p>No current issues are recorded for this migration.</p>
            ) : null}
            <ul className="attention-list" aria-label="Issue counts by reason">
              {model.rules.map((rule) => (
                <li key={`${rule.phase}-${rule.checkId}`}>
                  <div>
                    <strong>{rule.description}</strong>
                    <p>{rule.explanation}</p>
                  </div>
                  <b>{formatNumber(rule.count)}</b>
                  <div className="exception-track" aria-hidden="true">
                    <span style={{ width: `${(rule.count / maxRule) * 100}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          </article>

          <article className="results-panel results-next">
            <h2>Next step</h2>
            <h3>{model.nextTitle}</h3>
            <p>{model.nextBody}</p>
            <SummaryButtons
              model={model}
              actionPending={actionPending}
              onPrimary={onPrimary}
              onSecondary={onSecondary}
            />
          </article>

          <article className="results-panel results-process">
            <h2>Migration process</h2>
            <p>How the records moved through each stage.</p>
            <ol className="summary-process">
              {model.steps.map((step) => (
                <li key={step.label}>
                  <strong>{step.value}</strong>
                  <span>{step.label}</span>
                </li>
              ))}
            </ol>
            <p className="results-footnote">{model.footnote}</p>
          </article>
        </div>
      ) : (
        <div className="results-brief">
          {!hero ? (
            <article className="results-panel">
              {model.kind === 'ready' ? <SuccessMotif /> : model.kind === 'blocked' ? <BlockedMotif /> : <FlowMotif />}
              <h2>{model.kind === 'ready' ? 'Ready for conversion' : model.headline}</h2>
              <p>{model.detail}</p>
              <div className="results-numbers">
                <ImportRing ring={{ ...model.ring, center: model.ring.countLabel }} />
                <div>
                  <p className="results-big">{model.fileCount === null ? '—' : formatNumber(model.fileCount)}</p>
                  <p>Records in the file</p>
                  <div className="results-split">
                    {model.kind === 'ready' ? (
                      <>
                        <div>
                          <p className="results-big is-green">{model.eligible === null ? '—' : formatNumber(model.eligible)}</p>
                          <span>Ready</span>
                        </div>
                        <div>
                          <p className="results-big is-amber">{model.excluded === null ? '—' : formatNumber(model.excluded)}</p>
                          <span>Invalid</span>
                        </div>
                      </>
                    ) : (
                      <>
                        <div>
                          <p className="results-big is-green">{model.imported === null ? '0' : formatNumber(model.imported)}</p>
                          <span>Imported</span>
                        </div>
                        <div>
                          <p className="results-big is-amber">{model.excluded === null ? '—' : formatNumber(model.excluded)}</p>
                          <span>Excluded</span>
                        </div>
                      </>
                    )}
                  </div>
                </div>
              </div>
              <p className="results-footnote">{model.footnote}</p>
            </article>
          ) : (
            <article className="results-panel">
              <h2>{model.kind === 'verify-failed' ? 'Import finished. Comparison did not.' : 'No results to review'}</h2>
              <p>{model.verificationBody || model.detail}</p>
              {model.lastCompleted ? <p>{model.lastCompleted}</p> : null}
              <p className="results-footnote">{model.footnote}</p>
            </article>
          )}
          <article className="results-panel results-next">
            <h2>Next step</h2>
            <h3>{model.nextTitle}</h3>
            <p>{model.nextBody}</p>
            {model.blockedAnomaly ? (
              <p className="results-anomaly" role="status">
                A record failed to import after it had already passed conversion. That is an anomaly, not a routine rejection.
              </p>
            ) : null}
            <SummaryButtons
              model={model}
              actionPending={actionPending}
              onPrimary={onPrimary}
              onSecondary={onSecondary}
            />
          </article>
        </div>
      )}

      {actionError ? (
        <div className="alert" role="alert">
          <p className="alert__title">That action could not be completed</p>
          <p>{actionError}</p>
        </div>
      ) : null}

      {model.blockedAnomaly && full ? (
        <p className="results-anomaly" role="status">
          <button type="button" className="button" onClick={() => onReviewPhase('loading')}>
            Review records that failed to import
          </button>
          {' '}A blocked-at-load record had already passed conversion. The destination and the format disagree.
        </p>
      ) : null}

      {externalPanel}

      <Collapsible title="Run details" summary="Reference information">
        <dl className="definition-grid">
          <div className="definition-grid__row"><dt>Run</dt><dd><code>{run.id}</code></dd></div>
          <div className="definition-grid__row"><dt>Source</dt><dd>{model.context}</dd></div>
          <div className="definition-grid__row"><dt>Profile</dt><dd><code>{run.profileId}</code> {run.profileVersion}</dd></div>
          {model.revisedFromRunId ? (
            <div className="definition-grid__row">
              <dt>Revised from</dt>
              <dd><code>{model.revisedFromRunId}</code> version {model.correctionGeneration}</dd>
            </div>
          ) : null}
        </dl>
      </Collapsible>

      <Collapsible title="Audit history" summary="What was recorded for this run">
        <AuditHistory
          events={auditEvents}
          loading={auditLoading}
          error={auditError}
          emptyText="No events are recorded for this run yet."
        />
      </Collapsible>
    </div>
  )
}

export default GuidedSummary
