import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { listIssues, updateIssue } from '../api/client'
import { createIssueEditing } from './issueEditing'

export function useIssueEditing(runId: string | null) {
  const [editing] = useState(() => createIssueEditing({ listIssues, updateIssue }))
  const state = useSyncExternalStore(editing.subscribe, editing.getSnapshot)
  useLayoutEffect(() => { editing.setRun(runId) }, [editing, runId])
  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (editing.getSnapshot().hasUnsaved) {
        event.preventDefault()
        event.returnValue = ''
      }
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => {
      window.removeEventListener('beforeunload', beforeUnload)
      editing.flush()
    }
  }, [editing])
  return { ...state, editing }
}
