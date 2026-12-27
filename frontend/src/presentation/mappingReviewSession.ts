import type { ColumnMappingDocument, MappingReview } from '../types.ts'

export interface MappingReviewCall {
  sourceKey: string
  profileId: string
  file: File
  columnMapping: ColumnMappingDocument | null
}

export interface MappingReviewSnapshot {
  review: MappingReview | null
  error: string | null
  reviewing: boolean
}

type ReviewApi = (input: {
  profileId: string
  file: File
  columnMapping: ColumnMappingDocument | null
}) => Promise<MappingReview>

const idle: MappingReviewSnapshot = { review: null, error: null, reviewing: false }

/**
 * Owns mapping-review requests. A file, profile, or draft change invalidates
 * the in-flight request before the next one starts. A late response cannot
 * restore an older approval, error, or suggestion list.
 */
export function createMappingReviewSession(reviewMapping: ReviewApi, delay = 200) {
  let generation = 0
  let shownSource: string | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let state = idle
  const listeners = new Set<() => void>()

  function publish(next: MappingReviewSnapshot) {
    state = next
    listeners.forEach((listener) => listener())
  }

  function clearTimer() {
    if (timer !== undefined) {
      clearTimeout(timer)
      timer = undefined
    }
  }

  function invalidate(kind: 'source' | 'draft') {
    generation += 1
    clearTimer()
    if (kind === 'draft' && state.review && shownSource) {
      publish({
        review: { ...state.review, validation: { accepted: false, errors: [] } },
        error: null,
        reviewing: true,
      })
      return
    }
    shownSource = null
    publish(idle)
  }

  function schedule(input: MappingReviewCall | null) {
    const epoch = ++generation
    clearTimer()
    if (!input) {
      shownSource = null
      publish(idle)
      return
    }
    const sameSource = input.sourceKey === shownSource && state.review !== null
    shownSource = input.sourceKey
    publish({
      review: sameSource && state.review
        ? { ...state.review, validation: { accepted: false, errors: [] } }
        : null,
      error: null,
      reviewing: true,
    })
    timer = setTimeout(() => {
      timer = undefined
      void reviewMapping({
        profileId: input.profileId,
        file: input.file,
        columnMapping: input.columnMapping,
      }).then(
        (review) => {
          if (epoch !== generation) {
            return
          }
          publish({ review, error: null, reviewing: false })
        },
        (caught: unknown) => {
          if (epoch !== generation) {
            return
          }
          publish({
            review: null,
            error: caught instanceof Error ? caught.message : 'The column mapping could not be checked.',
            reviewing: false,
          })
        },
      )
    }, delay)
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    getSnapshot: () => state,
    invalidate,
    schedule,
  }
}
