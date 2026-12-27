import { fieldGuide } from '../presentation/mappingDraft'
import type { ConfigurationRevision, FieldDifference } from '../types'
import type { NewRunScreenProps } from './newRunShared'

const ASPECT_LABELS: Record<string, string> = {
  source_column: 'source column',
  absent: 'absent',
  date_format: 'date format',
  codes_reviewed: 'codes reviewed',
  code_values: 'code mapping',
  destination_field: 'destination field',
}

function differenceLines(revision: ConfigurationRevision, guided: boolean): string[] {
  const diff = revision.differenceFromPrevious
  if (!diff.previousRevisionId) {
    const copied = revision.copiedFromRevisionId
    if (copied) {
      return [guided
        ? `This is a copy of saved version ${copied}.`
        : `Copied from ${copied}.`]
    }
    return [guided ? 'This is the first saved version.' : 'First revision.']
  }
  const lines: string[] = []
  if (diff.nameChanged) {
    lines.push(guided ? 'The name changed.' : 'Name changed.')
  }
  if (diff.headersAdded.length > 0) {
    lines.push(`Source columns added: ${diff.headersAdded.join(', ')}.`)
  }
  if (diff.headersRemoved.length > 0) {
    lines.push(`Source columns removed: ${diff.headersRemoved.join(', ')}.`)
  }
  if (diff.headerOrderChanged) {
    lines.push(guided ? 'The column order changed.' : 'Header order changed.')
  }
  if (diff.originalHeadersChanged) {
    lines.push(guided
      ? 'The original header text changed.'
      : 'Original header text changed.')
  }
  if (diff.ignoredAdded.length > 0) {
    lines.push(`Newly ignored: ${diff.ignoredAdded.join(', ')}.`)
  }
  if (diff.ignoredRemoved.length > 0) {
    lines.push(`No longer ignored: ${diff.ignoredRemoved.join(', ')}.`)
  }
  for (const change of diff.fieldChanges) {
    lines.push(fieldChangeText(change, guided))
  }
  if (lines.length === 0) {
    lines.push(guided
      ? 'This version matches the previous one.'
      : 'No content difference from the previous revision.')
  }
  return lines
}

function fieldChangeText(change: FieldDifference, guided: boolean): string {
  const field = guided ? fieldGuide(change.destinationField).label : change.destinationField
  const aspect = ASPECT_LABELS[change.aspect] ?? change.aspect
  return `${field}, ${aspect}: ${change.previous} → ${change.current}`
}

function ConfigurationPanel({ screen }: { screen: NewRunScreenProps }) {
  const guided = screen.mode === 'guided'
  const detail = screen.configurationDetail
  const selected = detail?.revisions.find((item) => item.id === screen.selectedRevisionId) ?? null
  const latest = detail && detail.revisions.length > 0
    ? detail.revisions[detail.revisions.length - 1]
    : null
  const busy = screen.savingConfiguration || screen.submitting
  const compatibility = screen.compatibility

  return (
    <section className="cfg-panel" aria-labelledby={`${screen.baseId}-cfg-heading`}>
      <div className="step-heading">
        <span>3</span>
        <div>
          <h2 id={`${screen.baseId}-cfg-heading`}>
            {guided ? 'Saved matches' : 'Migration configurations'}
          </h2>
          <p>
            {guided
              ? 'Save this column match, or reuse one you already saved. A saved match is used only after you confirm it for this file.'
              : 'Save a named revision, duplicate it, or confirm one revision for this source file. Stored revisions do not change.'}
          </p>
        </div>
      </div>

      {screen.configurationError ? (
        <div className="nm-alert nm-alert-danger" role="alert">
          <h3>{guided ? 'Saved matches could not be updated' : 'Configuration request failed'}</h3>
          <p>{screen.configurationError}</p>
        </div>
      ) : null}
      {screen.configurationNotice ? (
        <p className="nm-footnote" role="status">{screen.configurationNotice}</p>
      ) : null}

      <div className="nm-field">
        <label htmlFor={`${screen.baseId}-cfg-name`}>
          {guided ? 'Name this match' : 'Configuration name'}
        </label>
        <input
          id={`${screen.baseId}-cfg-name`}
          value={screen.configurationName}
          disabled={busy}
          maxLength={120}
          placeholder={guided ? 'For example: Clinic roster' : 'Clinic roster'}
          onChange={(event) => screen.onConfigurationName(event.target.value)}
        />
      </div>

      <div className="cfg-actions">
        <button
          type="button"
          className="button button--primary"
          disabled={!screen.canSaveConfiguration || busy}
          onClick={() => screen.onSaveConfiguration('create')}
        >
          {screen.savingConfiguration
            ? (guided ? 'Saving…' : 'Saving…')
            : (guided ? 'Save this match' : 'Save configuration')}
        </button>
        <button
          type="button"
          className="button"
          disabled={!screen.canReviseConfiguration || busy}
          onClick={() => screen.onSaveConfiguration('revise')}
        >
          {guided ? 'Save a new version' : 'Save as new revision'}
        </button>
        <button
          type="button"
          className="button"
          disabled={!screen.selectedConfigurationId || busy}
          onClick={() => screen.onSaveConfiguration('duplicate')}
        >
          {guided ? 'Make a copy' : 'Duplicate configuration'}
        </button>
      </div>

      <div className="nm-field">
        <label htmlFor={`${screen.baseId}-cfg-select`}>
          {guided ? 'Use a saved match' : 'Saved configuration'}
        </label>
        <select
          id={`${screen.baseId}-cfg-select`}
          value={screen.selectedConfigurationId ?? ''}
          disabled={busy || screen.configurations === null}
          onChange={(event) => screen.onSelectConfiguration(event.target.value || null)}
        >
          <option value="">{guided ? 'None' : 'None selected'}</option>
          {(screen.configurations ?? []).map((item) => (
            <option key={item.id} value={item.id}>
              {guided
                ? `${item.name} (version ${item.latestRevisionNumber})`
                : `${item.name} · ${item.id} · rev ${item.latestRevisionNumber}`}
            </option>
          ))}
        </select>
      </div>
      {screen.configurations === null ? (
        <p className="nm-footnote" role="status">
          {guided ? 'Loading saved matches.' : 'Loading configurations.'}
        </p>
      ) : null}
      {screen.configurations?.length === 0 ? (
        <p className="nm-footnote">
          {guided ? 'No saved matches yet.' : 'No configurations are stored.'}
        </p>
      ) : null}

      {selected && latest ? (
        <div className="cfg-selected">
          <p>
            {guided
              ? `Version ${selected.revisionNumber} of ${detail?.revisions.length}. ${selected.revisionNumber === latest.revisionNumber ? 'This is the newest version.' : `The newest is version ${latest.revisionNumber}.`}`
              : `${selected.id} · revision ${selected.revisionNumber} · ${selected.profileId} ${selected.profileVersion}`}
          </p>
          {selected.revisionNumber !== latest.revisionNumber ? (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => screen.onSelectRevision(latest.id)}
            >
              {guided ? 'Use the newest version' : 'Select latest revision'}
            </button>
          ) : null}
          {guided ? (
            <details className="cfg-tech">
              <summary>Technical details</summary>
              <p>
                Content hash <code>{selected.contentHash}</code>
              </p>
              <DifferenceList revision={selected} guided />
            </details>
          ) : (
            <>
              <p className="cfg-hash">
                Content hash <code>{selected.contentHash}</code>
              </p>
              <DifferenceList revision={selected} guided={false} />
              <div className="cfg-history" tabIndex={0} role="region" aria-label="Revision history. This region scrolls sideways when the table is wider than the page.">
                <table>
                  <caption>Revision history, oldest first</caption>
                  <thead>
                    <tr>
                      <th scope="col">Use</th>
                      <th scope="col">Revision</th>
                      <th scope="col">Saved</th>
                      <th scope="col">Name</th>
                      <th scope="col">Content hash</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail?.revisions.map((revision) => (
                      <tr key={revision.id} className={revision.id === selected.id ? 'is-selected' : undefined}>
                        <td>
                          <input
                            type="radio"
                            name={`${screen.baseId}-revision`}
                            checked={revision.id === selected.id}
                            disabled={busy}
                            aria-label={`Use revision ${revision.revisionNumber}`}
                            onChange={() => screen.onSelectRevision(revision.id)}
                          />
                        </td>
                        <td>{revision.revisionNumber}</td>
                        <td>{revision.createdAt}</td>
                        <td>{revision.name}</td>
                        <td><code>{revision.contentHash}</code></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      ) : null}

      {screen.selectedConfigurationId ? (
        <div className="cfg-fit">
          {screen.checkingCompatibility ? (
            <p className="nm-footnote" role="status">
              {guided ? 'Checking whether this file fits the saved match.' : 'Checking source compatibility.'}
            </p>
          ) : null}
          {screen.compatibilityError ? (
            <div className="nm-alert nm-alert-danger" role="alert">
              <h3>{guided ? 'This file could not be compared' : 'Compatibility check failed'}</h3>
              <p>{screen.compatibilityError}</p>
            </div>
          ) : null}
          {compatibility && !screen.checkingCompatibility ? (
            compatibility.compatible ? (
              <div className="nm-alert nm-alert-success" role="status">
                <h3>{guided ? 'This file fits the saved match' : 'Source headers are compatible'}</h3>
                <p>
                  {guided
                    ? 'The columns match. Confirm the saved match before checking data if this run should keep that version.'
                    : `Revision ${compatibility.revisionNumber} expects this column set. Confirmation is still required before the run stores it.`}
                </p>
              </div>
            ) : (
              <div className="nm-alert nm-alert-warning" role="status">
                <h3>{guided ? 'This file does not fit the saved match' : 'Source headers are not compatible'}</h3>
                <ul className="map-errors">
                  {compatibility.errors.map((error) => (
                    <li key={error}>{error}</li>
                  ))}
                </ul>
              </div>
            )
          ) : null}
          <label className="cfg-confirm">
            <input
              type="checkbox"
              checked={screen.configurationConfirmed}
              disabled={busy || !compatibility?.compatible || screen.checkingCompatibility}
              onChange={(event) => screen.onConfirmConfiguration(event.target.checked)}
            />
            <span>
              {guided
                ? 'Use this saved match for this file. Checking data will record this version.'
                : 'Confirm this revision for this source file. The run stores this revision id and content hash.'}
            </span>
          </label>
        </div>
      ) : null}
    </section>
  )
}

function DifferenceList({
  revision,
  guided,
}: {
  revision: ConfigurationRevision
  guided: boolean
}) {
  const lines = differenceLines(revision, guided)
  return (
    <div>
      <h3 className="cfg-diff-title">
        {guided ? 'What changed' : 'Difference from the previous revision'}
      </h3>
      <ul className="cfg-diff">
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  )
}

export default ConfigurationPanel
