import { useEffect, useId, useState } from 'react'
import { ApiError, getCorrectionContext } from '../api/client'
import type { CorrectionController } from '../hooks/useCorrectionDraft'
import { chooseCorrectionRecord } from '../presentation/correctionDraft'
import type { CorrectionContext, CorrectionMatch, MigrationIssue } from '../types'
import type { PresentationMode } from '../presentation/mode'

function shownValue(value: string): string {
  return value.length > 0 ? value : '(empty)'
}

interface SourceCorrectionProps {
  runId: string
  issue: MigrationIssue
  draft: CorrectionController
  mode: PresentationMode
  onOpenRun: (runId: string) => void
}

function SourceCorrection({ runId, issue, draft, mode, onOpenRun }: SourceCorrectionProps) {
  const baseId = useId()
  const [context, setContext] = useState<CorrectionContext | null>(null)
  const [contextFor, setContextFor] = useState<string | null>(null)
  const [contextError, setContextError] = useState<string | null>(null)
  const [fieldName, setFieldName] = useState('')
  const [corrected, setCorrected] = useState('')
  const [reason, setReason] = useState('')
  const [preparedFor, setPreparedFor] = useState<string | null>(null)
  const [choice, setChoice] = useState<{ recordNumber: number; sourceLine: number } | null>(null)
  const [choiceFor, setChoiceFor] = useState<string | null>(null)
  const guided = mode === 'guided'
  const visibleContext = contextFor === issue.id ? context : null
  const matches = visibleContext?.matches ?? []
  if (choiceFor !== issue.id) {
    setChoiceFor(issue.id)
    setChoice(null)
  }
  const match = chooseCorrectionRecord(matches, choice)
  const selected = match?.fields.find((field) => field.name === fieldName) ?? null

  useEffect(() => {
    let cancelled = false
    const issueId = issue.id
    getCorrectionContext(runId, issueId).then((next) => {
      if (cancelled) return
      setContext(next)
      setContextFor(issueId)
      setContextError(null)
    }).catch((error: unknown) => {
      if (cancelled) return
      setContext(null)
      setContextFor(issueId)
      setContextError(error instanceof ApiError ? error.message : 'The source record could not be loaded.')
    })
    return () => {
      cancelled = true
    }
  }, [runId, issue.id])

  if (visibleContext && preparedFor !== issue.id && match) {
    const existing = draft.pendingItems.find((item) => item.recordNumber === match.recordNumber)
    const nextField = existing?.fieldName ?? match.suggestedField ?? match.fields[0]?.name ?? ''
    const nextValue = existing?.correctedValue ?? ''
    const nextReason = existing?.reason ?? ''
    setPreparedFor(issue.id)
    setFieldName(nextField)
    setCorrected(nextValue)
    setReason(nextReason)
  }

  function addToDraft(current: CorrectionMatch) {
    if (!selected || corrected === selected.value || reason.trim().length === 0) return
    draft.upsert({
      recordNumber: current.recordNumber,
      sourceLine: current.sourceLine,
      fieldName: selected.name,
      originalValue: selected.value,
      correctedValue: corrected,
      reason: reason.trim(),
    })
  }

  const canCreate = draft.generation > 0
    && !draft.dirty
    && !draft.saving
    && !draft.applying
    && draft.appliedRunId === null
    && draft.pendingItems.length > 0
    && draft.serverItems.length > 0

  return (
    <section className="source-correction" aria-labelledby={`${baseId}-title`}>
      <h3 id={`${baseId}-title`}>Source correction</h3>
      <p>
        {guided
          ? 'A review note is not a source correction. This draft stays separate until you create a revised migration.'
          : 'A review note is not a source correction. Resolution and note do not change stored source records.'}
      </p>
      {contextError ? <p role="alert">{contextError}</p> : null}
      {draft.loadError ? <p role="alert">{draft.loadError}</p> : null}
      {visibleContext && !visibleContext.sourceAvailable ? <p>{visibleContext.message}</p> : null}
      {visibleContext?.sourceAvailable && matches.length === 0 ? <p>{visibleContext.message}</p> : null}
      {visibleContext?.sourceAvailable && matches.length > 1 && match === null ? (
        <fieldset className="source-correction__records">
          <legend>Choose the source record</legend>
          <p>{visibleContext.message}</p>
          {matches.map((item) => {
            const id = `${baseId}-record-${item.recordNumber}-${item.sourceLine}`
            return (
              <label key={id} htmlFor={id}>
                <input
                  id={id}
                  type="radio"
                  name={`${baseId}-record`}
                  checked={false}
                  onChange={() => {
                    setChoice({ recordNumber: item.recordNumber, sourceLine: item.sourceLine })
                    setPreparedFor(null)
                  }}
                />
                Record {item.recordNumber}, source line {item.sourceLine}
              </label>
            )
          })}
        </fieldset>
      ) : null}
      {visibleContext?.sourceAvailable && match ? (
        <>
          <p>
            {matches.length > 1 ? 'Selected record. ' : `${visibleContext.message} `}
            Record {match.recordNumber}, source line {match.sourceLine}.
          </p>
          {matches.length > 1 ? (
            <button type="button" className="button button--small" onClick={() => { setChoice(null); setPreparedFor(null) }}>
              Choose a different record
            </button>
          ) : null}
          <div className="field">
            <label className="field__label" htmlFor={`${baseId}-field`}>Source field</label>
            <select
              id={`${baseId}-field`}
              className="select-input"
              value={fieldName}
              onChange={(event) => {
                const name = event.target.value
                setFieldName(name)
                const cell = match.fields.find((field) => field.name === name)
                const existing = draft.pendingItems.find((item) => item.recordNumber === match.recordNumber && item.fieldName === name)
                setCorrected(existing?.correctedValue ?? '')
                setReason(existing?.reason ?? '')
                if (cell && existing === undefined) setCorrected('')
              }}
            >
              {match.fields.map((field) => (
                <option key={field.name} value={field.name}>{field.name}</option>
              ))}
            </select>
          </div>
          <div className="compare-grid">
            <div className="compare-cell compare-cell--source">
              <span className="compare-cell__label">Original value</span>
              <span className="compare-cell__value">{selected ? shownValue(selected.value) : '(empty)'}</span>
            </div>
            <div className="compare-cell">
              <label className="compare-cell__label" htmlFor={`${baseId}-corrected`}>Corrected value</label>
              <input
                id={`${baseId}-corrected`}
                className="text-input"
                value={corrected}
                onChange={(event) => setCorrected(event.target.value)}
              />
            </div>
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${baseId}-reason`}>Correction reason</label>
            <textarea
              id={`${baseId}-reason`}
              className="textarea-input"
              rows={2}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
            <p className="results-footnote">An empty replacement is allowed. The existing checks decide whether that record can be imported.</p>
          </div>
          <button
            type="button"
            className="button"
            onClick={() => addToDraft(match)}
            disabled={!selected || corrected === selected.value || reason.trim().length === 0}
          >
            Add to correction draft
          </button>
        </>
      ) : null}

      {visibleContext?.sourceAvailable ? (
      <>
      <h4>Draft to review</h4>
      {draft.pendingItems.length === 0 ? (
        <p>No source correction is in the draft. Saving a note does not add one.</p>
      ) : (
        <ul className="correction-list">
          {draft.pendingItems.map((item) => (
            <li key={`${item.recordNumber}-${item.fieldName}`}>
              <p>
                Record {item.recordNumber}, source line {item.sourceLine}, {item.fieldName}: <code>{shownValue(item.originalValue)}</code>
                {' → '}
                <code>{shownValue(item.correctedValue)}</code>
              </p>
              <p>{item.reason}</p>
              <button type="button" className="button button--small" onClick={() => draft.remove(item.recordNumber, item.fieldName)}>
                Remove from draft
              </button>
            </li>
          ))}
        </ul>
      )}
      <p>
        {draft.dirty
          ? `Unsaved correction draft. Saved version ${draft.generation} is not this list.`
          : `Saved correction version ${draft.generation}.`}
        {draft.appliedRunId ? ` Version ${draft.generation} already created ${draft.appliedRunId}.` : ''}
      </p>
      <div className="results-actions">
        <button
          type="button"
          className="button button--primary"
          onClick={draft.save}
          disabled={draft.saving || !draft.dirty || (draft.pendingItems.length === 0 && draft.serverItems.length === 0)}
        >
          {draft.saving
            ? 'Saving correction draft…'
            : draft.pendingItems.length === 0 && draft.serverItems.length > 0
              ? 'Clear saved correction draft'
              : 'Save correction draft'}
        </button>
        <button type="button" className="button" onClick={draft.discard} disabled={!draft.dirty || draft.saving}>
          Discard unsaved corrections
        </button>
        <button type="button" className="button" onClick={draft.apply} disabled={!canCreate}>
          {draft.applying ? 'Creating revised migration…' : 'Create revised migration'}
        </button>
      </div>
      {draft.saveError ? <p role="alert">{draft.saveError}</p> : null}
      {draft.applyError ? <p role="alert">{draft.applyError}</p> : null}
      {!canCreate && draft.dirty && draft.pendingItems.length > 0 ? (
        <p>Save the draft before creating a revised migration. The new run uses the saved version only.</p>
      ) : null}
      {draft.pendingItems.length === 0 && draft.serverItems.length > 0 ? (
        <p>Clearing the saved draft removes every correction. An empty draft cannot create a revised migration.</p>
      ) : null}
      {draft.lastCreatedRunId ? (
        <p>
          Revised migration {draft.lastCreatedRunId} was created.
          {' '}
          {draft.migrationStarted
            ? 'Migration ran on the revised input. That does not mean every source record was imported, and verification has not been run.'
            : 'No record was eligible, so migration did not start. Verification was not run.'}
          {' '}
          <button type="button" className="button button--small" onClick={() => onOpenRun(draft.lastCreatedRunId!)}>
            Open revised migration
          </button>
        </p>
      ) : null}
      {draft.revisedRuns.length > 0 ? (
        <ul className="correction-list">
          {draft.revisedRuns.map((link) => (
            <li key={link.revisedRunId}>
              <button type="button" className="link-button" onClick={() => onOpenRun(link.revisedRunId)}>
                Version {link.generation}: {link.revisedRunId}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      </>
      ) : null}
    </section>
  )
}

export default SourceCorrection
