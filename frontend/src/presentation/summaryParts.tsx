import type { CSSProperties } from 'react'
import type { SummaryAction, SummaryModel, SummaryRing } from './summaryModel.ts'

export function FlowMotif() {
  return (
    <svg className="results-motif" viewBox="0 0 330 130" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M18 76C72 18 132 22 174 62s97 45 142-2" />
      <path d="M34 94c47-34 86-32 125 0s88 31 137-6" />
      <circle cx="38" cy="55" r="9" />
      <circle cx="173" cy="62" r="11" />
      <circle cx="304" cy="50" r="8" />
      <path d="M64 45h48m-12-10 12 10-12 10M207 72h54m-12-10 12 10-12 10" />
    </svg>
  )
}

export function SuccessMotif() {
  return (
    <svg className="results-motif" viewBox="0 0 330 130" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M22 102c44-46 88-55 132-22s97 27 155-24" />
      <path d="M182 23c25 8 42 8 64 0v36c0 31-19 48-32 55-13-7-32-24-32-55V23Z" />
      <path d="m195 62 13 13 27-31" />
      <circle cx="47" cy="78" r="8" />
      <circle cx="119" cy="65" r="6" />
    </svg>
  )
}

export function BlockedMotif() {
  return (
    <svg className="results-motif" viewBox="0 0 330 130" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 102c49-48 100-53 146-17s91 26 145-23" />
      <circle cx="79" cy="69" r="9" />
      <circle cx="277" cy="55" r="7" />
      <path d="m174 28 38 68h-76l38-68Zm0 21v21m0 12v1" />
    </svg>
  )
}

export function CheckIcon() {
  return (
    <svg className="results-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m5 12 4 4L19 6" />
    </svg>
  )
}

export function SummaryProgress({ steps }: { steps: SummaryModel['progress'] }) {
  return (
    <ol className="results-progress" aria-label="Progress">
      {steps.map((step, index) => (
        <li key={step.label} className={`is-${step.tone}`}>
          <span className="results-progress__index">{step.tone === 'done' ? '✓' : index + 1}</span>
          <span>
            <span className="results-progress__label">{step.label}</span>
            <span className="results-progress__state">{step.state}</span>
          </span>
        </li>
      ))}
    </ol>
  )
}

export function ImportRing({ ring, match = false }: { ring: SummaryRing; match?: boolean }) {
  const style = {
    '--share': ring.share === null ? '0%' : `${ring.share}%`,
  } as CSSProperties
  const tone = ring.share === null ? ' results-ring--na' : match ? ' results-ring--match' : ''
  return (
    <div className={`results-ring${tone}`} style={style} role="img" aria-label={ring.aria}>
      <div className="results-ring__label">
        <b>{ring.center}</b>
        <small>{ring.caption}</small>
      </div>
    </div>
  )
}

export function SummaryButtons({
  model,
  actionPending,
  onPrimary,
  onSecondary,
}: {
  model: SummaryModel
  actionPending: boolean
  onPrimary: () => void
  onSecondary: () => void
}) {
  const busy = actionPending && isPendingAction(model.primary)
  return (
    <div className="results-actions">
      <button
        type="button"
        className="button button--primary button--large"
        disabled={busy}
        onClick={onPrimary}
      >
        {busy ? pendingText(model.primary) : model.primaryLabel}
      </button>
      {model.secondary && model.secondaryLabel ? (
        <button type="button" className="button button--large" onClick={onSecondary}>
          {model.secondaryLabel}
        </button>
      ) : null}
    </div>
  )
}

function isPendingAction(action: SummaryAction): boolean {
  return action === 'migrate' || action === 'load' || action === 'verify'
}

function pendingText(action: SummaryAction): string {
  if (action === 'load') return 'Loading…'
  if (action === 'verify') return 'Verifying…'
  return 'Starting migration…'
}
