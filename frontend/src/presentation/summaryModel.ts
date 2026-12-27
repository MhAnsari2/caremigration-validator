import { formatNumber } from '../display.ts'
import { PHASE_LABELS } from '../types.ts'
import type { IssuePhase, MigrationIssue, Run, TargetProfile } from '../types.ts'

export type SummaryKind =
  | 'failed'
  | 'created'
  | 'blocked'
  | 'ready'
  | 'waiting'
  | 'partial'
  | 'verified'
  | 'differences'
  | 'verify-failed'

export type SummaryAction = 'migrate' | 'load' | 'verify' | 'review' | 'new-run' | 'back'

export interface SummaryRing {
  /** Null when the share is not applicable. Never treat that as 100%. */
  share: number | null
  center: string
  /** Count form such as "1 of 3", used on the brief screens. */
  countLabel: string
  caption: string
  aria: string
}

export interface SummaryCheck {
  label: string
  met: boolean
}

export interface SummaryStep {
  label: string
  value: string
}

export interface SummaryKpi {
  label: string
  value: string
  detail: string
  tone: 'neutral' | 'success' | 'warning'
}

export interface ThroughputRow {
  label: string
  count: number | null
  share: number | null
}

export interface RuleRow {
  phase: IssuePhase
  checkId: string
  description: string
  explanation: string
  count: number
}

export interface RejectedRow {
  recordKey: string
  phase: IssuePhase
  checkId: string
  issue: string
  detail: string
}

export interface Reconciliation {
  applicable: boolean
  share: number | null
  center: string
  caption: string
  matching: number
  missing: number
  changed: number
  unexpected: number
  expected: number
  found: number
  aria: string
}

export interface SummaryModel {
  kind: SummaryKind
  demonstration: boolean
  revisedFromRunId: string | null
  correctionGeneration: number | null
  context: string
  headline: string
  detail: string
  ring: SummaryRing
  fileCount: number | null
  imported: number | null
  excluded: number | null
  footnote: string
  verificationTitle: string
  verificationBody: string
  verificationChecks: SummaryCheck[]
  verificationNote: string
  lastCompleted: string | null
  nextTitle: string
  nextBody: string
  primary: SummaryAction
  primaryLabel: string
  secondary: 'review' | 'verify-again' | 'new-run' | null
  secondaryLabel: string | null
  eligible: number | null
  reviewPhase: IssuePhase | undefined
  steps: SummaryStep[]
  kpis: SummaryKpi[]
  throughput: ThroughputRow[]
  rules: RuleRow[]
  rejected: RejectedRow[]
  blockedAnomaly: boolean
  reconciliation: Reconciliation | null
  progress: { label: string; state: string; tone: 'done' | 'current' | 'pending' | 'blocked' }[]
}

const VERIFY_NOTE =
  'Verification checks the imported result, not whether all source records were imported.'

export function buildSummary(
  run: Run,
  issues: MigrationIssue[],
  profile: TargetProfile | null,
): SummaryModel {
  const metrics = run.metrics
  const read = metrics.recordsRead
  const excluded = metrics.readinessRejected + metrics.transformationRejected + metrics.blockedAtLoad
  const eligible = Math.max(0, read - metrics.readinessRejected)
  const validOutput = Math.max(0, eligible - metrics.transformationRejected)
  const migrated = run.status === 'migrated'
  const demonstration = run.verificationMode === 'demonstration'
  const current = issues.filter((issue) => {
    if (issue.phase === 'external-comparison') return false
    if (issue.phase === 'verification') return issue.current
    return true
  })
  const verification = run.verification
  const kind = summaryKind(run)
  const importShare = migrated && read > 0 ? shareOf(metrics.loaded, read) : null
  const ring = ringFor(run, kind, importShare, eligible, read)
  const profileName = profile?.name ?? run.profileId
  const context = sourceContext(run)
  const blockedAnomaly = metrics.blockedAtLoad > 0
  const reviewPhase = reviewPhaseFor(run, current)
  const actions = actionsFor(run, kind, excluded, current.length > 0)
  const verificationNote = verificationNoteFor(kind, excluded, read, metrics.loaded)

  return {
    kind,
    demonstration,
    revisedFromRunId: run.revisedFromRunId ?? null,
    correctionGeneration: run.correctionGeneration ?? null,
    context,
    headline: headlineFor(run, kind, eligible),
    detail: detailFor(run, kind, profileName),
    ring,
    fileCount: run.status === 'failed' ? null : read,
    imported: migrated ? metrics.loaded : null,
    excluded: run.status === 'failed' || run.status === 'created' ? null : excluded,
    footnote: footnoteFor(run),
    verificationTitle: verificationTitle(kind, verification),
    verificationBody: verificationBody(run, kind),
    verificationChecks: verificationChecks(run, kind),
    verificationNote,
    lastCompleted: kind === 'verify-failed' && verification ? lastCompletedText(run) : null,
    nextTitle: actions.title,
    nextBody: actions.body,
    primary: actions.primary,
    primaryLabel: actions.primaryLabel,
    secondary: actions.secondary,
    secondaryLabel: actions.secondaryLabel,
    eligible: run.status === 'failed' || run.status === 'created' ? null : eligible,
    reviewPhase,
    steps: stepsFor(run, eligible, validOutput),
    kpis: kpisFor(run, excluded),
    throughput: throughputFor(run, eligible, validOutput),
    rules: ruleRows(current),
    rejected: current
      .filter((issue) => issue.phase !== 'verification' && issue.phase !== 'external-comparison')
      .map((issue) => ({
        recordKey: issue.recordKey,
        phase: issue.phase,
        checkId: issue.checkId,
        issue: issue.checkName,
        detail: firstSentence(issue.explanation),
      })),
    blockedAnomaly,
    reconciliation: reconciliationFor(run, kind),
    progress: progressFor(run, kind, eligible),
  }
}

function reconciliationFor(run: Run, kind: SummaryKind): Reconciliation | null {
  const verification = run.verification
  if (!verification) return null
  const failed = kind === 'verify-failed'
  return {
    applicable: !failed,
    share: failed ? null : shareOf(verification.matching, verification.expectedRecords),
    center: failed ? 'N/A' : formatShare(verification.matching, verification.expectedRecords),
    caption: failed ? 'Not this attempt' : 'Matching',
    matching: verification.matching,
    missing: verification.missing,
    changed: verification.changed,
    unexpected: verification.unexpected,
    expected: verification.expectedRecords,
    found: verification.targetRecordsFound,
    aria: failed
      ? 'This attempt has no match share. Any counts shown are the last completed comparison, not a verification success.'
      : `${formatShare(verification.matching, verification.expectedRecords)} matching: ${formatNumber(verification.matching)} of ${formatNumber(verification.expectedRecords)} expected records. This is not the import share.`,
  }
}

export function shareOf(part: number, whole: number): number | null {
  if (whole <= 0) return null
  return (part / whole) * 100
}

export function formatShare(part: number, whole: number): string {
  const value = shareOf(part, whole)
  if (value === null) return 'N/A'
  const rounded = Math.round(value * 10) / 10
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`
}

function summaryKind(run: Run): SummaryKind {
  if (run.status === 'failed') return 'failed'
  if (run.status === 'created') return 'created'
  if (run.status === 'readiness-blocked') return 'blocked'
  if (run.status === 'ready-to-migrate') return 'ready'
  if (run.status === 'transformed') return 'waiting'
  if (run.verificationStatus === 'verification-failed') return 'verify-failed'
  if (run.verificationStatus === 'issues-found') return 'differences'
  if (run.verificationStatus === 'passed') return 'verified'
  return 'partial'
}

function ringFor(
  run: Run,
  kind: SummaryKind,
  importShare: number | null,
  eligible: number,
  read: number,
): SummaryRing {
  if (kind === 'failed' || kind === 'blocked' || kind === 'created') {
    return {
      share: null,
      center: 'N/A',
      countLabel: 'N/A',
      caption: kind === 'blocked' ? 'Imported' : 'Not applicable',
      aria:
        kind === 'blocked'
          ? 'Import share is not applicable. No records were eligible and nothing was imported.'
          : 'Import share is not applicable. Nothing was read into the migration counts.',
    }
  }
  if (kind === 'ready') {
    const readyShare = shareOf(eligible, read)
    const label = read > 0 ? `${formatNumber(eligible)} of ${formatNumber(read)}` : 'N/A'
    return {
      share: readyShare,
      center: label,
      countLabel: label,
      caption: 'Ready',
      aria: `${formatNumber(eligible)} of ${formatNumber(read)} records are ready for conversion. This is not an import result.`,
    }
  }
  if (kind === 'waiting') {
    return {
      share: null,
      center: 'N/A',
      countLabel: 'N/A',
      caption: 'Imported',
      aria: 'Import share is not applicable. Records are transformed and have not been loaded.',
    }
  }
  const loaded = run.metrics.loaded
  return {
    share: importShare,
    center: formatShare(loaded, read),
    countLabel: `${formatNumber(loaded)} of ${formatNumber(read)}`,
    caption: 'Imported',
    aria: `${formatShare(loaded, read)} imported: ${formatNumber(loaded)} of ${formatNumber(read)} source records. This is loaded divided by records read, not a verification result.`,
  }
}

function headlineFor(run: Run, kind: SummaryKind, eligible: number): string {
  const read = run.metrics.recordsRead
  const loaded = run.metrics.loaded
  if (kind === 'failed') return `${run.name} could not be completed`
  if (kind === 'created') {
    return `${formatNumber(read)} source ${read === 1 ? 'record was' : 'records were'} ingested`
  }
  if (kind === 'blocked') {
    return `All ${formatNumber(read)} records are invalid. Nothing can be imported.`
  }
  if (kind === 'ready') {
    return `${formatNumber(eligible)} of ${formatNumber(read)} records are ready for conversion`
  }
  if (kind === 'waiting') {
    return `${formatNumber(eligible - run.metrics.transformationRejected)} records are waiting to be loaded`
  }
  if (kind === 'verify-failed') return 'Verification could not be completed'
  if (loaded === read && kind === 'verified') {
    return `All ${formatNumber(loaded)} source records were imported`
  }
  return `${formatNumber(loaded)} of ${formatNumber(read)} records moved`
}

function detailFor(run: Run, kind: SummaryKind, profileName: string): string {
  if (run.verificationMode === 'demonstration') {
    return `${run.name} is a stored test migration. This page does not mean the canned run wrote the destination.`
  }
  if (kind === 'failed') return run.errorMessage ?? 'No target records were written and no results were retained.'
  if (kind === 'verify-failed') {
    return run.verificationError
      ? `The destination could not be read: ${run.verificationError} This is not a passed comparison.`
      : 'This attempt did not finish. It is not a passed comparison.'
  }
  if (run.revisedFromRunId) {
    return `Revised input version ${run.correctionGeneration ?? ''} from ${run.revisedFromRunId}. ${profileName}. The earlier migration was not changed.`
  }
  const file = run.sourceFileName ? `Uploaded source file ${run.sourceFileName}.` : 'Uploaded source file.'
  return `${file} ${profileName}.`
}

function sourceContext(run: Run): string {
  if (run.verificationMode === 'demonstration') return 'Stored test migration'
  if (run.revisedFromRunId) return `Revised from ${run.revisedFromRunId}`
  return run.sourceFileName ? `Uploaded source file ${run.sourceFileName}` : 'Uploaded source file'
}

function footnoteFor(run: Run): string {
  const metrics = run.metrics
  if (run.status === 'failed') {
    return 'Import share is not applicable, because nothing was read into counts.'
  }
  if (run.status === 'created') {
    return 'Readiness has not been run. There is no import result.'
  }
  if (run.status === 'ready-to-migrate' || run.status === 'readiness-blocked') {
    return 'Records moved stays 0 until conversion and import finish. Ready for conversion does not mean the destination already matches.'
  }
  if (run.status === 'transformed') {
    return 'Nothing has been written to the destination. Loading uses the stored expectation snapshot and does not transform the records again.'
  }
  return `${formatNumber(metrics.recordsRead)} read = ${formatNumber(metrics.readinessRejected)} readiness rejected + ${formatNumber(metrics.transformationRejected)} transformation rejected + ${formatNumber(metrics.blockedAtLoad)} blocked at load + ${formatNumber(metrics.loaded)} loaded.`
}

function verificationTitle(kind: SummaryKind, verification: Run['verification']): string {
  if (kind === 'verified') return 'Verification complete'
  if (kind === 'differences') return 'Verification found differences'
  if (kind === 'verify-failed') return 'Verification could not be completed'
  if (kind === 'partial') return 'Verification not run'
  if (!verification) return 'Verification not run'
  return 'Verification'
}

function verificationBody(run: Run, kind: SummaryKind): string {
  const verification = run.verification
  if (kind === 'verify-failed') {
    if (verification) {
      return `Import finished with ${formatNumber(run.metrics.loaded)} of ${formatNumber(run.metrics.recordsRead)} loaded. The counts below are the last completed comparison, not this failed attempt.`
    }
    return `Import finished with ${formatNumber(run.metrics.loaded)} of ${formatNumber(run.metrics.recordsRead)} loaded. No completed comparison is stored for this attempt.`
  }
  if (!verification || run.verificationStatus === 'not-run') {
    return 'There is no match rate yet. The import count is not a verification result.'
  }
  const rate = formatShare(verification.matching, verification.expectedRecords)
  return `${formatNumber(verification.matching)} of ${formatNumber(verification.expectedRecords)} expected records match. Matching divided by expected is ${rate}. That is not the import share.`
}

function verificationChecks(run: Run, kind: SummaryKind): SummaryCheck[] {
  const verification = run.verification
  if (!verification || kind === 'partial' || kind === 'verify-failed' || kind === 'ready' || kind === 'blocked' || kind === 'failed' || kind === 'created' || kind === 'waiting') {
    return []
  }
  return [
    {
      label: 'Expected and found counts match',
      met: verification.expectedRecords === verification.targetRecordsFound,
    },
    {
      label: 'No missing or changed records',
      met: verification.missing === 0 && verification.changed === 0,
    },
    {
      label: 'No unexpected records',
      met: verification.unexpected === 0,
    },
  ]
}

function verificationNoteFor(kind: SummaryKind, excluded: number, read: number, loaded: number): string {
  if (kind === 'verified' || kind === 'differences' || kind === 'partial' || kind === 'verify-failed') {
    if (excluded > 0 || loaded !== read) {
      return `${VERIFY_NOTE} ${formatNumber(loaded)} imported of ${formatNumber(read)} read is a separate count.`
    }
    return VERIFY_NOTE
  }
  return 'A readiness or import count is not a verification result.'
}

function lastCompletedText(run: Run): string {
  const verification = run.verification
  if (!verification) return ''
  const attempt = [...run.verificationAttempts].reverse().find((item) => item.outcome !== 'verification-failed')
  const when = attempt ? attempt.attemptedAt : 'the earlier comparison'
  return `Last completed comparison ${when}: matching ${verification.matching}, missing ${verification.missing}, changed ${verification.changed}, unexpected ${verification.unexpected}.`
}

function actionsFor(
  run: Run,
  kind: SummaryKind,
  excluded: number,
  hasCurrentIssues: boolean,
): {
  title: string
  body: string
  primary: SummaryAction
  primaryLabel: string
  secondary: 'review' | 'verify-again' | 'new-run' | null
  secondaryLabel: string | null
} {
  const independent = run.verificationMode === 'independent' && run.verificationAvailable
  if (kind === 'failed') {
    return {
      title: 'Start a new migration',
      body: 'The run stays in the list. No target records were written.',
      primary: 'back',
      primaryLabel: 'Back to migrations',
      secondary: null,
      secondaryLabel: null,
    }
  }
  if (kind === 'blocked') {
    return {
      title: 'Review the invalid records',
      body: 'Nothing can be imported from this file. A source correction stays a draft until you create a revised migration. Saving a review note does not change the source.',
      primary: 'review',
      primaryLabel: 'Review invalid records',
      secondary: 'new-run',
      secondaryLabel: 'New migration',
    }
  }
  if (kind === 'ready') {
    const eligible = run.metrics.recordsRead - run.metrics.readinessRejected
    return {
      title: `Convert and import the ${formatNumber(eligible)} ready ${eligible === 1 ? 'record' : 'records'}`,
      body: run.verificationMode === 'demonstration'
        ? 'Starting this stored migration replays the saved demonstration. It does not write the destination from a new file.'
        : `${formatNumber(run.metrics.readinessRejected)} invalid source records will not be converted.`,
      primary: 'migrate',
      primaryLabel: 'Convert and import',
      secondary: run.metrics.readinessRejected > 0 ? 'review' : null,
      secondaryLabel: run.metrics.readinessRejected > 0 ? 'Review issues' : null,
    }
  }
  if (kind === 'waiting') {
    return {
      title: 'Load the transformed records',
      body: 'Loading uses the stored expectation snapshot and does not transform the records again.',
      primary: 'load',
      primaryLabel: 'Load records',
      secondary: 'review',
      secondaryLabel: 'Review issues',
    }
  }
  if (kind === 'created') {
    return {
      title: 'This run was left unchanged',
      body: 'It was stored before readiness checks were added. There is no import step on this run.',
      primary: 'back',
      primaryLabel: 'Back to migrations',
      secondary: null,
      secondaryLabel: null,
    }
  }
  if (kind === 'partial') {
    return {
      title: 'Verify the imported records',
      body: 'Verification compares the destination with the stored expectation. It does not mean every source record was imported.',
      primary: run.verificationAvailable ? 'verify' : 'review',
      primaryLabel: run.verificationAvailable ? 'Verify results' : 'Review issues',
      secondary: excluded > 0 && run.verificationAvailable ? 'review' : null,
      secondaryLabel: excluded > 0 && run.verificationAvailable ? 'Review excluded records' : null,
    }
  }
  if (kind === 'verify-failed') {
    return {
      title: 'Verification failed',
      body: independent
        ? 'This attempt did not finish. Verify again reads the destination. It does not turn the failed attempt into a pass.'
        : 'Verify again is not offered on a stored demonstration.',
      primary: independent ? 'verify' : 'review',
      primaryLabel: independent ? 'Verify again' : 'Review issues',
      secondary: independent && hasCurrentIssues ? 'review' : null,
      secondaryLabel: independent && hasCurrentIssues ? 'Review issues' : null,
    }
  }
  if (kind === 'differences' || excluded > 0) {
    return {
      title: excluded > 0
        ? `Review the ${formatNumber(excluded)} excluded records`
        : 'Review the verification differences',
      body: 'See why each record was excluded or how the destination differs. A correction is saved as a draft and does not change this migration.',
      primary: 'review',
      primaryLabel: 'Review excluded records',
      secondary: independent ? 'verify-again' : null,
      secondaryLabel: independent ? 'Verify again' : null,
    }
  }
  return {
    title: 'Imported records match the expectation',
    body: VERIFY_NOTE,
    primary: 'back',
    primaryLabel: 'Back to migrations',
    secondary: independent ? 'verify-again' : null,
    secondaryLabel: independent ? 'Verify again' : null,
  }
}

function reviewPhaseFor(run: Run, issues: MigrationIssue[]): IssuePhase | undefined {
  if (run.status === 'readiness-blocked' || run.status === 'ready-to-migrate') return 'readiness'
  const phases = new Set<IssuePhase>()
  if (run.metrics.readinessRejected > 0) phases.add('readiness')
  if (run.metrics.transformationRejected > 0) phases.add('transformation')
  if (run.metrics.blockedAtLoad > 0) phases.add('loading')
  if (run.verificationStatus === 'issues-found') phases.add('verification')
  if (phases.size === 1) return [...phases][0]
  if (phases.size > 1) return undefined
  return issues[0]?.phase
}

function stepsFor(run: Run, eligible: number, validOutput: number): SummaryStep[] {
  const metrics = run.metrics
  const migrated = run.status === 'migrated' || run.status === 'transformed'
  const loaded = run.status === 'migrated'
  const verified = run.verificationStatus === 'passed' || run.verificationStatus === 'issues-found'
  return [
    { label: 'Read', value: run.status === 'failed' ? '—' : formatNumber(metrics.recordsRead) },
    { label: 'Passed checks', value: run.status === 'failed' || run.status === 'created' ? '—' : formatNumber(eligible) },
    { label: 'Converted', value: migrated ? formatNumber(validOutput) : '—' },
    { label: 'Imported', value: loaded ? formatNumber(metrics.loaded) : '—' },
    {
      label: 'Matched',
      value: verified && run.verification ? formatNumber(run.verification.matching) : '—',
    },
  ]
}

function kpisFor(run: Run, excluded: number): SummaryKpi[] {
  const metrics = run.metrics
  if (run.status === 'failed') {
    return [
      { label: 'Records read', value: '—', detail: 'Not retained', tone: 'neutral' },
      { label: 'Loaded', value: '—', detail: 'Not retained', tone: 'neutral' },
      { label: 'Rejected', value: '—', detail: 'Not retained', tone: 'neutral' },
      { label: 'Blocked at load', value: '—', detail: 'Not retained', tone: 'neutral' },
      { label: 'Matching', value: '—', detail: 'Not run', tone: 'neutral' },
    ]
  }
  const read = metrics.recordsRead
  const loadedShare = run.status === 'migrated' ? formatShare(metrics.loaded, read) : 'Not imported yet'
  const matching = run.verification ? formatNumber(run.verification.matching) : '—'
  const matchingDetail = run.verificationStatus === 'verification-failed'
    ? (run.verification
      ? 'Last completed comparison, not this attempt'
      : 'No completed comparison')
    : run.verification
      ? `${formatShare(run.verification.matching, run.verification.expectedRecords)} of expected`
      : 'Not run'
  return [
    { label: 'Records read', value: formatNumber(read), detail: 'Source records', tone: 'neutral' },
    {
      label: 'Loaded',
      value: run.status === 'migrated' ? formatNumber(metrics.loaded) : '0',
      detail: loadedShare === 'Not imported yet' ? loadedShare : `${loadedShare} of source`,
      tone: 'success',
    },
    {
      label: 'Rejected',
      value: formatNumber(metrics.readinessRejected + metrics.transformationRejected),
      detail: `Readiness: ${formatNumber(metrics.readinessRejected)} · Transformation: ${formatNumber(metrics.transformationRejected)}`,
      tone: excluded > 0 ? 'warning' : 'neutral',
    },
    {
      label: 'Blocked at load',
      value: formatNumber(metrics.blockedAtLoad),
      detail: read > 0 && run.status === 'migrated' ? `${formatShare(metrics.blockedAtLoad, read)} of source` : 'Not loaded yet',
      tone: metrics.blockedAtLoad > 0 ? 'warning' : 'neutral',
    },
    {
      label: run.verificationStatus === 'verification-failed' ? 'Last match' : 'Matching',
      value: matching,
      detail: matchingDetail,
      tone: run.verificationStatus === 'passed' ? 'success' : 'neutral',
    },
  ]
}

function throughputFor(run: Run, eligible: number, validOutput: number): ThroughputRow[] {
  const read = run.metrics.recordsRead
  const afterTransform = run.status === 'transformed' || run.status === 'migrated'
  const loaded = run.status === 'migrated'
  const verified = run.verification && run.verificationStatus !== 'not-run' && run.verificationStatus !== 'verification-failed'
  return [
    { label: 'Records read', count: run.status === 'failed' ? null : read, share: run.status === 'failed' ? null : shareOf(read, read) },
    {
      label: 'Readiness eligible',
      count: run.status === 'failed' || run.status === 'created' ? null : eligible,
      share: run.status === 'failed' || run.status === 'created' ? null : shareOf(eligible, read),
    },
    {
      label: 'Valid output',
      count: afterTransform ? validOutput : null,
      share: afterTransform ? shareOf(validOutput, read) : null,
    },
    {
      label: 'Loaded',
      count: loaded ? run.metrics.loaded : null,
      share: loaded ? shareOf(run.metrics.loaded, read) : null,
    },
    {
      label: 'Matching',
      count: verified && run.verification ? run.verification.matching : null,
      share: verified && run.verification ? shareOf(run.verification.matching, read) : null,
    },
  ]
}

function ruleRows(issues: MigrationIssue[]): RuleRow[] {
  const groups = new Map<string, RuleRow>()
  for (const issue of issues) {
    const key = `${issue.phase}:${issue.checkId}`
    const existing = groups.get(key)
    if (existing) {
      existing.count += 1
    } else {
      groups.set(key, {
        phase: issue.phase,
        checkId: issue.checkId,
        description: issue.checkName,
        explanation: firstSentence(issue.explanation),
        count: 1,
      })
    }
  }
  return [...groups.values()]
}

function progressFor(run: Run, kind: SummaryKind, eligible: number) {
  const check = {
    label: 'Check data',
    state: run.status === 'failed' ? 'Stopped' : run.status === 'created' ? 'Not run' : run.status === 'readiness-blocked' ? 'Nothing eligible' : `${formatNumber(eligible)} eligible`,
    tone: run.status === 'failed' || run.status === 'readiness-blocked' ? 'blocked' as const : run.status === 'created' ? 'current' as const : 'done' as const,
  }
  const convertTone = run.status === 'migrated' || run.status === 'transformed'
    ? 'done' as const
    : run.status === 'ready-to-migrate'
      ? 'current' as const
      : 'pending' as const
  const verifyTone = kind === 'verify-failed'
    ? 'blocked' as const
    : kind === 'verified' || kind === 'differences'
      ? 'done' as const
      : run.status === 'migrated'
        ? 'current' as const
        : 'pending' as const
  return [
    check,
    {
      label: 'Convert and import',
      state: run.status === 'migrated'
        ? `${formatNumber(run.metrics.loaded)} moved`
        : run.status === 'transformed'
          ? 'Waiting to load'
          : run.status === 'ready-to-migrate'
            ? 'Next'
            : 'Not available',
      tone: convertTone,
    },
    {
      label: 'Verify results',
      state: kind === 'verify-failed'
        ? 'Could not finish'
        : kind === 'verified'
          ? 'Matched the imported records'
          : kind === 'differences'
            ? 'Differences'
            : run.status === 'migrated'
              ? 'Not run yet'
              : 'After import',
      tone: verifyTone,
    },
  ]
}

function firstSentence(text: string): string {
  const trimmed = text.trim()
  const end = trimmed.indexOf('. ')
  const sentence = end === -1 ? trimmed : trimmed.slice(0, end + 1)
  return sentence.length > 180 ? `${sentence.slice(0, 177)}…` : sentence
}

export function phaseLabel(phase: IssuePhase): string {
  return PHASE_LABELS[phase]
}
