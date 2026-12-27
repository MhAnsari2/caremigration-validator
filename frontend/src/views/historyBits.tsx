import type { ReactNode } from 'react'
import type { HistoryTone } from '../presentation/historyModel'

export function StrokeIcon({ children }: { children: ReactNode }) {
  return (
    <svg
      className="summary-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  )
}

export function ArrowIcon() {
  return (
    <StrokeIcon>
      <path d="M3 12h17m-6-6 6 6-6 6" />
    </StrokeIcon>
  )
}

export function StatusChip({ tone, children }: { tone: HistoryTone; children: string }) {
  return <span className={`status status-${tone}`}>{children}</span>
}

export function LayersIcon() {
  return <StrokeIcon><path d="m12 2 10 5-10 5L2 7l10-5ZM2 12l10 5 10-5M2 17l10 5 10-5" /></StrokeIcon>
}

export function CheckIcon() {
  return <StrokeIcon><path d="m5 12 4 4L19 6" /></StrokeIcon>
}

export function AlertIcon() {
  return (
    <StrokeIcon>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v6m0 4h.01" />
    </StrokeIcon>
  )
}

export function DatabaseIcon() {
  return (
    <StrokeIcon>
      <ellipse cx="12" cy="5" rx="8" ry="3" />
      <path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0" />
    </StrokeIcon>
  )
}
