import type { ReactNode } from 'react'

interface CollapsibleProps {
  title: string
  summary?: string
  children: ReactNode
}

/**
 * Native disclosure element, so keyboard support and semantics come for free.
 * Used to keep technical detail available without giving it visual prominence.
 */
function Collapsible({ title, summary, children }: CollapsibleProps) {
  return (
    <details className="collapsible">
      <summary className="collapsible__summary">
        <span className="collapsible__title">{title}</span>
        {summary ? <span className="collapsible__hint">{summary}</span> : null}
      </summary>
      <div className="collapsible__body">{children}</div>
    </details>
  )
}

export default Collapsible
