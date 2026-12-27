import { useEffect, useRef, useState } from 'react'
import {
  ApiError,
  createRevisedRun,
  getCorrectionDraft,
  saveCorrectionDraft,
} from '../api/client'
import { draftsDiffer, removeCorrection, upsertCorrection } from '../presentation/correctionDraft'
import type { CorrectionItem, RevisedRunLink, Run } from '../types'

export interface CorrectionController {
  status: 'idle' | 'loading' | 'ready' | 'error'
  sourceAvailable: boolean
  generation: number
  serverItems: CorrectionItem[]
  pendingItems: CorrectionItem[]
  appliedRunId: string | null
  revisedRuns: RevisedRunLink[]
  loadError: string | null
  saveError: string | null
  applyError: string | null
  saving: boolean
  applying: boolean
  dirty: boolean
  lastCreatedRunId: string | null
  migrationStarted: boolean | null
  upsert: (item: CorrectionItem) => void
  remove: (recordNumber: number, fieldName: string) => void
  discard: () => void
  save: () => void
  apply: () => void
}

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error && error.message) return error.message
  return 'The request failed.'
}

export function useCorrectionDraft(
  runId: string | null,
  onCreated: (run: Run) => void,
): CorrectionController {
  const [runKey, setRunKey] = useState(runId)
  const [loadToken, setLoadToken] = useState(0)
  const [status, setStatus] = useState<CorrectionController['status']>(runId ? 'loading' : 'idle')
  const [sourceAvailable, setSourceAvailable] = useState(false)
  const [generation, setGeneration] = useState(0)
  const [serverItems, setServerItems] = useState<CorrectionItem[]>([])
  const [pendingItems, setPendingItems] = useState<CorrectionItem[]>([])
  const [appliedRunId, setAppliedRunId] = useState<string | null>(null)
  const [revisedRuns, setRevisedRuns] = useState<RevisedRunLink[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [applyError, setApplyError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [applying, setApplying] = useState(false)
  const [lastCreatedRunId, setLastCreatedRunId] = useState<string | null>(null)
  const [migrationStarted, setMigrationStarted] = useState<boolean | null>(null)
  const touched = useRef(false)
  const epoch = useRef(0)
  const seenRun = useRef(runId)

  if (runKey !== runId) {
    setRunKey(runId)
    setStatus(runId ? 'loading' : 'idle')
    setSourceAvailable(false)
    setGeneration(0)
    setServerItems([])
    setPendingItems([])
    setAppliedRunId(null)
    setRevisedRuns([])
    setLoadError(null)
    setSaveError(null)
    setApplyError(null)
    setSaving(false)
    setApplying(false)
    setLastCreatedRunId(null)
    setMigrationStarted(null)
  }

  useEffect(() => {
    if (!runId) return
    if (seenRun.current !== runId) {
      seenRun.current = runId
      touched.current = false
    }
    const token = ++epoch.current
    let cancelled = false
    getCorrectionDraft(runId).then((draft) => {
      if (cancelled || token !== epoch.current) return
      setSourceAvailable(draft.sourceAvailable)
      setGeneration(draft.generation)
      setServerItems(draft.items)
      setAppliedRunId(draft.appliedRunId)
      setRevisedRuns(draft.revisedRuns)
      setPendingItems((current) => (touched.current ? current : draft.items))
      setLoadError(null)
      setStatus('ready')
    }).catch((error: unknown) => {
      if (cancelled || token !== epoch.current) return
      setLoadError(messageFrom(error))
      setStatus('error')
    })
    return () => {
      cancelled = true
    }
  }, [runId, loadToken])

  useEffect(() => {
    const dirty = draftsDiffer(serverItems, pendingItems)
    if (!dirty && !saving && !applying) return
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [serverItems, pendingItems, saving, applying])

  function reload() {
    setLoadToken((current) => current + 1)
  }

  function upsert(item: CorrectionItem) {
    touched.current = true
    setPendingItems((current) => upsertCorrection(current, item))
    setSaveError(null)
    setApplyError(null)
  }

  function remove(recordNumber: number, fieldName: string) {
    touched.current = true
    setPendingItems((current) => removeCorrection(current, recordNumber, fieldName))
  }

  function discard() {
    touched.current = false
    setPendingItems(serverItems)
    setSaveError(null)
  }

  function save() {
    if (!runId || saving) return
    if (pendingItems.length === 0 && serverItems.length === 0) return
    const token = epoch.current
    const snapshot = pendingItems
    setSaving(true)
    setSaveError(null)
    saveCorrectionDraft(runId, generation, snapshot).then((draft) => {
      if (token !== epoch.current) return
      setSaving(false)
      setSourceAvailable(draft.sourceAvailable)
      setGeneration(draft.generation)
      setServerItems(draft.items)
      setAppliedRunId(draft.appliedRunId)
      setRevisedRuns(draft.revisedRuns)
      setPendingItems((current) => {
        const moved = draftsDiffer(snapshot, current)
        if (!moved) touched.current = false
        return moved ? current : draft.items
      })
    }).catch((error: unknown) => {
      if (token !== epoch.current) return
      setSaving(false)
      setSaveError(messageFrom(error))
      if (error instanceof ApiError && error.status === 409) reload()
    })
  }

  function apply() {
    if (!runId || applying || draftsDiffer(serverItems, pendingItems) || generation < 1 || appliedRunId) return
    if (serverItems.length === 0) return
    const token = epoch.current
    setApplying(true)
    setApplyError(null)
    createRevisedRun(runId, generation).then((createdRun) => {
      if (token !== epoch.current) return
      setApplying(false)
      setLastCreatedRunId(createdRun.run.id)
      setMigrationStarted(createdRun.migrationStarted)
      setAppliedRunId(createdRun.run.id)
      touched.current = false
      onCreated(createdRun.run)
      reload()
    }).catch((error: unknown) => {
      if (token !== epoch.current) return
      setApplying(false)
      setApplyError(messageFrom(error))
      if (error instanceof ApiError && error.status === 409) reload()
    })
  }

  return {
    status,
    sourceAvailable,
    generation,
    serverItems,
    pendingItems,
    appliedRunId,
    revisedRuns,
    loadError,
    saveError,
    applyError,
    saving,
    applying,
    dirty: draftsDiffer(serverItems, pendingItems),
    lastCreatedRunId,
    migrationStarted,
    upsert,
    remove,
    discard,
    save,
    apply,
  }
}
