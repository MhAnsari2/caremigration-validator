import type { ReactNode } from 'react'
import Collapsible from '../components/Collapsible'
import FileSelectField from '../components/FileSelectField'
import { formatNumber } from '../display'
import { SAMPLE_FILES } from '../presentation/historyModel'
import type { PresentationMode } from '../presentation/mode'
import {
  OBSERVED_LABELS,
  columnNameList,
  sourceFileHint,
  type ContractFit,
} from '../presentation/sourceDiscovery'
import type {
  CompatibilityReport,
  ConfigurationDetail,
  ConfigurationSummary,
  MappingReview,
  ServiceMeta,
  SourceDiscovery,
  TargetProfile,
  View,
} from '../types'
import type { MappingDraft } from '../presentation/mappingDraft'
import { ArrowIcon, DatabaseIcon } from './historyBits'

export type DiscoveryPhase =
  | { status: 'idle' }
  | { status: 'reading' }
  | { status: 'ready'; report: SourceDiscovery }
  | { status: 'error'; message: string }

export interface NewRunScreenProps {
  mode: PresentationMode
  profiles: TargetProfile[]
  limits: ServiceMeta
  runName: string
  onRunName: (value: string) => void
  sourceFile: File | null
  onSelectFile: (file: File | null) => void
  profileId: string
  onProfileId: (value: string) => void
  selectedProfile: TargetProfile | undefined
  discovery: DiscoveryPhase
  fit: ContractFit | null
  mappingDraft: MappingDraft
  onMappingDraft: (draft: MappingDraft) => void
  mappingReview: MappingReview | null
  mappingReviewError: string | null
  mappingReviewing: boolean
  configurations: ConfigurationSummary[] | null
  configurationDetail: ConfigurationDetail | null
  configurationError: string | null
  configurationNotice: string | null
  configurationName: string
  onConfigurationName: (value: string) => void
  selectedConfigurationId: string | null
  onSelectConfiguration: (id: string | null) => void
  selectedRevisionId: string | null
  onSelectRevision: (id: string) => void
  compatibility: CompatibilityReport | null
  compatibilityError: string | null
  checkingCompatibility: boolean
  configurationConfirmed: boolean
  onConfirmConfiguration: (confirmed: boolean) => void
  savingConfiguration: boolean
  onSaveConfiguration: (action: 'create' | 'revise' | 'duplicate') => void
  canSaveConfiguration: boolean
  canReviseConfiguration: boolean
  submitting: boolean
  createError: string | null
  statusText: string
  canCheck: boolean
  onCheck: () => void
  onNavigate: (view: View) => void
  baseId: string
}

export function NameField({
  id,
  label,
  value,
  placeholder,
  disabled,
  onChange,
}: {
  id: string
  label: string
  value: string
  placeholder: string
  disabled: boolean
  onChange: (value: string) => void
}) {
  return (
    <div className="nm-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        autoComplete="off"
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  )
}

export function ProfileField({
  id,
  label,
  profiles,
  profileId,
  disabled,
  onChange,
}: {
  id: string
  label: string
  profiles: TargetProfile[]
  profileId: string
  disabled: boolean
  onChange: (value: string) => void
}) {
  return (
    <div className="nm-field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={profileId}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {profiles.map((profile) => (
          <option key={profile.id} value={profile.id}>
            {profile.name} {profile.version} · {profile.id}
          </option>
        ))}
      </select>
    </div>
  )
}

export function SourceFileField({
  id,
  label,
  screen,
}: {
  id: string
  label: string
  screen: NewRunScreenProps
}) {
  return (
    <FileSelectField
      id={id}
      label={label}
      hint={sourceFileHint(
        screen.sourceFile?.name ?? null,
        screen.discovery.status,
        screen.discovery.status === 'ready' ? screen.discovery.report.recordCount : null,
      )}
      fileName={screen.sourceFile?.name ?? null}
      invalid={screen.discovery.status === 'error'}
      disabled={screen.submitting}
      onSelect={screen.onSelectFile}
    />
  )
}

export function CheckButton({
  screen,
  label,
  busyLabel,
}: {
  screen: NewRunScreenProps
  label: string
  busyLabel: string
}) {
  return (
    <div className="nm-actions">
      <button
        type="button"
        className="button button--primary nm-check"
        disabled={!screen.canCheck}
        aria-describedby={`${screen.baseId}-status`}
        onClick={screen.onCheck}
      >
        {screen.submitting ? busyLabel : label}
        {screen.submitting ? null : <ArrowIcon />}
      </button>
      <p id={`${screen.baseId}-status`} className="nm-status" aria-live="polite">
        {screen.createError ?? screen.statusText}
      </p>
    </div>
  )
}

export function SampleFiles({ title, intro }: { title: string; intro: string }) {
  return (
    <section className="nm-panel nm-samples" aria-labelledby="sample-files-heading">
      <h2 id="sample-files-heading">{title}</h2>
      <div className="nm-sample-grid">
        {SAMPLE_FILES.map((sample) => (
          <article key={sample.href} className="nm-sample">
            <a href={sample.href} download>
              {sample.title}
            </a>
            <p>{sample.detail}</p>
          </article>
        ))}
      </div>
      <p className="nm-footnote">{intro}</p>
    </section>
  )
}

export function UploadMotif() {
  return (
    <svg
      className="brand-motif motif-upload"
      viewBox="0 0 330 130"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M25 98c44-50 91-59 141-26s98 31 150-21" />
      <path d="M28 112c57-35 105-36 146-5s90 28 139-10" />
      <path d="M176 79V28m-18 18 18-18 18 18M145 89v18h62V89" />
      <circle cx="55" cy="70" r="7" />
      <circle cx="286" cy="56" r="9" />
    </svg>
  )
}

function ShieldIcon() {
  return (
    <svg
      className="summary-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 22c5-2 8-6 8-11V6l-8-4-8 4v5c0 5 3 9 8 11Z" />
      <path d="m8 12 3 3 5-6" />
    </svg>
  )
}

export function GuidancePanel() {
  return (
    <section className="nm-panel nm-guidance">
      <span className="icon-tile tone-green">
        <ShieldIcon />
      </span>
      <h2>Before you continue</h2>
      <p>
        Reading the file does not import anything. Column types are observations
        from this file, not confirmed field types. Check data runs when the
        columns already match, or when you confirm a column match. A suggestion
        is not applied on its own.
      </p>
    </section>
  )
}

export function DestinationMark({ children }: { children: ReactNode }) {
  return (
    <div className="destination-row">
      <span className="icon-tile tone-blue">
        <DatabaseIcon />
      </span>
      <div>{children}</div>
    </div>
  )
}

export function DiscoveryRegion({ screen }: { screen: NewRunScreenProps }) {
  const { discovery, fit, mode } = screen
  if (discovery.status === 'idle') {
    return (
      <p className="nm-footnote nm-file-result">
        A column preview appears after a structurally valid file is chosen.
      </p>
    )
  }
  if (discovery.status === 'reading') {
    return (
      <div className="nm-reading nm-file-result" role="status">
        <progress aria-label="Reading the source file" />
        <p>
          Reading the source file. No percent is shown, because this read has no
          measured progress.
        </p>
      </div>
    )
  }
  if (discovery.status === 'error') {
    return (
      <div className="nm-alert nm-alert-danger nm-file-result" role="alert">
        <h3>{mode === 'guided' ? 'This file could not be read' : 'Discovery rejected the extract'}</h3>
        <p>{discovery.message}</p>
        <p>Choose another CSV. Nothing was stored.</p>
      </div>
    )
  }

  const report = discovery.report
  const suggestion = report.columns[0]?.suggestion
  return (
    <div className="nm-discovery nm-file-result">
      {fit && !fit.matches ? (
        <div className="nm-alert nm-alert-warning" role="status">
          <h3>
            {mode === 'guided'
              ? 'These columns are not the destination columns'
              : 'Header does not match the destination contract'}
          </h3>
          <p>
            {mode === 'guided'
              ? 'The file can be inspected. Match these columns below. A suggestion is not used until you confirm it.'
              : 'Discovery accepted the extract. Source-readiness checks can use a confirmed mapping when the header differs from the destination contract.'}
          </p>
          {fit.missing.length > 0 ? (
            <p>
              <span>Missing: </span>
              <span className="mono">{columnNameList(fit.missing)}</span>
            </p>
          ) : null}
          {fit.unexpected.length > 0 ? (
            <p>
              <span>Unexpected: </span>
              <span className="mono">{columnNameList(fit.unexpected)}</span>
            </p>
          ) : null}
          <p>Nothing has been imported.</p>
        </div>
      ) : (
        <div className="nm-alert nm-alert-success" role="status">
          <h3>Columns match the destination</h3>
          <p>
            Check data runs source-readiness checks for this file. It does not
            import records.
          </p>
        </div>
      )}
      <SourcePreview mode={mode} report={report} suggestion={suggestion ?? ''} />
    </div>
  )
}

function SourcePreview({
  mode,
  report,
  suggestion,
}: {
  mode: PresentationMode
  report: SourceDiscovery
  suggestion: string
}) {
  const shown = report.sampleRows.length
  const previewLead = report.previewTruncated
    ? `Showing ${formatNumber(shown)} of ${formatNumber(report.recordCount)} records.`
    : `Showing all ${formatNumber(report.recordCount)} records.`
  return (
    <section className="nm-panel nm-preview" aria-labelledby="source-preview-heading">
      <div className="nm-preview-head">
        <h2 id="source-preview-heading">
          {mode === 'guided' ? 'Source preview' : 'Discovered columns'}
        </h2>
        <p>
          {formatNumber(report.recordCount)} {report.recordCount === 1 ? 'record' : 'records'}
          {' · '}
          {formatNumber(report.originalHeaders.length)} {report.originalHeaders.length === 1 ? 'column' : 'columns'}
          {' · '}
          {formatNumber(report.byteSize)} bytes
        </p>
      </div>
      <Collapsible
        title={mode === 'guided' ? 'Column and sample details' : 'Column statistics and sample rows'}
        summary={`${formatNumber(report.originalHeaders.length)} columns · ${formatNumber(report.recordCount)} records`}
      >
      <p className="nm-footnote">{suggestion} Statistics use every record in the file.</p>
      <div className="nm-scroll" tabIndex={0} role="region" aria-labelledby="source-preview-heading">
        <table className="nm-table">
          <caption className="visually-hidden">
            {mode === 'guided' ? 'Column observations' : 'Column statistics'}
          </caption>
          <thead>
            {mode === 'guided' ? (
              <tr>
                <th scope="col">Column</th>
                <th scope="col">Noticed</th>
                <th scope="col" className="num">Filled</th>
                <th scope="col" className="num">Empty</th>
                <th scope="col">Examples</th>
              </tr>
            ) : (
              <tr>
                <th scope="col" className="num">#</th>
                <th scope="col">Header</th>
                <th scope="col">Observed type</th>
                <th scope="col" className="num">Non-empty</th>
                <th scope="col" className="num">Empty</th>
                <th scope="col" className="num">Distinct</th>
                <th scope="col" className="num">Max length</th>
                <th scope="col">Examples</th>
              </tr>
            )}
          </thead>
          <tbody>
            {report.columns.map((column) => (
              <tr key={`${column.columnIndex}-${column.name}`}>
                {mode === 'professional' ? (
                  <td className="num">{column.columnIndex + 1}</td>
                ) : null}
                <th scope="row" className="mono nm-header">
                  {column.originalName}
                  {column.originalName === column.name ? null : (
                    <span className="nm-normalized">Compared as {column.name}</span>
                  )}
                </th>
                <td>
                  {mode === 'guided'
                    ? OBSERVED_LABELS[column.observedType]
                    : column.observedType}
                </td>
                <td className="num">{formatNumber(column.nonEmptyCount)}</td>
                <td className="num">{formatNumber(column.emptyCount)}</td>
                {mode === 'professional' ? (
                  <>
                    <td className="num">{formatNumber(column.distinctCount)}</td>
                    <td className="num">{formatNumber(column.maxLength)}</td>
                  </>
                ) : null}
                <td className="nm-examples">
                  {column.examples.length > 0 ? column.examples.join(' · ') : (
                    <span className="nm-empty">(none)</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3 id="source-sample-heading">
        {mode === 'guided' ? 'Sample records' : 'Sample rows'}
      </h3>
      <p className="nm-footnote">
        {previewLead} Record number and source line are the file’s own provenance.
      </p>
      <p className="scroll-note">The sample table scrolls sideways.</p>
      <div className="nm-scroll" tabIndex={0} role="region" aria-labelledby="source-sample-heading">
        <table className="nm-table">
          <caption className="visually-hidden">Sample source records</caption>
          <thead>
            <tr>
              <th scope="col" className="num">Record</th>
              <th scope="col" className="num">Line</th>
              {report.originalHeaders.map((header, index) => (
                <th key={`${index}-${report.headers[index] ?? ''}`} scope="col" className="mono nm-header">
                  {header}
                  {header === report.headers[index] ? null : (
                    <span className="nm-normalized">Compared as {report.headers[index]}</span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {report.sampleRows.map((row) => (
              <tr key={row.recordNumber}>
                <td className="num">{row.recordNumber}</td>
                <td className="num">{row.sourceLine}</td>
                {row.values.map((value, index) => (
                  <td key={`${row.recordNumber}-${index}`} className="nm-raw">
                    {value === '' ? <span className="nm-empty">(empty)</span> : value}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </Collapsible>
    </section>
  )
}
