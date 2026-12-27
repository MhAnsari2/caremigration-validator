export type RunStatus =
  | 'created'
  | 'readiness-blocked'
  | 'ready-to-migrate'
  | 'transformed'
  | 'migrated'
  | 'failed'

export type VerificationStatus =
  | 'not-run'
  | 'passed'
  | 'issues-found'
  | 'verification-failed'

/** independent compares the destination. demonstration replays a canned fixture. */
export type VerificationMode = 'independent' | 'demonstration'

/** The pipeline stage that produced an issue. */
export type IssuePhase =
  | 'readiness'
  | 'transformation'
  | 'loading'
  | 'verification'
  | 'external-comparison'

export type VerificationFinding = 'missing' | 'unexpected' | 'changed'

export type Severity = 'high' | 'medium' | 'low'

export type ResolutionStatus =
  | 'unreviewed'
  | 'confirmed-defect'
  | 'false-positive'
  | 'accepted'

export interface ServiceMeta {
  engineVersion: string
  maxFileSizeMb: number
  maxRows: number
  maxDiscoveryColumns: number
}

export interface TargetFieldContract {
  name: string
  typeName: string
  required: boolean
  maxLength: number | null
  allowedValues: string[] | null
}

export interface TargetProfile {
  id: string
  name: string
  version: string
  entity: string
  inputContract: string
  outputContract: string
  keyField: string
  fieldCount: number
  readinessCheckCount: number
  outputCheckCount: number
  sourceFields: string[]
  targetFields: TargetFieldContract[]
}

export type ObservedType = 'empty' | 'integer' | 'decimal' | 'date' | 'boolean' | 'text'

export interface DiscoveredColumn {
  name: string
  originalName: string
  columnIndex: number
  nonEmptyCount: number
  emptyCount: number
  distinctCount: number
  maxLength: number
  observedType: ObservedType
  suggestion: string
  examples: string[]
}

export interface DiscoverySampleRow {
  recordNumber: number
  sourceLine: number
  values: string[]
}

export interface MappingCodeValue {
  sourceValue: string
  destinationValue: string
}

export interface ColumnMappingDocument {
  profileId: string
  profileVersion: string
  fields: MappingFieldDocument[]
  ignoredColumns: string[]
}

export interface MappingFieldDocument {
  destinationField: string
  sourceColumn: string | null
  absent: boolean
  dateFormat: string | null
  codesReviewed: boolean
  codeValues: MappingCodeValue[]
}

export interface MappingSuggestion {
  destinationField: string
  sourceColumn: string
  reason: string
}

export interface MappingCodeInventory {
  sourceColumn: string
  values: string[]
  distinctCount: number
  truncated: boolean
}

export interface MappingDestinationField {
  name: string
  required: boolean
  businessKey: boolean
  typeName: string
  maxLength: number | null
  allowedValues: string[] | null
  operation: string
}

export interface FieldDifference {
  destinationField: string
  aspect: string
  previous: string
  current: string
}

export interface RevisionDifference {
  previousRevisionId: string | null
  nameChanged: boolean
  contentChanged: boolean
  headersAdded: string[]
  headersRemoved: string[]
  headerOrderChanged: boolean
  originalHeadersChanged: boolean
  ignoredAdded: string[]
  ignoredRemoved: string[]
  fieldChanges: FieldDifference[]
}

export interface ConfigurationRevision {
  id: string
  configurationId: string
  revisionNumber: number
  name: string
  createdAt: string
  contentHash: string
  profileId: string
  profileVersion: string
  sourceHeaders: string[]
  originalHeaders: string[]
  columnMapping: ColumnMappingDocument
  parentRevisionId: string | null
  copiedFromRevisionId: string | null
  differenceFromPrevious: RevisionDifference
}

export interface ConfigurationDetail {
  id: string
  createdAt: string
  revisions: ConfigurationRevision[]
}

export interface ConfigurationSummary {
  id: string
  name: string
  createdAt: string
  latestRevisionId: string
  latestRevisionNumber: number
  latestRevisedAt: string
  contentHash: string
  profileId: string
  profileVersion: string
}

export interface CompatibilityReport {
  configurationId: string
  revisionId: string
  revisionNumber: number
  contentHash: string
  profileId: string
  profileVersion: string
  compatible: boolean
  headers: string[]
  originalHeaders: string[]
  missingColumns: string[]
  unexpectedColumns: string[]
  errors: string[]
}

export interface ConfigurationAuditEvent {
  id: number
  occurredAt: string
  eventType: 'configuration_created' | 'configuration_revised'
  configurationId: string
  revisionId: string
  summary: string
}

export interface MappingReview {
  profileId: string
  profileVersion: string
  headers: string[]
  originalHeaders: string[]
  recordCount: number
  destinationFields: MappingDestinationField[]
  dateFormats: string[]
  suggestions: MappingSuggestion[]
  codeValues: MappingCodeInventory[]
  validation: {
    accepted: boolean
    errors: string[]
  }
}

/** A bounded source preview. It is not a migration run or a mapping. */
export interface SourceDiscovery {
  byteSize: number
  recordCount: number
  headers: string[]
  originalHeaders: string[]
  columns: DiscoveredColumn[]
  sampleRows: DiscoverySampleRow[]
  sampleRowLimit: number
  exampleLimit: number
  previewTruncated: boolean
}

/**
 * Once a run reaches `migrated`, the following must hold exactly:
 *   recordsRead = readinessRejected + transformationRejected + blockedAtLoad + loaded
 * Before migration starts, records that passed readiness are awaiting transformation.
 * After transformation, records that produced a valid target form are awaiting load.
 * They are not counted as loaded.
 */
export interface MigrationMetrics {
  recordsRead: number
  readinessRejected: number
  transformationRejected: number
  blockedAtLoad: number
  loaded: number
}

export interface VerificationMetrics {
  expectedRecords: number
  targetRecordsFound: number
  matching: number
  missing: number
  unexpected: number
  changed: number
}

export interface VerificationAttempt {
  attemptedAt: string
  outcome: VerificationStatus
  summary: string
}

export interface ExternalFieldRule {
  destinationField: string
  sourceColumn: string | null
  absent: boolean
  dateFormat: string | null
}

export interface ExternalRepresentation {
  emptyIsNull: boolean
  nullToken: string | null
  fields: ExternalFieldRule[]
  ignoredColumns: string[]
}

export interface ExternalComparisonAttempt {
  attemptedAt: string
  outcome: VerificationStatus
  summary: string
  fileName: string
  byteSize: number
  contentHash: string
  mappingHash: string
  snapshotContentHash: string | null
  profileId: string
  profileVersion: string
  keyField: string
  comparisonSource: 'external-csv'
  representation: ExternalRepresentation
  metrics: VerificationMetrics | null
}

/** Latest attempt and the last attempt that finished a comparison. */
export interface ExternalComparison {
  latestAttempt: ExternalComparisonAttempt | null
  lastCompleted: ExternalComparisonAttempt | null
  attempts: ExternalComparisonAttempt[]
}

export const EMPTY_EXTERNAL_COMPARISON: ExternalComparison = {
  latestAttempt: null,
  lastCompleted: null,
  attempts: [],
}

export interface ExternalSuggestion {
  destinationField: string
  sourceColumn: string
  reason: string
}

/** A mapping check. Suggestions are not applied and nothing is stored. */
export interface ExternalReview {
  accepted: boolean
  errors: string[]
  suggestions: ExternalSuggestion[]
  headers: string[]
  originalHeaders: string[]
  recordCount: number
  byteSize: number
  contentHash: string
  mappingHash: string | null
  representation: ExternalRepresentation | null
  dateFormats: string[]
  profileId: string
  profileVersion: string
  keyField: string
}

export interface Run {
  id: string
  name: string
  status: RunStatus
  createdAt: string
  sourceFileName: string | null
  profileId: string
  profileVersion: string
  engineVersion: string
  metrics: MigrationMetrics
  verificationStatus: VerificationStatus
  verification: VerificationMetrics | null
  verificationAttempts: VerificationAttempt[]
  errorMessage?: string
  verificationError?: string
  /** False only when verification cannot be requested. */
  verificationAvailable: boolean
  /** independent reads the destination. demonstration replays a canned fixture result. */
  verificationMode: VerificationMode
  /** Exported-file comparison. It does not replace verificationStatus. */
  externalComparison: ExternalComparison
  /** Set when this run confirmed a saved configuration revision. */
  configurationId?: string | null
  configurationRevisionId?: string | null
  configurationRevisionNumber?: number | null
  configurationContentHash?: string | null
  /** Parent run when this run was created from an explicit source correction. */
  revisedFromRunId?: string | null
  revisedInputId?: string | null
  correctionGeneration?: number | null
}

interface IssueBase {
  id: string
  runId: string
  recordKey: string
  checkId: string
  checkName: string
  explanation: string
  severity: Severity
  resolution: ResolutionStatus
  note: string
  /** Stored source identity when the pipeline recorded one. A business key is not a row number. */
  recordNumber?: number | null
  sourceLine?: number | null
}

export interface ReadinessIssue extends IssueBase {
  phase: 'readiness'
  field: string
  sourceValue: string
}

export interface TransformationIssue extends IssueBase {
  phase: 'transformation'
  field: string
  sourceValue: string
  outputConstraint: string
}

export interface LoadingIssue extends IssueBase {
  phase: 'loading'
  field: string
  databaseConstraint: string
  attemptedValue: string
}

export interface VerificationIssue extends IssueBase {
  phase: 'verification'
  finding: VerificationFinding
  field: string
  expectedValue: string
  foundValue: string
  /** False when the latest verification no longer reports this finding. */
  current: boolean
}

export interface ExternalComparisonIssue extends IssueBase {
  phase: 'external-comparison'
  finding: VerificationFinding
  field: string
  expectedValue: string
  foundValue: string
  /** False when the latest external comparison no longer reports this finding. */
  current: boolean
}

export type MigrationIssue =
  | ReadinessIssue
  | TransformationIssue
  | LoadingIssue
  | VerificationIssue
  | ExternalComparisonIssue

export function isComparisonIssue(
  issue: MigrationIssue,
): issue is VerificationIssue | ExternalComparisonIssue {
  return issue.phase === 'verification' || issue.phase === 'external-comparison'
}

export type AuditEventType =
  | 'run_created'
  | 'readiness_completed'
  | 'migration_completed'
  | 'verification_attempted'
  | 'resolution_changed'
  | 'correction_draft_saved'
  | 'revised_run_created'
  | 'external_comparison_attempted'

export type AuditValue = string | number | null | string[]

export interface AuditEvent {
  id: number
  occurredAt: string
  eventType: AuditEventType
  runId: string
  issueId: string | null
  summary: string
  previousValues: Record<string, AuditValue> | null
  newValues: Record<string, AuditValue> | null
}

export interface CorrectionItem {
  recordNumber: number
  sourceLine: number
  fieldName: string
  originalValue: string
  correctedValue: string
  reason: string
}

export interface RevisedRunLink {
  generation: number
  revisedRunId: string
  revisedInputId: string
  contentHash: string
}

export interface CorrectionDraft {
  runId: string
  sourceAvailable: boolean
  generation: number
  items: CorrectionItem[]
  appliedRunId: string | null
  revisedRuns: RevisedRunLink[]
}

export interface RevisedMigration {
  run: Run
  sourceRunId: string
  generation: number
  revisedInputId: string
  migrationStarted: boolean
  corrections: CorrectionItem[]
}

export interface SourceCell {
  name: string
  value: string
  destinationField: string | null
}

export interface CorrectionMatch {
  recordNumber: number
  sourceLine: number
  suggestedField: string | null
  suggestedValue: string | null
  fields: SourceCell[]
}

export interface CorrectionContext {
  sourceAvailable: boolean
  message: string
  matches: CorrectionMatch[]
}

export interface IssueFilters {
  search: string
  phase: IssuePhase | 'all'
  severity: Severity | 'all'
  resolution: ResolutionStatus | 'all'
}

export type View =
  | { name: 'runs' }
  | { name: 'new-run' }
  | { name: 'summary'; runId: string }
  | {
      name: 'issues'
      runId: string
      phase?: IssuePhase
      severity?: Severity
    }

export const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  'created': 'Created',
  'readiness-blocked': 'Readiness blocked',
  'ready-to-migrate': 'Ready to migrate',
  'transformed': 'Transformed',
  'migrated': 'Migrated',
  'failed': 'Failed',
}

export const VERIFICATION_STATUS_LABELS: Record<VerificationStatus, string> = {
  'not-run': 'Not run',
  'passed': 'Passed',
  'issues-found': 'Issues found',
  'verification-failed': 'Verification failed',
}

export const PHASE_LABELS: Record<IssuePhase, string> = {
  readiness: 'Readiness',
  transformation: 'Transformation',
  loading: 'Loading',
  verification: 'Verification',
  'external-comparison': 'External comparison',
}

export const FINDING_LABELS: Record<VerificationFinding, string> = {
  missing: 'Missing from target',
  unexpected: 'Unexpected in target',
  changed: 'Changed in target',
}

export const SEVERITY_LABELS: Record<Severity, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
}

export const RESOLUTION_LABELS: Record<ResolutionStatus, string> = {
  'unreviewed': 'Unreviewed',
  'confirmed-defect': 'Confirmed defect',
  'false-positive': 'False positive',
  'accepted': 'Accepted',
}

export const PHASE_ORDER: IssuePhase[] = [
  'readiness',
  'transformation',
  'loading',
  'verification',
  'external-comparison',
]

export const SEVERITY_ORDER: Severity[] = ['high', 'medium', 'low']

export const RESOLUTION_ORDER: ResolutionStatus[] = [
  'unreviewed',
  'confirmed-defect',
  'false-positive',
  'accepted',
]
