import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { RUN_STATUS_LABELS, VERIFICATION_STATUS_LABELS } from '../types'
import type { Run, View } from '../types'
import { WORKSPACE_DESTINATIONS, type DestinationId } from '../presentation/destinations'
import { DestinationIcon, MenuIcon } from '../presentation/icons'
import { escapeDismissesMobileMenu, hasActiveDialog } from '../presentation/menuDismiss'
import type { PresentationMode } from '../presentation/mode'
import CareLogo from './CareLogo'
import ModeSwitch from './ModeSwitch'

interface AppShellProps {
  mode: PresentationMode
  onModeChange: (mode: PresentationMode) => void
  storageNote: string | null
  currentView: View
  currentRun: Run | null
  onNavigate: (view: View) => void
  children: ReactNode
}

function currentDestination(view: View): DestinationId {
  if (view.name === 'new-run') return 'new-run'
  if (view.name === 'summary') return 'summary'
  if (view.name === 'issues') return 'issues'
  return 'runs'
}

function runContext(run: Run): string {
  const status = RUN_STATUS_LABELS[run.status]
  if (run.verificationStatus === 'not-run') {
    return status
  }
  return `${status} · ${VERIFICATION_STATUS_LABELS[run.verificationStatus]}`
}

function AppShell({
  mode,
  onModeChange,
  storageNote,
  currentView,
  currentRun,
  onNavigate,
  children,
}: AppShellProps) {
  const hintId = useId()
  const menuButtonRef = useRef<HTMLButtonElement>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const active = currentDestination(currentView)

  useEffect(() => {
    if (!menuOpen) {
      return
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      // The issue drawer, or any other modal, owns Escape and restores its own focus.
      if (!escapeDismissesMobileMenu(true, hasActiveDialog(document))) return
      event.stopPropagation()
      setMenuOpen(false)
      menuButtonRef.current?.focus()
    }
    document.addEventListener('keydown', onKeyDown, true)
    return () => document.removeEventListener('keydown', onKeyDown, true)
  }, [menuOpen])

  function openDestination(id: DestinationId) {
    setMenuOpen(false)
    if (id === 'runs') {
      onNavigate({ name: 'runs' })
      return
    }
    if (id === 'new-run') {
      onNavigate({ name: 'new-run' })
      return
    }
    if (!currentRun) {
      return
    }
    if (id === 'summary') {
      onNavigate({ name: 'summary', runId: currentRun.id })
      return
    }
    if (currentView.name === 'issues' && currentView.runId === currentRun.id) {
      return
    }
    onNavigate({ name: 'issues', runId: currentRun.id })
  }

  return (
    <div
      className="app"
      data-mode={mode}
      data-screen={currentView.name}
    >
      <a className="skip-link" href="#main-content">Skip to content</a>
      <div className={`workspace${menuOpen ? ' is-menu-open' : ''}`}>
        <aside className={`rail${menuOpen ? ' is-open' : ''}`} aria-label="Workspace">
          <div className="rail-heading">
            <CareLogo />
            <button
              ref={menuButtonRef}
              type="button"
              className="rail-toggle"
              aria-expanded={menuOpen}
              aria-controls="workspace-nav"
              onClick={() => setMenuOpen((open) => !open)}
            >
              <MenuIcon />
              <span className="rail-toggle__label">Menu</span>
            </button>
          </div>
          <div className="rail-panel" id="workspace-nav">
            <p className="rail-subtitle">Healthcare data migration</p>
            <nav aria-label="Migration workspace">
              {WORKSPACE_DESTINATIONS.map((item) => {
                const available = !item.requiresRun || currentRun !== null
                const label = mode === 'guided' ? item.guided : item.professional
                return (
                  <button
                    key={item.id}
                    type="button"
                    className="rail-link"
                    aria-current={active === item.id ? 'page' : undefined}
                    aria-disabled={available ? undefined : true}
                    aria-describedby={available ? undefined : hintId}
                    onClick={() => {
                      if (available) openDestination(item.id)
                    }}
                  >
                    <DestinationIcon id={item.id} />
                    {label}
                  </button>
                )
              })}
            </nav>
            <div className="summary-current">
              <span>Current run</span>
              <strong>{currentRun ? currentRun.name : 'No migration is open'}</strong>
              <span id={hintId}>
                {currentRun
                  ? runContext(currentRun)
                  : 'Open a migration to review its summary and issues.'}
              </span>
            </div>
          </div>
        </aside>
        <div className="main-column">
          <header className="topbar">
            <p className="topbar-label">Migration & validation</p>
            <ModeSwitch mode={mode} onChange={onModeChange} />
            <p className="context-pill">Synthetic demo</p>
          </header>
          {storageNote ? (
            <p className="storage-note" role="status">{storageNote}</p>
          ) : null}
          <main id="main-content" className="app__main">
            {children}
          </main>
        </div>
      </div>
    </div>
  )
}

export default AppShell
