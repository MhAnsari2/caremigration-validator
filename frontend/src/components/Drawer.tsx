import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'

interface DrawerProps {
  title: string
  subtitle?: string
  onClose: () => void
  children: ReactNode
}

/**
 * Right-side overlay panel. Only rendered while something is selected, so the
 * main content can use the full width the rest of the time.
 */
function Drawer({ title, subtitle, onClose, children }: DrawerProps) {
  const headingId = useId()
  const dialogRef = useRef<HTMLDivElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const previouslyFocused = useRef<HTMLElement | null>(null)
  const onCloseRef = useRef(onClose)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    previouslyFocused.current = document.activeElement as HTMLElement | null
    closeButtonRef.current?.focus()

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onCloseRef.current()
        return
      }
      if (event.key !== 'Tab') return
      const dialog = dialogRef.current
      if (!dialog) return
      const focusable = [...dialog.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')]
        .filter((element) => !element.hasAttribute('disabled') && element.tabIndex !== -1)
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (!first || !last) return
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      const previous = previouslyFocused.current
      if (previous && document.contains(previous)) {
        previous.focus()
      }
    }
  }, [])

  return (
    <div className="drawer-layer">
      <div className="drawer-backdrop" onClick={onClose} />
      <div
        ref={dialogRef}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={headingId}
      >
        <div className="drawer__header">
          <div>
            <h2 id={headingId} className="drawer__title">
              {title}
            </h2>
            {subtitle ? <p className="drawer__subtitle">{subtitle}</p> : null}
          </div>
          <button
            type="button"
            ref={closeButtonRef}
            className="drawer__close"
            onClick={onClose}
          >
            <span aria-hidden="true">×</span>
            <span className="visually-hidden">Close details</span>
          </button>
        </div>
        <div className="drawer__body">{children}</div>
      </div>
    </div>
  )
}

export default Drawer
