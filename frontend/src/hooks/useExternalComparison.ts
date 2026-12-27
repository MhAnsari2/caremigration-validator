import { useEffect, useRef, useState } from 'react'

import {
  compareExternalTarget,
  downloadIssues,
  previewExternalComparison,
  reviewExternalComparison,
} from '../api/client.ts'
import {
  buildExportMapping,
  draftForProfile,
  emptyDraft,
  fileKey,
  responseIsCurrent,
} from '../presentation/externalDraft.ts'
import type { ExportDraft, FieldDraft, ResponseStamp } from '../presentation/externalDraft.ts'
import type { ExternalReview, Run, SourceDiscovery, TargetProfile } from '../types.ts'

type Busy = 'preview' | 'review' | 'compare' | 'export' | null

export interface HeldReview {
  generation: number
  fileKey: string
  review: ExternalReview
}

function messageFrom(error: unknown): string {
  return error instanceof Error && error.message ? error.message : 'The request failed.'
}

function sameFile(started: ResponseStamp, current: ResponseStamp): boolean {
  return started.runId === current.runId && started.fileKey === current.fileKey
}

/**
 * Shared external-comparison draft. It lives above the mode-specific summaries,
 * so switching Guided and Professional keeps the file and the mapping.
 * A response is applied only when the file, run, and mapping generation still match.
 */
export function useExternalComparison(
  run: Run,
  profile: TargetProfile | null,
  onUpdated: (run: Run) => void,
) {
  const scope = `${run.id}:${profile?.id ?? ''}:${profile?.version ?? ''}`
  const [boundScope, setBoundScope] = useState(scope)
  const [generation, setGeneration] = useState(0)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<SourceDiscovery | null>(null)
  const [review, setReview] = useState<HeldReview | null>(null)
  const [draft, setDraft] = useState<ExportDraft>(() => profile ? draftForProfile(profile) : emptyDraft())
  const [busy, setBusy] = useState<Busy>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const generationRef = useRef(0)
  const fileRef = useRef<File | null>(null)
  const runIdRef = useRef(run.id)
  const requestRef = useRef(0)

  if (boundScope !== scope) {
    setBoundScope(scope)
    setGeneration(generation + 1)
    setFile(null)
    setPreview(null)
    setReview(null)
    setDraft(profile ? draftForProfile(profile) : emptyDraft())
    setBusy(null)
    setError(null)
    setNotice(null)
  }

  useEffect(() => {
    generationRef.current = generation
    fileRef.current = file
    runIdRef.current = run.id
  }, [generation, file, run.id])

  function bump(): number {
    generationRef.current += 1
    setGeneration(generationRef.current)
    setReview(null)
    return generationRef.current
  }

  function currentStamp(): ResponseStamp {
    return {
      generation: generationRef.current,
      runId: runIdRef.current,
      fileKey: fileRef.current ? fileKey(fileRef.current) : '',
    }
  }

  function selectFile(next: File | null) {
    bump()
    setFile(next)
    fileRef.current = next
    setPreview(null)
    setError(null)
    setNotice(null)
    setDraft((current) => ({
      ...current,
      ignored: [],
      fields: current.fields.map((field) => ({
        ...field,
        sourceColumn: '',
        absent: false,
        dateFormat: '',
      })),
    }))
  }

  function edit(recipe: (current: ExportDraft) => ExportDraft) {
    bump()
    setError(null)
    setNotice(null)
    setDraft(recipe)
  }

  function setEmptyCell(value: ExportDraft['emptyCell']) {
    edit((current) => ({ ...current, emptyCell: value }))
  }

  function setTokenChoice(value: ExportDraft['tokenChoice']) {
    edit((current) => ({ ...current, tokenChoice: value }))
  }

  function setNullToken(value: string) {
    edit((current) => ({ ...current, nullToken: value, tokenChoice: 'exact' }))
  }

  function patchField(name: string, patch: Partial<FieldDraft>) {
    edit((current) => ({
      ...current,
      ignored: patch.sourceColumn
        ? current.ignored.filter((column) => column !== patch.sourceColumn)
        : current.ignored,
      fields: current.fields.map((field) => (
        field.destinationField === name ? { ...field, ...patch } : field
      )),
    }))
  }

  function setSourceColumn(name: string, sourceColumn: string) {
    patchField(name, { sourceColumn, absent: false })
  }

  function setAbsent(name: string, absent: boolean) {
    patchField(name, absent
      ? { absent: true, sourceColumn: '', dateFormat: '' }
      : { absent: false })
  }

  function setDateFormat(name: string, dateFormat: string) {
    patchField(name, { dateFormat })
  }

  function toggleIgnored(column: string, ignored: boolean) {
    edit((current) => ({
      ...current,
      ignored: ignored
        ? [...current.ignored.filter((name) => name !== column), column]
        : current.ignored.filter((name) => name !== column),
    }))
  }

  function applySuggestion(destinationField: string, sourceColumn: string) {
    patchField(destinationField, { sourceColumn, absent: false })
  }

  async function previewFile() {
    const selected = fileRef.current
    if (!selected) return
    const stamp = currentStamp()
    const requestId = ++requestRef.current
    setBusy('preview')
    setError(null)
    setNotice(null)
    try {
      const result = await previewExternalComparison(stamp.runId, selected)
      if (!sameFile(stamp, currentStamp())) return
      setPreview(result)
    } catch (caught) {
      if (!sameFile(stamp, currentStamp())) return
      setError(messageFrom(caught))
      setPreview(null)
    } finally {
      if (requestRef.current === requestId) setBusy(null)
    }
  }

  async function reviewMapping() {
    const selected = fileRef.current
    if (!selected || !profile || !preview) return
    const built = buildExportMapping(profile, draft, preview.headers)
    if ('errors' in built) {
      setError(built.errors.join(' '))
      setReview(null)
      return
    }
    const stamp = currentStamp()
    const requestId = ++requestRef.current
    setBusy('review')
    setError(null)
    setNotice(null)
    try {
      const result = await reviewExternalComparison(stamp.runId, selected, JSON.stringify(built.document))
      if (!responseIsCurrent(stamp, currentStamp())) return
      setReview({ generation: stamp.generation, fileKey: stamp.fileKey, review: result })
      if (!result.accepted) {
        setError(result.errors.join(' '))
      }
    } catch (caught) {
      if (!responseIsCurrent(stamp, currentStamp())) return
      setError(messageFrom(caught))
      setReview(null)
    } finally {
      if (requestRef.current === requestId) setBusy(null)
    }
  }

  async function compareFile() {
    const selected = fileRef.current
    const held = review
    if (!selected || !profile || !preview || !held?.review.accepted) return
    if (held.generation !== generationRef.current || held.fileKey !== fileKey(selected)) return
    const built = buildExportMapping(profile, draft, preview.headers)
    if ('errors' in built) {
      setError(built.errors.join(' '))
      return
    }
    const stamp = currentStamp()
    const requestId = ++requestRef.current
    setBusy('compare')
    setError(null)
    setNotice(null)
    try {
      const updated = await compareExternalTarget(stamp.runId, selected, JSON.stringify(built.document))
      onUpdated(updated)
      if (responseIsCurrent(stamp, currentStamp())) {
        setNotice('The comparison was recorded. Loaded records, migration counts, and the expectation were not changed.')
      }
    } catch (caught) {
      if (!responseIsCurrent(stamp, currentStamp())) return
      setError(messageFrom(caught))
    } finally {
      if (requestRef.current === requestId) setBusy(null)
    }
  }

  async function exportFindings() {
    const requestId = ++requestRef.current
    setBusy('export')
    setError(null)
    try {
      await downloadIssues(run.id, { phase: 'external-comparison' })
    } catch (caught) {
      setError(messageFrom(caught))
    } finally {
      if (requestRef.current === requestId) setBusy(null)
    }
  }

  const reviewCurrent = review !== null
    && review.generation === generation
    && file !== null
    && review.fileKey === fileKey(file)

  return {
    generation,
    file,
    preview,
    review: reviewCurrent ? review.review : null,
    draft,
    busy,
    error,
    notice,
    selectFile,
    setEmptyCell,
    setTokenChoice,
    setNullToken,
    setSourceColumn,
    setAbsent,
    setDateFormat,
    toggleIgnored,
    applySuggestion,
    previewFile,
    reviewMapping,
    compareFile,
    exportFindings,
  }
}
