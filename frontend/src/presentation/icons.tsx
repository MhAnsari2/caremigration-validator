import type { ReactNode } from 'react'
import type { DestinationId } from './destinations'

interface IconProps {
  children: ReactNode
}

/** 24px stroke icon from the accepted prototype. Decorative; the control has a text label. */
export function Icon({ children }: IconProps) {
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

export function DestinationIcon({ id }: { id: DestinationId }) {
  if (id === 'runs') {
    return <Icon><path d="m12 2 10 5-10 5L2 7l10-5ZM2 12l10 5 10-5M2 17l10 5 10-5" /></Icon>
  }
  if (id === 'new-run') {
    return <Icon><path d="M12 5v14M5 12h14" /></Icon>
  }
  if (id === 'summary') {
    return <Icon><path d="M3 3v18h18M7 17v-5m5 5V8m5 9V4" /></Icon>
  }
  return (
    <Icon>
      <rect x="5" y="3" width="14" height="18" rx="2" />
      <path d="M9 8h6m-6 4h6m-6 4h4" />
    </Icon>
  )
}

export function GuidedModeIcon() {
  return (
    <Icon>
      <path d="M12 6C8 3 5 3 2 4v15c3-1 6-1 10 2 4-3 7-3 10-2V4c-3-1-6-1-10 2Zm0 0v15M5 8l4 1m6 0 4-1" />
    </Icon>
  )
}

export function ProfessionalModeIcon() {
  return <Icon><path d="M3 3v18h18M7 17v-5m5 5V8m5 9V4" /></Icon>
}

export function MenuIcon() {
  return <Icon><path d="M4 7h16M4 12h16M4 17h16" /></Icon>
}
