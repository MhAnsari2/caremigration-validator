import type { IssueQuery } from '../api/client.ts'
import { readAllPages } from '../api/pages.ts'
import type { IssueFilters, MigrationIssue, ResolutionStatus } from '../types.ts'

type Patch = { note?: string; resolution?: ResolutionStatus }
type Draft = {
  runId: string
  values: Patch
  dirty: Patch
  saving: boolean
  error: string | null
  timer?: ReturnType<typeof setTimeout>
}
type Api = {
  listIssues: (runId: string, query?: IssueQuery) => Promise<{
    items: MigrationIssue[]
    total: number
    limit: number
    offset: number
  }>
  updateIssue: (id: string, patch: Patch) => Promise<MigrationIssue>
}
const defaults: IssueFilters = { search: '', phase: 'all', severity: 'all', resolution: 'all' }
const message = (error: unknown) => error instanceof Error ? error.message : 'The request failed.'

/** Owns issue reads and edits; independent of React and of the HTTP transport. */
export function createIssueEditing(api: Api) {
  let state = {
    runIssues: [] as MigrationIssue[], filteredIssues: [] as MigrationIssue[],
    summaryLoading: false, summaryError: null as string | null,
    filterState: 'loading' as 'loading' | 'ready' | 'error', filterError: null as string | null,
    saveError: null as string | null, hasUnsaved: false,
  }
  let runId: string | null = null
  let generation = 0
  let summaryRequest = 0
  let filterRequest = 0
  let filters = defaults
  const drafts = new Map<string, Draft>()
  const listeners = new Set<() => void>()
  const savedListeners = new Set<() => void>()
  function publish(change: Partial<typeof state> = {}) {
    state = { ...state, ...change,
      hasUnsaved: [...drafts.values()].some(d => d.saving || Object.keys(d.dirty).length > 0),
      saveError: [...drafts.entries()].filter(([, d]) => d.error)
        .map(([id, d]) => `${id}: ${d.error} Your edits are retained in this session; retry saving.`).join(' ') || null,
    }
    listeners.forEach(listener => listener())
  }
  function overlay(items: MigrationIssue[]) {
    return items.map(issue => ({ ...issue, ...drafts.get(issue.id)?.values }))
  }
  function readIssues(target: string, query: IssueQuery) {
    return readAllPages(
      (offset, limit) => api.listIssues(target, { ...query, limit, offset }),
      { key: (issue) => issue.id },
    )
  }
  async function loadSummary() {
    if (!runId) return
    const target = runId, epoch = generation, request = ++summaryRequest
    publish({ summaryLoading: true, summaryError: null })
    try {
      const items = await readIssues(target, {})
      if (epoch !== generation || target !== runId || request !== summaryRequest) return
      publish({ runIssues: overlay(items), summaryLoading: false })
    } catch (error) {
      if (epoch !== generation || target !== runId || request !== summaryRequest) return
      publish({ summaryError: message(error), summaryLoading: false })
    }
  }
  async function loadFiltered() {
    if (!runId) return
    const target = runId, epoch = generation, request = ++filterRequest
    const query: IssueQuery = {
      phase: filters.phase === 'all' ? undefined : filters.phase,
      severity: filters.severity === 'all' ? undefined : filters.severity,
      resolution: filters.resolution === 'all' ? undefined : filters.resolution,
      search: filters.search.trim() || undefined,
    }
    publish({ filterState: 'loading', filterError: null })
    try {
      const items = await readIssues(target, query)
      if (epoch !== generation || target !== runId || request !== filterRequest) return
      publish({ filteredIssues: overlay(items), filterState: 'ready' })
    } catch (error) {
      if (epoch !== generation || target !== runId || request !== filterRequest) return
      publish({ filterState: 'error', filterError: message(error) })
    }
  }
  async function save(id: string, draft: Draft) {
    if (draft.saving || !Object.keys(draft.dirty).length) return
    clearTimeout(draft.timer)
    draft.timer = undefined
    const patch = { ...draft.dirty }
    draft.dirty = {}
    draft.saving = true
    publish()
    try {
      const updated = await api.updateIssue(id, patch)
      // Reconcile only acknowledged fields, never the entire stale response.
      const acknowledged: Patch = {}
      if (patch.note !== undefined && draft.dirty.note === undefined) {
        acknowledged.note = updated.note
        delete draft.values.note
      }
      if (patch.resolution !== undefined && draft.dirty.resolution === undefined) {
        acknowledged.resolution = updated.resolution
        delete draft.values.resolution
      }
      if (runId === draft.runId) {
        // Invalidate pre-save reads before retiring the optimistic overlay.
        summaryRequest++
        filterRequest++
        const reconcile = (items: MigrationIssue[]) => items.map(issue =>
          issue.id === id ? { ...issue, ...acknowledged } : issue)
        publish({ runIssues: reconcile(state.runIssues), filteredIssues: reconcile(state.filteredIssues) })
      }
      draft.error = null
      savedListeners.forEach((listener) => listener())
    } catch (error) {
      draft.dirty = { ...patch, ...draft.dirty }
      draft.error = message(error)
    } finally {
      draft.saving = false
      publish({ runIssues: overlay(state.runIssues), filteredIssues: overlay(state.filteredIssues) })
    }
    if (draft.error) return // Explicit retry; never discard the failed patch.
    if (Object.keys(draft.dirty).length) {
      if (!draft.timer) void save(id, draft)
    }
    if (runId === draft.runId) {
      // Query the current server filter, including membership changes after resolution saves.
      void loadSummary()
      void loadFiltered()
    }
  }
  function edit(id: string, patch: Patch, debounce: boolean) {
    if (!runId) return
    let draft = drafts.get(id)
    if (!draft) {
      draft = { runId, values: {}, dirty: {}, saving: false, error: null }
      drafts.set(id, draft)
    }
    draft.values = { ...draft.values, ...patch }
    draft.dirty = { ...draft.dirty, ...patch }
    clearTimeout(draft.timer)
    draft.timer = undefined
    publish({ runIssues: overlay(state.runIssues), filteredIssues: overlay(state.filteredIssues) })
    if (debounce) {
      const pending = draft
      draft.timer = setTimeout(() => { pending.timer = undefined; void save(id, pending) }, 400)
    } else void save(id, draft)
  }
  function flush() {
    drafts.forEach((draft, id) => {
      clearTimeout(draft.timer)
      draft.timer = undefined
      if (!draft.error) void save(id, draft)
    })
  }
  return {
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    getSnapshot: () => state,
    setRun(next: string | null) {
      if (next === runId) return
      runId = next
      generation++
      filters = defaults
      publish({ runIssues: [], filteredIssues: [], summaryError: null, filterError: null,
        summaryLoading: !!next, filterState: 'loading' })
      flush() // Navigation sends pending notes; drafts/errors survive returning to a run.
      void loadSummary()
    },
    setFilters(next: IssueFilters) { filters = { ...next }; void loadFiltered() },
    retryLoad() { void loadFiltered() },
    note(id: string, value: string) { edit(id, { note: value }, true) },
    resolution(id: string, value: ResolutionStatus) { edit(id, { resolution: value }, false) },
    retrySaves() { drafts.forEach((draft, id) => { if (draft.error) void save(id, draft) }) },
    flush,
    onSaved(listener: () => void) {
      savedListeners.add(listener)
      return () => {
        savedListeners.delete(listener)
      }
    },
    reload() {
      void loadSummary()
      void loadFiltered()
    },
  }
}
