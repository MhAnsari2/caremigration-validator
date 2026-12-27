import ExternalComparisonPanel from '../components/ExternalComparisonPanel'
import { useExternalComparison } from '../hooks/useExternalComparison'
import { buildSummary } from '../presentation/summaryModel'
import type { PresentationMode } from '../presentation/mode'
import type { SummaryAction } from '../presentation/summaryModel'
import GuidedSummary from './GuidedSummary'
import ProfessionalSummary from './ProfessionalSummary'
import type { AuditEvent, IssuePhase, MigrationIssue, Run, TargetProfile, View } from '../types'

interface RunSummaryViewProps {
  mode: PresentationMode
  run: Run
  issues: MigrationIssue[]
  profile: TargetProfile | null
  issuesLoading: boolean
  issuesError: string | null
  actionPending: boolean
  actionError: string | null
  onNavigate: (view: View) => void
  onVerify: (runId: string) => void
  onStartMigration: (runId: string) => void
  onExternalCompared: (run: Run) => void
  auditEvents: AuditEvent[]
  auditLoading: boolean
  auditError: string | null
}

function RunSummaryView({
  mode,
  run,
  issues,
  profile,
  issuesLoading,
  issuesError,
  actionPending,
  actionError,
  onNavigate,
  onVerify,
  onStartMigration,
  onExternalCompared,
  auditEvents,
  auditLoading,
  auditError,
}: RunSummaryViewProps) {
  const model = buildSummary(run, issuesLoading ? [] : issues, profile)
  const external = useExternalComparison(run, profile, onExternalCompared)
  const externalPanel = (
    <ExternalComparisonPanel
      mode={mode}
      run={run}
      profile={profile}
      issues={issues}
      onNavigate={onNavigate}
      state={external}
    />
  )
  const onPrimary = () => perform(model.primary, model.reviewPhase)
  const onSecondary = () => {
    if (model.secondary === 'review') perform('review', model.reviewPhase)
    else if (model.secondary === 'verify-again') perform('verify', model.reviewPhase)
    else if (model.secondary === 'new-run') perform('new-run', model.reviewPhase)
  }
  const onBack = () => onNavigate({ name: 'runs' })
  const onReview = () => onNavigate({ name: 'issues', runId: run.id, phase: model.reviewPhase })

  function perform(action: SummaryAction, phase: IssuePhase | undefined) {
    if (action === 'migrate' || action === 'load') {
      onStartMigration(run.id)
      return
    }
    if (action === 'verify') {
      onVerify(run.id)
      return
    }
    if (action === 'review') {
      onNavigate({ name: 'issues', runId: run.id, phase })
      return
    }
    if (action === 'new-run') {
      onNavigate({ name: 'new-run' })
      return
    }
    onNavigate({ name: 'runs' })
  }

  const shared = {
    run,
    profile,
    model,
    issuesLoading,
    issuesError,
    actionPending,
    actionError,
    auditEvents,
    auditLoading,
    auditError,
    onBack,
    onPrimary,
    onSecondary,
    externalPanel,
  }

  if (mode === 'professional') {
    return <ProfessionalSummary {...shared} onReview={onReview} />
  }
  return (
    <GuidedSummary
      {...shared}
      onReviewPhase={(phase) => onNavigate({ name: 'issues', runId: run.id, phase })}
    />
  )
}

export default RunSummaryView
