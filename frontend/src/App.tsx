import { useEffect, useState } from 'react'
import { useCorrectionDraft } from './hooks/useCorrectionDraft'
import { useIssueEditing } from './hooks/useIssueEditing'
import {
  ApiError,
  createRun,
  downloadIssues,
  getMeta,
  listAudit,
  listProfiles,
  listRuns,
  migrateRun,
  verifyRun,
} from './api/client'
import AppShell from './components/AppShell'
import { usePresentationMode } from './presentation/usePresentationMode'
import EmptyState from './components/EmptyState'
import ExceptionExplorerView from './views/ExceptionExplorerView'
import NewRunView from './views/NewRunView'
import RunSummaryView from './views/RunSummaryView'
import RunsListView from './views/RunsListView'
import type {
  AuditEvent,
  IssueFilters,
  Run,
  ServiceMeta,
  TargetProfile,
  View,
} from './types'

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message
  }
  if (error instanceof Error && error.message) {
    return error.message
  }
  return 'The request failed.'
}

/**
 * Four views. The API is the source of runs, issues, profiles, limits, and audit history.
 * Navigation stays in React state. The views do not import fixture data.
 * Presentation mode changes the shell and the history dashboard. Views are not keyed
 * by mode, so a switch keeps the open form, file, filters, selected issue, and in-flight edits.
 */
function App() {
  const { mode, setMode, storageNote } = usePresentationMode()
  const [view, setView] = useState<View>({ name: 'runs' })
  const [runs, setRuns] = useState<Run[]>([])
  const [profiles, setProfiles] = useState<TargetProfile[]>([])
  const [limits, setLimits] = useState<ServiceMeta | null>(null)
  const [catalogState, setCatalogState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)

  const [actionPending, setActionPending] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([])
  const [auditError, setAuditError] = useState<string | null>(null)
  const [auditLoading, setAuditLoading] = useState(false)
  const [auditToken, setAuditToken] = useState(0)
  const activeRunId = view.name === 'summary' || view.name === 'issues' ? view.runId : null
  const auditRequest = activeRunId === null ? null : `${activeRunId}:${auditToken}`
  const [trackedAuditRequest, setTrackedAuditRequest] = useState(auditRequest)
  if (trackedAuditRequest !== auditRequest) {
    setTrackedAuditRequest(auditRequest)
    setAuditLoading(auditRequest !== null)
    setAuditError(null)
  }
  const { runIssues, filteredIssues, summaryLoading, summaryError, filterState,
    filterError, saveError, hasUnsaved, editing } = useIssueEditing(activeRunId)
  const corrections = useCorrectionDraft(activeRunId, (created) => {
    setRuns((current) => [created, ...current.filter((item) => item.id !== created.id)])
    setAuditToken((current) => current + 1)
  })
  const [trackedRunId, setTrackedRunId] = useState(activeRunId)
  if (trackedRunId !== activeRunId) {
    setTrackedRunId(activeRunId)
    setActionError(null)
    setAuditEvents([])
    setAuditError(null)
  }

  useEffect(() => editing.onSaved(() => setAuditToken((current) => current + 1)), [editing])

  useEffect(() => {
    if (!activeRunId) {
      return
    }
    let cancelled = false
    listAudit(activeRunId)
      .then((events) => {
        if (!cancelled) {
          setAuditEvents(events)
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setAuditEvents([])
          setAuditError(messageFrom(error))
        }
      })
      .finally(() => {
        if (!cancelled) {
          setAuditLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [activeRunId, auditToken])

  useEffect(() => {
    let cancelled = false

    Promise.all([getMeta(), listProfiles(), listRuns()])
      .then(([meta, nextProfiles, nextRuns]) => {
        if (cancelled) {
          return
        }
        setLimits(meta)
        setProfiles(nextProfiles)
        setRuns(nextRuns)
        setCatalogState('ready')
      })
      .catch((error: unknown) => {
        if (cancelled) {
          return
        }
        setCatalogState('error')
        setCatalogError(messageFrom(error))
      })

    return () => {
      cancelled = true
    }
  }, [reloadToken])

  async function handleStartMigration(runId: string) {
    setActionPending(true)
    setActionError(null)
    try {
      const updated = await migrateRun(runId)
      setRuns((current) => current.map((run) => (run.id === updated.id ? updated : run)))
      editing.reload()
      setAuditToken((current) => current + 1)
    } catch (error) {
      setActionError(messageFrom(error))
    } finally {
      setActionPending(false)
    }
  }

  function handleExternalCompared(updated: Run) {
    setRuns((current) => current.map((run) => (run.id === updated.id ? updated : run)))
    editing.reload()
    setAuditToken((current) => current + 1)
  }

  async function handleVerify(runId: string) {
    setActionPending(true)
    setActionError(null)
    try {
      const updated = await verifyRun(runId)
      setRuns((current) => current.map((run) => (run.id === updated.id ? updated : run)))
      editing.reload()
      setAuditToken((current) => current + 1)
    } catch (error) {
      setActionError(messageFrom(error))
    } finally {
      setActionPending(false)
    }
  }

  async function handleCreateRun(input: Parameters<typeof createRun>[0]) {
    const run = await createRun(input)
    setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)])
    setAuditToken((current) => current + 1)
    setView({ name: 'summary', runId: run.id })
  }

  async function handleExport(filters: IssueFilters) {
    if (view.name !== 'issues') {
      return
    }
    await downloadIssues(view.runId, {
      phase: filters.phase === 'all' ? undefined : filters.phase,
      severity: filters.severity === 'all' ? undefined : filters.severity,
      resolution: filters.resolution === 'all' ? undefined : filters.resolution,
      search: filters.search.trim() || undefined,
    })
  }

  function renderCatalogGate() {
    if (catalogState === 'loading') {
      return (
        <div className="view">
          <EmptyState title="Loading runs" description="Fetching rehearsal history." />
        </div>
      )
    }
    if (catalogState === 'error' || !limits) {
      return (
        <div className="view">
          <EmptyState
            title="The rehearsal API could not be reached"
            description={catalogError ?? 'Start the API and try again.'}
            action={
              <button
                type="button"
                className="button"
                onClick={() => {
                  setCatalogState('loading')
                  setReloadToken((current) => current + 1)
                }}
              >
                Try again
              </button>
            }
          />
        </div>
      )
    }
    return null
  }

  function renderView() {
    if (view.name === 'runs') {
      return (
        <RunsListView
          mode={mode}
          runs={runs}
          profiles={profiles}
          catalogState={catalogState}
          catalogError={catalogError}
          onRetry={() => {
            setCatalogState('loading')
            setCatalogError(null)
            setReloadToken((current) => current + 1)
          }}
          onNavigate={setView}
        />
      )
    }

    const gate = renderCatalogGate()
    if (gate || !limits) {
      return gate
    }

    if (view.name === 'new-run') {
      return (
        <NewRunView
          mode={mode}
          profiles={profiles}
          limits={limits}
          onNavigate={setView}
          onCreate={handleCreateRun}
        />
      )
    }

    if (view.name === 'summary' || view.name === 'issues') {
      const run = runs.find((item) => item.id === view.runId)

      if (!run) {
        return (
          <div className="view">
            <EmptyState
              title="Run not found"
              description="This run is not in the current rehearsal history."
              action={
                <button
                  type="button"
                  className="button"
                  onClick={() => setView({ name: 'runs' })}
                >
                  Back to runs
                </button>
              }
            />
          </div>
        )
      }

      const profile = profiles.find((item) => item.id === run.profileId) ?? null

      if (view.name === 'summary') {
        return (
          <RunSummaryView
            mode={mode}
            run={run}
            issues={runIssues}
            profile={profile}
            issuesLoading={summaryLoading}
            issuesError={summaryError}
            actionPending={actionPending}
            actionError={actionError}
            onNavigate={setView}
            onVerify={handleVerify}
            onStartMigration={handleStartMigration}
            onExternalCompared={handleExternalCompared}
            auditEvents={auditEvents}
            auditLoading={auditLoading}
            auditError={auditError}
          />
        )
      }

      return (
        <ExceptionExplorerView
          key={`${run.id}-${view.phase ?? 'all'}-${view.severity ?? 'all'}`}
          mode={mode}
          run={run}
          issues={filteredIssues}
          runIssues={runIssues}
          totalIssues={runIssues.length}
          corrections={corrections}
          issuesLoading={filterState === 'loading'}
          issuesError={filterError}
          initialPhase={view.phase}
          initialSeverity={view.severity}
          onNavigate={setView}
          onFiltersChange={editing.setFilters}
          onRetry={editing.retryLoad}
          onResolutionChange={editing.resolution}
          onNoteChange={editing.note}
          auditEvents={auditEvents}
          auditLoading={auditLoading}
          auditError={auditError}
          onExport={handleExport}
        />
      )
    }

    return null
  }

  const currentRun = activeRunId
    ? runs.find((item) => item.id === activeRunId) ?? null
    : null

  return (
    <AppShell
      mode={mode}
      onModeChange={setMode}
      storageNote={storageNote}
      currentView={view}
      currentRun={currentRun}
      onNavigate={setView}
    >
      {saveError ? (
        <div className="alert" role="alert">
          <p className="alert__title">Some edits could not be saved</p>
          <p>{saveError}</p>
          <button type="button" className="button" onClick={editing.retrySaves}>Retry saving</button>
        </div>
      ) : hasUnsaved ? <p role="status">Saving edits…</p> : null}
      {renderView()}
    </AppShell>
  )
}

export default App
