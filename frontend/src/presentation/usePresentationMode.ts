import { useState } from 'react'
import {
  STORAGE_FAILURE_NOTE,
  browserPreferenceStorage,
  readPresentationMode,
  writePresentationMode,
  type PresentationMode,
} from './mode'

export function usePresentationMode() {
  const [storage] = useState(browserPreferenceStorage)
  const [mode, setModeState] = useState<PresentationMode>(() => readPresentationMode(storage))
  const [storageNote, setStorageNote] = useState<string | null>(() =>
    storage ? null : STORAGE_FAILURE_NOTE,
  )

  function setMode(next: PresentationMode) {
    setModeState(next)
    setStorageNote(writePresentationMode(storage, next) ? null : STORAGE_FAILURE_NOTE)
  }

  return { mode, setMode, storageNote }
}
