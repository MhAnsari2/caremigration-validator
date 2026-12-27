/**
 * Tracks which file generation, profile, revision, and mapping a compatibility
 * result belongs to. File metadata is not an identity: two different choices
 * can share a name, size, and timestamp. A late response cannot fill the
 * current choice, and returning to an earlier choice does not restore
 * confirmation.
 */

export interface ConfigurationIdentity {
  fileEpoch: number
  profileId: string
  revisionId: string | null
  mappingStamp: string
}

export interface ConfigurationSelectionSnapshot<T> {
  report: T | null
  error: string | null
  checking: boolean
  confirmed: boolean
}

const idle = {
  report: null,
  error: null,
  checking: false,
  confirmed: false,
}

export function configurationIdentityKey(identity: ConfigurationIdentity): string {
  return [
    identity.fileEpoch,
    identity.profileId,
    identity.revisionId ?? '',
    identity.mappingStamp,
  ].join('|')
}

export function createConfigurationSelection<T>(delay = 200) {
  let generation = 0
  let identityKey = ''
  let confirmedGeneration: number | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let state: ConfigurationSelectionSnapshot<T> = idle
  const listeners = new Set<() => void>()

  function publish(next: ConfigurationSelectionSnapshot<T>) {
    state = next
    listeners.forEach((listener) => listener())
  }

  function clearTimer() {
    if (timer !== undefined) {
      clearTimeout(timer)
      timer = undefined
    }
  }

  function observe(identity: ConfigurationIdentity | null, check?: () => Promise<T>) {
    const nextKey = identity ? configurationIdentityKey(identity) : ''
    if (nextKey === identityKey) {
      return
    }
    identityKey = nextKey
    generation += 1
    confirmedGeneration = null
    clearTimer()
    if (!identity || !identity.revisionId || !identity.profileId || !check) {
      publish(idle)
      return
    }
    const epoch = generation
    publish({ report: null, error: null, checking: true, confirmed: false })
    timer = setTimeout(() => {
      timer = undefined
      void check().then(
        (report) => {
          if (epoch !== generation) {
            return
          }
          publish({
            report,
            error: null,
            checking: false,
            confirmed: confirmedGeneration === generation,
          })
        },
        (caught: unknown) => {
          if (epoch !== generation) {
            return
          }
          publish({
            report: null,
            error: caught instanceof Error ? caught.message : 'The saved match could not be compared.',
            checking: false,
            confirmed: false,
          })
        },
      )
    }, delay)
  }

  function confirm(identity: ConfigurationIdentity) {
    if (state.checking || state.report == null) {
      return
    }
    const nextKey = configurationIdentityKey(identity)
    if (nextKey !== identityKey) {
      identityKey = nextKey
      generation += 1
    }
    confirmedGeneration = generation
    publish({ ...state, confirmed: true, checking: false, error: null })
  }

  function withdraw() {
    confirmedGeneration = null
    if (!state.confirmed) {
      return
    }
    publish({ ...state, confirmed: false })
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    getSnapshot: () => state,
    observe,
    confirm,
    withdraw,
  }
}
