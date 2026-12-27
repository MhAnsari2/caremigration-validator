/** Local presentation preference. Drafts and run data are never stored here. */

export const PRESENTATION_MODES = ['guided', 'professional'] as const

export type PresentationMode = (typeof PRESENTATION_MODES)[number]

export const PRESENTATION_STORAGE_KEY = 'care-migration.presentation'

export const STORAGE_FAILURE_NOTE =
  'This browser did not keep the Guided or Professional choice. Guided is used again on the next visit.'

export interface PreferenceStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export function isPresentationMode(value: unknown): value is PresentationMode {
  return value === 'guided' || value === 'professional'
}

/** Invalid or unavailable storage uses Guided. */
export function readPresentationMode(storage: PreferenceStorage | null): PresentationMode {
  if (!storage) {
    return 'guided'
  }
  try {
    const stored = storage.getItem(PRESENTATION_STORAGE_KEY)
    return isPresentationMode(stored) ? stored : 'guided'
  } catch {
    return 'guided'
  }
}

/** Returns false when the choice could not be stored. The in-memory mode still changes. */
export function writePresentationMode(
  storage: PreferenceStorage | null,
  mode: PresentationMode,
): boolean {
  if (!storage) {
    return false
  }
  try {
    storage.setItem(PRESENTATION_STORAGE_KEY, mode)
    return true
  } catch {
    return false
  }
}

export function adjacentPresentationMode(
  mode: PresentationMode,
  direction: 1 | -1,
): PresentationMode {
  const index = PRESENTATION_MODES.indexOf(mode)
  const next = (index + direction + PRESENTATION_MODES.length) % PRESENTATION_MODES.length
  return PRESENTATION_MODES[next]
}

/** Probe once. A thrown storage API is treated as unavailable. */
export function browserPreferenceStorage(): PreferenceStorage | null {
  try {
    if (typeof localStorage === 'undefined') {
      return null
    }
    const probe = `${PRESENTATION_STORAGE_KEY}.probe`
    localStorage.setItem(probe, '1')
    localStorage.removeItem(probe)
    return localStorage
  } catch {
    return null
  }
}
