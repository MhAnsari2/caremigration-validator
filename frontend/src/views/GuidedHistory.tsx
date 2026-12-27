import { formatNumber } from '../display'
import {
  SAMPLE_FILES,
  countsRetained,
  excludedCount,
  guidedStory,
  historyStats,
  historyTimestamp,
  isUploadedSource,
  profileLabel,
  runCountLabel,
} from '../presentation/historyModel'
import type { Run, TargetProfile, View } from '../types'
import HistoryIllustration from './HistoryIllustration'
import { AlertIcon, ArrowIcon, CheckIcon, DatabaseIcon, StatusChip } from './historyBits'

export interface HistoryViewProps {
  runs: Run[]
  profiles: TargetProfile[]
  catalogState: 'loading' | 'ready' | 'error'
  catalogError: string | null
  onRetry: () => void
  onNavigate: (view: View) => void
}

function CardIcon({ icon }: { icon: 'check' | 'alert' | 'arrow' }) {
  if (icon === 'check') return <CheckIcon />
  if (icon === 'arrow') return <ArrowIcon />
  return <AlertIcon />
}

function proofValue(ready: boolean, value: number): string {
  return ready ? formatNumber(value) : '—'
}

function GuidedHistory({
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
      <section className="history-hero" aria-labelledby="guided-history-title">
        <div className="history-hero__copy">
          <p className="history-eyebrow"><span /> Synthetic migration workspace</p>
          <h1 id="guided-history-title">
            Move data{' '}
            <br />
            with confidence.
          </h1>
          <p className="history-hero__lead">
            Check your source data, migrate records, and verify the results.
          </p>
          <div className="history-hero__actions">
            <button
              type="button"
              className="button button--primary"
              onClick={() => onNavigate({ name: 'new-run' })}
            >
              Start a new migration
              <ArrowIcon />
            </button>
            <a className="history-secondary-action" href="#sample-files">
              <DatabaseIcon />
              Try a sample file
            </a>
          </div>
          <dl className="history-proof">
            <div>
              <dt>Total runs</dt>
              <dd>{proofValue(ready, stats.totalRuns)}</dd>
            </div>
            <div>
              <dt>Uploaded source</dt>
              <dd>{proofValue(ready, stats.uploadedRuns)}</dd>
            </div>
            <div>
              <dt>Stored tests</dt>
              <dd>{proofValue(ready, stats.storedTests)}</dd>
            </div>
          </dl>
          {catalogState === 'loading' ? (
            <p className="visually-hidden" role="status">Loading migration history.</p>
          ) : null}
        </div>
        <div
          className="history-hero__visual"
          aria-label="Source records move through checks and arrive at a verified destination"
        >
          <HistoryIllustration />
        </div>
      </section>

      <section className="history-runs" aria-labelledby="recent-migrations-title">
        <div className="history-section-head">
          <div>
            <p className="history-eyebrow"><span /> Your workspace</p>
            <h2 id="recent-migrations-title">Recent migrations</h2>
          </div>
          <p>
            {catalogState === 'loading'
              ? 'Loading history'
              : catalogState === 'error'
                ? 'History unavailable'
                : runCountLabel(runs.length)}
          </p>
        </div>
        {catalogState === 'loading' ? (
          <div className="history-state" role="status">
            <h3>Loading migrations</h3>
            <p>Fetching rehearsal history.</p>
          </div>
        ) : null}
        {catalogState === 'error' ? (
          <div className="history-state history-state--error" role="alert">
            <h3>The rehearsal API could not be reached</h3>
            <p>{catalogError ?? 'Start the API and try again.'}</p>
            <button type="button" className="button button--primary" onClick={onRetry}>
              Try again
            </button>
          </div>
        ) : null}
        {ready && runs.length === 0 ? (
          <div className="history-state">
            <h3>No migration runs yet</h3>
            <p>Start by uploading a synthetic patient-demographics extract, or download a sample file below.</p>
            <button
              type="button"
              className="button button--primary"
              onClick={() => onNavigate({ name: 'new-run' })}
            >
              Start a new migration
              <ArrowIcon />
            </button>
          </div>
        ) : null}
        {ready && runs.length > 0 ? (
          <div className="history-run-grid">
            {runs.map((run) => (
              <GuidedCard key={run.id} run={run} profiles={profiles} onOpen={openRun} />
            ))}
          </div>
        ) : null}
      </section>

      <section className="history-samples" id="sample-files" aria-labelledby="sample-files-title">
        <div>
          <p className="history-eyebrow"><span /> Explore safely</p>
          <h2 id="sample-files-title" tabIndex={-1}>Start with a known outcome.</h2>
          <p>Download a synthetic CSV, then choose it on the new migration screen.</p>
        </div>
        <div>
          <div className="samples">
            {SAMPLE_FILES.map((sample) => (
              <article className="sample" key={sample.href}>
                <a href={sample.href} download>{sample.title}</a>
                <p>{sample.detail}</p>
              </article>
            ))}
          </div>
          <p className="footnote">
            These are the three sample files already linked from the current new-run screen.
            Choosing one here does not upload it. A stored test migration is labeled separately
            and replays a saved result.
          </p>
        </div>
      </section>
    </div>
  )
}

function GuidedCard({
  run,
  profiles,
  onOpen,
}: {
  run: Run
  profiles: TargetProfile[]
  onOpen: (runId: string) => void
}) {
  const story = guidedStory(run)
  const retained = countsRetained(run)
  return (
    <article className={`history-run history-run--${story.tone}`}>
      <div className="history-run__top">
        <span className="history-run__icon"><CardIcon icon={story.icon} /></span>
        <span className="history-run__source">{isUploadedSource(run) ? 'Uploaded CSV' : 'Stored test'}</span>
        <StatusChip tone={story.tone}>{story.label}</StatusChip>
      </div>
      <div className="history-run__body">
        <p className="history-run__date">{historyTimestamp(run.createdAt)}</p>
        <h3>{run.name}</h3>
        <p>{isUploadedSource(run) ? 'Uploaded source file' : 'Stored test migration'}</p>
      </div>
      {retained ? (
        <div className="history-run__counts">
          <div><span>Imported</span><b>{formatNumber(run.metrics.loaded)}</b></div>
          <div><span>Excluded</span><b>{formatNumber(excludedCount(run))}</b></div>
        </div>
      ) : (
        <div className="history-run__counts is-empty">
          <div><span>Record totals</span><b>Not retained</b></div>
        </div>
      )}
      <div className="history-run__footer">
        <span>{profileLabel(run, profiles)}</span>
        <button
          type="button"
          className="button button--primary"
          aria-label={`Open migration: ${run.name}`}
          onClick={() => onOpen(run.id)}
        >
          Open
        </button>
      </div>
    </article>
  )
}

export default GuidedHistory
