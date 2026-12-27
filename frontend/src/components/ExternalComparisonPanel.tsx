import { useId } from 'react'

import FileSelectField from './FileSelectField'
import Collapsible from './Collapsible'
import { formatNumber, formatTimestamp } from '../display'
import { DATE_FORMATS, visibleSuggestions } from '../presentation/externalDraft'
import type { PresentationMode } from '../presentation/mode'
import type { useExternalComparison } from '../hooks/useExternalComparison'
import {
  FINDING_LABELS,
  VERIFICATION_STATUS_LABELS,
} from '../types'
import type {
  ExternalComparisonAttempt,
  MigrationIssue,
  Run,
  TargetProfile,
  VerificationMetrics,
  View,
} from '../types'

type ExternalState = ReturnType<typeof useExternalComparison>

interface ExternalComparisonPanelProps {
  mode: PresentationMode
  run: Run
  profile: TargetProfile | null
  issues: MigrationIssue[]
  onNavigate: (view: View) => void
  state: ExternalState
}

function ExternalComparisonPanel({
  mode,
  run,
  profile,
  issues,
  onNavigate,
  state,
}: ExternalComparisonPanelProps) {
  const baseId = useId()
  const guided = mode === 'guided'
  const eligible = run.status === 'migrated'
    && run.verificationMode === 'independent'
    && profile !== null
    && profile.id === run.profileId
    && profile.version === run.profileVersion
  const headers = state.preview?.headers ?? []
  const mapped = new Set(
    state.draft.fields
      .filter((field) => !field.absent && field.sourceColumn !== '')
      .map((field) => field.sourceColumn),
  )
  const currentIssues = issues.filter(
    (issue) => issue.phase === 'external-comparison' && issue.current,
  )
  const canCompare = state.review?.accepted === true && state.busy === null
  const dateFormats = state.review?.dateFormats.length
    ? state.review.dateFormats
    : [...DATE_FORMATS]

  return (
    <section className="results-panel external-comparison" aria-labelledby={`${baseId}-title`}>
      <div>
        <h2 id={`${baseId}-title`}>{guided ? 'Compare an exported file' : 'External comparison'}</h2>
        <p>
          {guided
            ? 'The database check reads the records this rehearsal loaded and compares them with the expectation saved when the migration finished. An external comparison uses a CSV you provide and compares that file with the same expectation. It does not change the loaded records, the migration counts, or the saved expectation.'
            : 'Internal verification reads the pre-provisioned destination table. External comparison reads only the CSV you supply. Its comparison source is external-csv. Neither path writes destination rows, migration counts, or the expectation snapshot, and the two results stay in separate records.'}
        </p>
      </div>

      <AttemptStatus
        guided={guided}
        latest={run.externalComparison.latestAttempt}
        completed={run.externalComparison.lastCompleted}
      />

      {run.externalComparison.lastCompleted || currentIssues.length > 0 ? (
        <Discrepancies
          guided={guided}
          issues={currentIssues}
          onOpen={() => onNavigate({ name: 'issues', runId: run.id, phase: 'external-comparison' })}
        />
      ) : null}

      {downloadReady(run, currentIssues.length) ? (
        <div className="external-actions">
          <button
            type="button"
            className="button"
            disabled={state.busy !== null}
            onClick={() => { void state.exportFindings() }}
          >
            {state.busy === 'export' ? 'Preparing the export…' : 'Export external findings'}
          </button>
        </div>
      ) : null}

      {eligible && profile ? (
        <>
          <ol className="external-steps">
            <li>Choose the exported CSV.</li>
            <li>Preview the file.</li>
            <li>Map the business key and every destination field, including dates and nulls.</li>
            <li>Review the mapping, then compare.</li>
          </ol>

          <FileSelectField
            id={`${baseId}-file`}
            label={guided ? 'Exported file' : 'Target export CSV'}
            hint="CSV only. The file is compared as stored. Values are not trimmed or repaired."
            fileName={state.file?.name ?? null}
            disabled={state.busy !== null}
            onSelect={state.selectFile}
          />

          <div className="external-actions">
            <button
              type="button"
              className="button button--primary"
              disabled={state.file === null || state.busy !== null}
              onClick={() => { void state.previewFile() }}
            >
              {state.busy === 'preview' ? 'Reading the file…' : 'Preview file'}
            </button>
          </div>

          {state.preview ? (
            <PreviewTable preview={state.preview} />
          ) : null}

          {state.preview && profile ? (
            <MappingForm
              baseId={baseId}
              guided={guided}
              profile={profile}
              headers={headers}
              dateFormats={dateFormats}
              state={state}
              mapped={mapped}
            />
          ) : null}

          {state.preview ? (
            <div className="external-actions">
              <button
                type="button"
                className="button"
                disabled={state.busy !== null}
                onClick={() => { void state.reviewMapping() }}
              >
                {state.busy === 'review' ? 'Checking the mapping…' : 'Review mapping'}
              </button>
              <button
                type="button"
                className="button button--primary"
                disabled={!canCompare}
                onClick={() => { void state.compareFile() }}
              >
                {state.busy === 'compare' ? 'Comparing…' : 'Compare with the expectation'}
              </button>
            </div>
          ) : null}

          {state.review ? (
            <ReviewResult
              guided={guided}
              review={state.review}
              fields={state.draft.fields}
              apply={state.applySuggestion}
            />
          ) : null}
        </>
      ) : (
        <p>
          {run.verificationMode === 'demonstration'
            ? 'This run uses a stored demonstration result. External comparison is available after an independent migration has loaded records.'
            : run.status !== 'migrated'
              ? `Export a file after the migration has loaded records. This run is ${run.status}.`
              : 'The destination contract for this run is not available, so the export cannot be mapped.'}
        </p>
      )}

      {state.error ? (
        <div className="alert" role="alert">
          <p>{state.error}</p>
        </div>
      ) : null}
      {state.notice ? <p role="status">{state.notice}</p> : null}

      <p>
        Each comparison is also recorded in the audit history on this page. A failed comparison keeps the last completed result.
      </p>
    </section>
  )
}

function downloadReady(run: Run, currentCount: number): boolean {
  return currentCount > 0
    || run.externalComparison.attempts.length > 0
    || run.externalComparison.lastCompleted !== null
}

function AttemptStatus({
  guided,
  latest,
  completed,
}: {
  guided: boolean
  latest: ExternalComparisonAttempt | null
  completed: ExternalComparisonAttempt | null
}) {
  if (!latest && !completed) {
    return <p>No exported file has been compared for this run.</p>
  }
  const latestCompleted = latest !== null
    && completed !== null
    && latest.attemptedAt === completed.attemptedAt
    && latest.contentHash === completed.contentHash
    && latest.mappingHash === completed.mappingHash
    && latest.outcome !== 'verification-failed'
  return (
    <div className="external-attempts">
      {latest ? (
        <AttemptBlock
          guided={guided}
          title={latestCompleted ? 'Latest attempt, and the last completed comparison' : 'Latest attempt'}
          attempt={latest}
        />
      ) : null}
      {completed && !latestCompleted ? (
        <AttemptBlock
          guided={guided}
          title="Last successfully completed comparison"
          attempt={completed}
        />
      ) : null}
      {latest?.outcome === 'verification-failed' && !completed ? (
        <p>There is no successfully completed external comparison yet. The failed attempt did not replace a completed result.</p>
      ) : null}
    </div>
  )
}

function AttemptBlock({
  guided,
  title,
  attempt,
}: {
  guided: boolean
  title: string
  attempt: ExternalComparisonAttempt
}) {
  const provenance = (
    <>
      <dl className="definition-grid">
        <div className="definition-grid__row"><dt>When</dt><dd>{formatTimestamp(attempt.attemptedAt)} UTC</dd></div>
        <div className="definition-grid__row"><dt>Outcome</dt><dd>{VERIFICATION_STATUS_LABELS[attempt.outcome]}</dd></div>
        <div className="definition-grid__row"><dt>File</dt><dd>{attempt.fileName} · {formatNumber(attempt.byteSize)} bytes</dd></div>
        <div className="definition-grid__row"><dt>Comparison source</dt><dd><code>{attempt.comparisonSource}</code></dd></div>
        <div className="definition-grid__row"><dt>Content hash</dt><dd><code className="external-hash">{attempt.contentHash}</code></dd></div>
        <div className="definition-grid__row"><dt>Mapping hash</dt><dd><code className="external-hash">{attempt.mappingHash}</code></dd></div>
        <div className="definition-grid__row">
          <dt>Expectation hash</dt>
          <dd><code className="external-hash">{attempt.snapshotContentHash ?? 'Not available'}</code></dd>
        </div>
        <div className="definition-grid__row"><dt>Contract</dt><dd><code>{attempt.profileId}</code> {attempt.profileVersion}</dd></div>
        <div className="definition-grid__row"><dt>Business key</dt><dd><code>{attempt.keyField}</code></dd></div>
        <div className="definition-grid__row">
          <dt>Empty cell</dt>
          <dd>{attempt.representation.emptyIsNull ? 'Read as null' : 'Kept as an empty value'}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Null token</dt>
          <dd>{attempt.representation.nullToken === null ? 'None' : <code>{attempt.representation.nullToken}</code>}</dd>
        </div>
      </dl>
      <ul className="map-column-list">
        {attempt.representation.fields.map((field) => (
          <li key={field.destinationField}>
            <code>{field.destinationField}</code>
            <span>
              {field.absent
                ? 'Not in this file'
                : `${field.sourceColumn}${field.dateFormat ? ` · ${field.dateFormat}` : ''}`}
            </span>
          </li>
        ))}
        {attempt.representation.ignoredColumns.map((column) => (
          <li key={column}><code>{column}</code><span>Ignored</span></li>
        ))}
      </ul>
    </>
  )
  return (
    <article className="external-attempt">
      <h3>{title}</h3>
      <p>{VERIFICATION_STATUS_LABELS[attempt.outcome]}. {attempt.summary}</p>
      {guided ? null : (
        <p>
          <code>{attempt.comparisonSource}</code>
          {' · '}
          {attempt.fileName}
          {' · content '}
          <code>{attempt.contentHash.slice(0, 12)}</code>
          {' · mapping '}
          <code>{attempt.mappingHash.slice(0, 12)}</code>
        </p>
      )}
      {attempt.metrics ? <MetricList metrics={attempt.metrics} /> : <p>This attempt did not publish comparison counts.</p>}
      <Collapsible
        title={guided ? 'File identity and rules' : 'Provenance and representation'}
        summary={guided ? 'Hashes, mapping, and null handling' : 'Full hashes, field rules, and null handling'}
      >
        {provenance}
      </Collapsible>
    </article>
  )
}

function MetricList({ metrics }: { metrics: VerificationMetrics }) {
  const rows = [
    ['Expected', metrics.expectedRecords],
    ['Found in the file', metrics.targetRecordsFound],
    ['Matching', metrics.matching],
    ['Missing', metrics.missing],
    ['Changed', metrics.changed],
    ['Unexpected', metrics.unexpected],
  ] as const
  return (
    <dl className="external-metrics">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{formatNumber(value)}</dd>
        </div>
      ))}
    </dl>
  )
}

function PreviewTable({ preview }: { preview: NonNullable<ExternalState['preview']> }) {
  return (
    <Collapsible
      title="File preview"
      summary={`${formatNumber(preview.recordCount)} records, ${formatNumber(preview.byteSize)} bytes`}
    >
      <p>
        Column names stay as parsed, including spaces. This preview does not map or compare them.
      </p>
      <div className="nm-scroll" tabIndex={0} role="region" aria-label="Export preview">
        <table className="nm-table">
          <thead>
            <tr>
              <th scope="col">Column</th>
              <th scope="col">Original header</th>
              <th scope="col">Examples</th>
            </tr>
          </thead>
          <tbody>
            {preview.columns.map((column) => (
              <tr key={column.columnIndex}>
                <td><code>{column.name}</code></td>
                <td><code>{column.originalName}</code></td>
                <td>{column.examples.join(', ') || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Collapsible>
  )
}

function MappingForm({
  baseId,
  guided,
  profile,
  headers,
  dateFormats,
  state,
  mapped,
}: {
  baseId: string
  guided: boolean
  profile: TargetProfile
  headers: string[]
  dateFormats: string[]
  state: ExternalState
  mapped: Set<string>
}) {
  const unassigned = headers.filter((name) => !mapped.has(name))
  return (
    <div>
      <h3>{guided ? 'Tell us what each column means' : 'Export mapping'}</h3>
      <p>
        Map the business key and every destination field yourself. A suggested name is not applied until you choose it.
        A date that does not match the format fails the comparison. It is not rewritten. Spaces are kept.
      </p>
      <fieldset className="external-choice">
        <legend>Empty cells</legend>
        <label>
          <input
            type="radio"
            name={`${baseId}-empty`}
            checked={state.draft.emptyCell === 'null'}
            onChange={() => state.setEmptyCell('null')}
          />
          {' '}An empty cell is null
        </label>
        <label>
          <input
            type="radio"
            name={`${baseId}-empty`}
            checked={state.draft.emptyCell === 'empty'}
            onChange={() => state.setEmptyCell('empty')}
          />
          {' '}An empty cell is an empty value
        </label>
      </fieldset>
      <fieldset className="external-choice">
        <legend>Null token</legend>
        <label>
          <input
            type="radio"
            name={`${baseId}-token`}
            checked={state.draft.tokenChoice === 'none'}
            onChange={() => state.setTokenChoice('none')}
          />
          {' '}No text means null
        </label>
        <label>
          <input
            type="radio"
            name={`${baseId}-token`}
            checked={state.draft.tokenChoice === 'exact'}
            onChange={() => state.setTokenChoice('exact')}
          />
          {' '}This exact text means null
        </label>
        {state.draft.tokenChoice === 'exact' ? (
          <label className="nm-field">
            <span id={`${baseId}-token-label`}>Exact null text</span>
            <input
              aria-labelledby={`${baseId}-token-label`}
              value={state.draft.nullToken}
              onChange={(event) => state.setNullToken(event.target.value)}
            />
          </label>
        ) : null}
      </fieldset>
      <div className="nm-scroll" tabIndex={0} role="region" aria-label="Field mapping">
        <table className="nm-table map-table">
          <caption className="visually-hidden">Destination fields and export columns</caption>
          <thead>
            <tr>
              <th scope="col">Destination field</th>
              <th scope="col">Export column</th>
              <th scope="col">Date format</th>
              <th scope="col">Absent</th>
            </tr>
          </thead>
          <tbody>
            {profile.targetFields.map((contract) => {
              const field = state.draft.fields.find((item) => item.destinationField === contract.name)
              const required = contract.required || contract.name === profile.keyField
              const date = contract.typeName === 'date'
              const columnId = `${baseId}-column-${contract.name}`
              const dateId = `${baseId}-date-${contract.name}`
              return (
                <tr key={contract.name}>
                  <th scope="row">
                    <code>{contract.name}</code>
                    {contract.name === profile.keyField ? ' · business key' : required ? ' · required' : ' · optional'}
                  </th>
                  <td>
                    <div className="nm-field">
                      <label className="visually-hidden" htmlFor={columnId}>
                        {`Export column for ${contract.name}`}
                      </label>
                      <select
                        id={columnId}
                        value={field?.sourceColumn ?? ''}
                        disabled={field?.absent === true}
                        onChange={(event) => state.setSourceColumn(contract.name, event.target.value)}
                      >
                        <option value="">{guided ? 'Choose a column' : 'Unmapped'}</option>
                        {headers.map((header) => {
                          const taken = mapped.has(header) && field?.sourceColumn !== header
                          const ignored = state.draft.ignored.includes(header)
                          if (taken || ignored) {
                            return null
                          }
                          return <option key={header} value={header}>{header}</option>
                        })}
                      </select>
                    </div>
                  </td>
                  <td>
                    {date ? (
                      <div className="nm-field">
                        <label className="visually-hidden" htmlFor={dateId}>
                          {`Date format for ${contract.name}`}
                        </label>
                        <select
                          id={dateId}
                          value={field?.dateFormat ?? ''}
                          disabled={field?.absent === true}
                          onChange={(event) => state.setDateFormat(contract.name, event.target.value)}
                        >
                          <option value="">Choose a format</option>
                          {dateFormats.map((format) => (
                            <option key={format} value={format}>{format}</option>
                          ))}
                        </select>
                      </div>
                    ) : <span className="nm-empty">n/a</span>}
                  </td>
                  <td>
                    {required ? 'Must be mapped' : (
                      <label className="map-review-check">
                        <input
                          type="checkbox"
                          checked={field?.absent === true}
                          aria-label={`Not in this file: ${contract.name}`}
                          onChange={(event) => state.setAbsent(contract.name, event.target.checked)}
                        />
                        <span>Not in this file</span>
                      </label>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <fieldset className="external-choice">
        <legend>Columns that are not mapped</legend>
        {unassigned.length === 0 ? <p>Every column is mapped.</p> : unassigned.map((column) => (
          <label key={column} className="map-review-check">
            <input
              type="checkbox"
              checked={state.draft.ignored.includes(column)}
              onChange={(event) => state.toggleIgnored(column, event.target.checked)}
            />
            <span>Ignore <code>{column}</code></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

function ReviewResult({
  guided,
  review,
  fields,
  apply,
}: {
  guided: boolean
  review: NonNullable<ExternalState['review']>
  fields: ExternalState['draft']['fields']
  apply: (destinationField: string, sourceColumn: string) => void
}) {
  const suggestions = visibleSuggestions(review.suggestions, fields)
  return (
    <div>
      <h3>{review.accepted ? 'Mapping accepted' : 'Mapping needs changes'}</h3>
      {review.accepted ? (
        guided ? (
          <p>
            The mapping matches this file and this destination. You can compare it. Changing the file or the mapping requires another review.
          </p>
        ) : (
          <>
            <p>Accepted for <code>{review.profileId}</code> {review.profileVersion}.</p>
            <dl className="definition-grid">
              <div className="definition-grid__row">
                <dt>Mapping hash</dt>
                <dd><code className="external-hash">{review.mappingHash ?? 'Not available'}</code></dd>
              </div>
              <div className="definition-grid__row">
                <dt>Content hash</dt>
                <dd><code className="external-hash">{review.contentHash}</code></dd>
              </div>
            </dl>
          </>
        )
      ) : (
        <ul>
          {review.errors.map((item) => <li key={item}>{item}</li>)}
        </ul>
      )}
      {suggestions.length > 0 ? (
        <>
          <h3>Name suggestions</h3>
          <p>These are not applied until you choose one. A field that already has a column is not listed again.</p>
          <ul className="map-suggest-list">
            {suggestions.map((item) => (
              <li key={`${item.destinationField}-${item.sourceColumn}`}>
                <code>{item.destinationField}</code>
                <span>{item.reason}</span>
                <button
                  type="button"
                  className="button button--small button--subtle"
                  onClick={() => apply(item.destinationField, item.sourceColumn)}
                >
                  Use this column
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </div>
  )
}

function Discrepancies({
  guided,
  issues,
  onOpen,
}: {
  guided: boolean
  issues: MigrationIssue[]
  onOpen: () => void
}) {
  return (
    <div>
      <h3>{guided ? 'Differences in the exported file' : 'Current external discrepancies'}</h3>
      {issues.length === 0 ? (
        <p>No current external discrepancies are stored.</p>
      ) : (
        <>
          <p>{formatNumber(issues.length)} current differences. Earlier findings stay in the review history.</p>
          <div className="external-table-scroll external-discrepancies" tabIndex={0} role="region" aria-label="External discrepancies">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Record</th>
                  <th scope="col">Finding</th>
                  <th scope="col">Field</th>
                  <th scope="col">Expected</th>
                  <th scope="col">Found in the file</th>
                </tr>
              </thead>
              <tbody>
                {issues.map((issue) => issue.phase === 'external-comparison' ? (
                  <tr key={issue.id}>
                    <td><code>{issue.recordKey}</code></td>
                    <td>{FINDING_LABELS[issue.finding]}</td>
                    <td><code>{issue.field}</code></td>
                    <td>{issue.expectedValue}</td>
                    <td>{issue.foundValue}</td>
                  </tr>
                ) : null)}
              </tbody>
            </table>
          </div>
          <button type="button" className="button button--small" onClick={onOpen}>
            {guided ? 'Review these differences' : 'Open in the exception explorer'}
          </button>
        </>
      )}
    </div>
  )
}

export default ExternalComparisonPanel
