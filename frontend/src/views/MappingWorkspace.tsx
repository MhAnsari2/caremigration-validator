import type { PresentationMode } from '../presentation/mode'
import {
  assignColumn,
  clearField,
  columnExamples,
  fieldGuide,
  ignoreColumn,
  ignoreUnmatched,
  mappingProgress,
  markAbsent,
  restoreColumn,
  setCodeValue,
  setCodesReviewed,
  setDateFormat,
  suggestionFor,
  type MappingDraft,
} from '../presentation/mappingDraft'
import type { DiscoveredColumn, MappingDestinationField, MappingReview } from '../types'

export interface MappingWorkspaceProps {
  mode: PresentationMode
  baseId: string
  columns: DiscoveredColumn[]
  review: MappingReview | null
  reviewError: string | null
  reviewing: boolean
  draft: MappingDraft
  disabled: boolean
  onDraft: (draft: MappingDraft) => void
}

function headerText(review: MappingReview, name: string): string {
  const index = review.headers.indexOf(name)
  const original = index >= 0 ? review.originalHeaders[index] : name
  if (!original || original === name) {
    return name
  }
  return `${original} (compared as ${name})`
}

function constraintText(field: MappingDestinationField): string {
  const parts = [field.typeName, field.operation]
  if (field.maxLength !== null) {
    parts.push(`max ${field.maxLength}`)
  }
  if (field.allowedValues) {
    parts.push(field.allowedValues.join(', '))
  }
  if (field.businessKey) {
    parts.push('business key')
  }
  return parts.join(' · ')
}

function MappingWorkspace(props: MappingWorkspaceProps) {
  const { mode, review, draft } = props
  const guided = mode === 'guided'
  if (props.reviewError) {
    return (
      <div className="nm-alert nm-alert-danger" role="alert">
        <h3>{guided ? 'Column matching could not be checked' : 'Mapping review failed'}</h3>
        <p>{props.reviewError}</p>
      </div>
    )
  }
  if (!review) {
    return (
      <div className="nm-reading" role="status">
        <progress aria-label={guided ? 'Preparing column matching' : 'Preparing the mapping review'} />
        <p>
          {guided
            ? 'Preparing column matching. Suggestions stay unconfirmed.'
            : 'Preparing the mapping review. No suggestion is applied.'}
        </p>
      </div>
    )
  }

  const progress = mappingProgress(draft, review.destinationFields, review.headers)
  const used = new Set(
    draft.fields.flatMap((field) => (
      field.state === 'mapped' && field.sourceColumn ? [field.sourceColumn] : []
    )),
  )

  return (
    <section className="map-workspace" aria-labelledby={`${props.baseId}-map-heading`}>
      <div className="step-heading">
        <span>{guided ? '2' : '2'}</span>
        <div>
          <h2 id={`${props.baseId}-map-heading`}>
            {guided ? 'Match columns' : 'Source-to-target mapping'}
          </h2>
          <p>
            {guided
              ? 'Choose where each destination field comes from. A suggestion is only a hint until you confirm it.'
              : 'Map each destination field explicitly. Suggestions are not applied. Required fields and the business key must be mapped.'}
          </p>
        </div>
      </div>
      <p className="map-progress" aria-live="polite">
        {guided
          ? `Required fields matched: ${progress.requiredMapped} of ${progress.requiredTotal}. Optional fields matched: ${progress.optionalMapped}. Left out: ${progress.optionalAbsent}. Still open: ${progress.optionalOpen}. Ignored columns: ${progress.ignored}. Columns still undecided: ${progress.unmatched.length}.`
          : `required ${progress.requiredMapped}/${progress.requiredTotal} mapped · optional mapped ${progress.optionalMapped}, absent ${progress.optionalAbsent}, open ${progress.optionalOpen} · ignored ${progress.ignored} · unmatched ${progress.unmatched.length}`}
      </p>
      {props.reviewing ? (
        <p className="nm-footnote" role="status">Checking this mapping. Nothing is stored.</p>
      ) : null}
      {review.validation.errors.length > 0 && !draft.fields.every((field) => field.state === 'open') ? (
        <div className="nm-alert nm-alert-warning" role="status">
          <h3>{guided ? 'This match is not ready' : 'Mapping validation'}</h3>
          <ul className="map-errors">
            {review.validation.errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {review.validation.accepted ? (
        <div className="nm-alert nm-alert-success" role="status">
          <h3>{guided ? 'Column matching is confirmed' : 'Mapping accepted'}</h3>
          <p>
            {guided
              ? 'Check data can use this match. It does not import records.'
              : 'Source-readiness checks can use this mapping. The destination is not written yet.'}
          </p>
        </div>
      ) : null}
      <div className={guided ? 'map-cards' : 'map-pro'}>
        {guided ? (
          review.destinationFields.map((field) => (
            <FieldCard key={field.name} field={field} props={props} used={used} />
          ))
        ) : (
          <ProfessionalMapping props={props} used={used} />
        )}
      </div>
      <ColumnDecisions props={props} progressUnmatched={progress.unmatched} used={used} />
    </section>
  )
}

function FieldCard({
  field,
  props,
  used,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
  used: Set<string>
}) {
  const guide = fieldGuide(field.name)
  const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
  const state = draftField?.state ?? 'open'
  return (
    <article className="map-card">
      <header className="map-card-head">
        <div>
          <h3>{guide.label}</h3>
          <p>{guide.detail}</p>
        </div>
        <StatusMarks field={field} state={state} />
      </header>
      <FieldControls field={field} props={props} used={used} />
    </article>
  )
}

function ProfessionalMapping({
  props,
  used,
}: {
  props: MappingWorkspaceProps
  used: Set<string>
}) {
  const review = props.review
  if (!review) {
    return null
  }
  return (
    <>
      <div className="nm-scroll" tabIndex={0} role="region" aria-labelledby={`${props.baseId}-map-heading`}>
        <table className="nm-table map-table">
          <caption className="visually-hidden">Destination fields and mapping rules</caption>
          <thead>
            <tr>
              <th scope="col">Destination field</th>
              <th scope="col">State</th>
              <th scope="col">Constraint</th>
              <th scope="col">Source column</th>
              <th scope="col">Date format</th>
            </tr>
          </thead>
          <tbody>
            {review.destinationFields.map((field) => {
              const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
              return (
                <tr key={field.name}>
                  <th scope="row" className="mono">{field.name}</th>
                  <td><StatusMarks field={field} state={draftField?.state ?? 'open'} /></td>
                  <td>{constraintText(field)}</td>
                  <td>
                    <SourceSelect field={field} props={props} used={used} labelled={false} />
                    <p className="nm-footnote">
                      {columnExamples(props.columns, draftField?.sourceColumn ?? null).join(' · ') || 'No examples'}
                    </p>
                  </td>
                  <td>
                    {field.operation === 'calendar_date' ? (
                      <DateSelect field={field} props={props} labelled={false} />
                    ) : (
                      <span className="nm-empty">n/a</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <ul className="map-suggest-list">
        {review.suggestions.map((suggestion) => {
          const draftField = props.draft.fields.find((item) => item.destinationField === suggestion.destinationField)
          const confirmed = draftField?.state === 'mapped' && draftField.sourceColumn === suggestion.sourceColumn
          return (
            <li key={suggestion.destinationField}>
              <span className="mono">{suggestion.destinationField}</span>
              <span>{suggestion.reason}</span>
              {confirmed ? <span className="map-confirmed">Confirmed</span> : (
                <button
                  type="button"
                  className="button button--small button--subtle"
                  disabled={props.disabled}
                  onClick={() => props.onDraft(assignColumn(props.draft, suggestion.destinationField, suggestion.sourceColumn))}
                >
                  Use this suggestion
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {review.destinationFields.filter((field) => field.operation === 'map').map((field) => (
        <CodeReview key={field.name} field={field} props={props} />
      ))}
    </>
  )
}

function FieldControls({
  field,
  props,
  used,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
  used: Set<string>
}) {
  const review = props.review
  const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
  const suggestion = suggestionFor(review, field.name)
  const examples = columnExamples(props.columns, draftField?.sourceColumn ?? null)
  return (
    <div className="map-controls">
      <SourceSelect field={field} props={props} used={used} labelled />
      {examples.length > 0 ? (
        <p className="nm-footnote">Examples: {examples.join(' · ')}</p>
      ) : null}
      {suggestion ? (
        <div className="map-suggest">
          <p>{suggestion.reason}</p>
          {draftField?.state === 'mapped' && draftField.sourceColumn === suggestion.sourceColumn ? (
            <p className="map-confirmed">Suggestion confirmed.</p>
          ) : (
            <button
              type="button"
              className="button button--small button--subtle"
              disabled={props.disabled}
              onClick={() => props.onDraft(assignColumn(props.draft, field.name, suggestion.sourceColumn))}
            >
              Use this suggestion
            </button>
          )}
        </div>
      ) : null}
      {field.operation === 'calendar_date' ? (
        <DateSelect field={field} props={props} labelled />
      ) : null}
      {field.operation === 'map' ? <CodeReview field={field} props={props} /> : null}
    </div>
  )
}

function SourceSelect({
  field,
  props,
  used,
  labelled,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
  used: Set<string>
  labelled: boolean
}) {
  const review = props.review
  const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
  const guided = props.mode === 'guided'
  if (!review || !draftField) {
    return null
  }
  const optional = !field.required && !field.businessKey
  const value = draftField.state === 'absent'
    ? '__absent__'
    : draftField.state === 'mapped' && draftField.sourceColumn
      ? draftField.sourceColumn
      : ''
  const id = `${props.baseId}-source-${field.name}`
  return (
    <div className="nm-field">
      {labelled ? (
        <label htmlFor={id}>{guided ? 'Source column' : `Source for ${field.name}`}</label>
      ) : (
        <label className="visually-hidden" htmlFor={id}>{`Source column for ${field.name}`}</label>
      )}
      <select
        id={id}
        value={value}
        disabled={props.disabled}
        onChange={(event) => {
          const next = event.target.value
          if (next === '') {
            props.onDraft(clearField(props.draft, field.name))
          } else if (next === '__absent__') {
            props.onDraft(markAbsent(props.draft, field.name))
          } else {
            props.onDraft(assignColumn(props.draft, field.name, next))
          }
        }}
      >
        <option value="">{guided ? 'Choose a column' : 'Unmapped'}</option>
        {optional ? (
          <option value="__absent__">{guided ? 'Not in this file' : 'Explicitly absent'}</option>
        ) : null}
        {review.headers.map((header) => {
          const taken = used.has(header) && draftField.sourceColumn !== header
          const ignored = props.draft.ignoredColumns.includes(header)
          if (taken || ignored) {
            return null
          }
          return (
            <option key={header} value={header}>{headerText(review, header)}</option>
          )
        })}
      </select>
    </div>
  )
}

function DateSelect({
  field,
  props,
  labelled,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
  labelled: boolean
}) {
  const review = props.review
  const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
  if (!review || !draftField || draftField.state !== 'mapped') {
    return labelled ? (
      <p className="nm-footnote">Choose a source column before the date format.</p>
    ) : (
      <span className="nm-empty">Choose a column</span>
    )
  }
  const id = `${props.baseId}-date-${field.name}`
  return (
    <div className="nm-field">
      <label className={labelled ? undefined : 'visually-hidden'} htmlFor={id}>
        {props.mode === 'guided' ? 'Date format in the file' : `Date format for ${field.name}`}
      </label>
      <select
        id={id}
        value={draftField.dateFormat ?? ''}
        disabled={props.disabled}
        onChange={(event) => props.onDraft(setDateFormat(
          props.draft,
          field.name,
          event.target.value === '' ? null : event.target.value,
        ))}
      >
        <option value="">{props.mode === 'guided' ? 'Choose a format' : 'Format required'}</option>
        {review.dateFormats.map((format) => (
          <option key={format} value={format}>{format}</option>
        ))}
      </select>
    </div>
  )
}

function CodeReview({
  field,
  props,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
}) {
  const review = props.review
  const draftField = props.draft.fields.find((item) => item.destinationField === field.name)
  if (!review || !draftField || draftField.state !== 'mapped' || !draftField.sourceColumn) {
    return null
  }
  const inventory = review.codeValues.find((item) => item.sourceColumn === draftField.sourceColumn)
  const allowed = field.allowedValues ?? []
  const guided = props.mode === 'guided'
  const known = new Set(inventory?.values ?? [])
  const extra = draftField.codeValues.filter((item) => !known.has(item.sourceValue))
  const rows = [...(inventory?.values ?? []), ...extra.map((item) => item.sourceValue)]
  return (
    <fieldset className="map-codes" disabled={props.disabled}>
      <legend>{guided ? `Review codes for ${fieldGuide(field.name).label}` : `Reviewed code mapping for ${field.name}`}</legend>
      <p className="nm-footnote">
        {guided
          ? 'A code you leave unmapped is rejected later. It is not replaced.'
          : 'Unlisted source codes fail TRN-MAP-01. The profile synonym table is not applied.'}
      </p>
      {inventory?.truncated ? (
        <p className="nm-footnote">
          {`Showing ${inventory.values.length} of ${inventory.distinctCount} distinct values. Add any other code you want to accept.`}
        </p>
      ) : null}
      {rows.length === 0 ? (
        <p className="nm-footnote">This column has no non-empty values in the file.</p>
      ) : (
        <ul className="map-code-list">
          {rows.map((sourceValue) => {
            const selected = draftField.codeValues.find((item) => item.sourceValue === sourceValue)
            const id = `${props.baseId}-code-${field.name}-${sourceValue}`
            return (
              <li key={sourceValue}>
                <label htmlFor={id} className="mono">{sourceValue}</label>
                <select
                  id={id}
                  value={selected?.destinationValue ?? ''}
                  onChange={(event) => props.onDraft(setCodeValue(
                    props.draft,
                    field.name,
                    sourceValue,
                    event.target.value === '' ? null : event.target.value,
                  ))}
                >
                  <option value="">{guided ? 'Do not map' : 'Unmapped'}</option>
                  {allowed.map((value) => (
                    <option key={value} value={value}>{value}</option>
                  ))}
                </select>
              </li>
            )
          })}
        </ul>
      )}
      <AddCode field={field} props={props} />
      <label className="map-review-check">
        <input
          type="checkbox"
          checked={draftField.codesReviewed}
          onChange={(event) => props.onDraft(setCodesReviewed(props.draft, field.name, event.target.checked))}
        />
        <span>
          {guided
            ? 'I have reviewed these codes.'
            : 'Code review confirmed for this field.'}
        </span>
      </label>
    </fieldset>
  )
}

function AddCode({
  field,
  props,
}: {
  field: MappingDestinationField
  props: MappingWorkspaceProps
}) {
  const allowed = field.allowedValues ?? []
  const id = `${props.baseId}-add-code-${field.name}`
  return (
    <div className="map-add-code">
      <label htmlFor={id}>{props.mode === 'guided' ? 'Add a code' : 'Additional source code'}</label>
      <input id={id} type="text" name={`${field.name}-extra-code`} autoComplete="off" />
      <label className="visually-hidden" htmlFor={`${id}-target`}>Destination value</label>
      <select id={`${id}-target`} defaultValue="">
        <option value="">Choose a stored value</option>
        {allowed.map((value) => (
          <option key={value} value={value}>{value}</option>
        ))}
      </select>
      <button
        type="button"
        className="button button--small button--subtle"
        onClick={(event) => {
          const form = event.currentTarget.parentElement
          const input = form?.querySelector('input')
          const select = form?.querySelector('select')
          const sourceValue = input?.value.trim() ?? ''
          const destinationValue = select?.value ?? ''
          if (!sourceValue || !destinationValue) {
            return
          }
          props.onDraft(setCodeValue(props.draft, field.name, sourceValue, destinationValue))
          if (input) {
            input.value = ''
          }
          if (select) {
            select.value = ''
          }
        }}
      >
        Add code
      </button>
    </div>
  )
}

function ColumnDecisions({
  props,
  progressUnmatched,
  used,
}: {
  props: MappingWorkspaceProps
  progressUnmatched: string[]
  used: Set<string>
}) {
  const review = props.review
  if (!review) {
    return null
  }
  const guided = props.mode === 'guided'
  return (
    <div className="map-columns">
      <h3>{guided ? 'Source columns' : 'Source column disposition'}</h3>
      <p className="nm-footnote">
        {guided
          ? 'Every column is matched or ignored. Ignoring a column leaves it out of the destination. It does not delete it from the file.'
          : 'Each source column is mapped once or explicitly ignored. Ignored values stay in the stored source record.'}
      </p>
      {progressUnmatched.length > 0 ? (
        <button
          type="button"
          className="button button--small button--subtle"
          disabled={props.disabled}
          onClick={() => props.onDraft(ignoreUnmatched(props.draft, review.headers))}
        >
          {guided ? 'Ignore columns that are not matched' : 'Ignore unmatched columns'}
        </button>
      ) : null}
      <ul className="map-column-list">
        {review.headers.map((header) => {
          const mappedTo = props.draft.fields.find(
            (field) => field.state === 'mapped' && field.sourceColumn === header,
          )
          const ignored = props.draft.ignoredColumns.includes(header)
          const state = mappedTo ? 'mapped' : ignored ? 'ignored' : 'unmapped'
          return (
            <li key={header}>
              <span className="mono">{headerText(review, header)}</span>
              <span className={`map-badge map-badge-${state}`}>
                {state === 'mapped'
                  ? (guided ? `Matched to ${fieldGuide(mappedTo?.destinationField ?? '').label}` : `mapped to ${mappedTo?.destinationField}`)
                  : state === 'ignored'
                    ? (guided ? 'Ignored' : 'ignored')
                    : (guided ? 'Not matched' : 'unmapped')}
              </span>
              {state === 'unmapped' ? (
                <button
                  type="button"
                  className="button button--small button--subtle"
                  disabled={props.disabled || used.has(header)}
                  onClick={() => props.onDraft(ignoreColumn(props.draft, header))}
                >
                  {guided ? 'Ignore' : 'Ignore column'}
                </button>
              ) : null}
              {state === 'ignored' ? (
                <button
                  type="button"
                  className="button button--small button--subtle"
                  disabled={props.disabled}
                  onClick={() => props.onDraft(restoreColumn(props.draft, header))}
                >
                  {guided ? 'Use this column' : 'Stop ignoring'}
                </button>
              ) : null}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function StatusMarks({
  field,
  state,
}: {
  field: MappingDestinationField
  state: string
}) {
  return (
    <p className="map-marks">
      {field.businessKey ? <span className="map-badge map-badge-key">Business key</span> : null}
      <span className={field.required ? 'map-badge map-badge-required' : 'map-badge map-badge-optional'}>
        {field.required ? 'Required' : 'Optional'}
      </span>
      <span className={`map-badge map-badge-${state === 'mapped' ? 'mapped' : state === 'absent' ? 'absent' : 'unmapped'}`}>
        {state === 'mapped' ? 'Mapped' : state === 'absent' ? 'Absent' : 'Unmapped'}
      </span>
    </p>
  )
}

export default MappingWorkspace
