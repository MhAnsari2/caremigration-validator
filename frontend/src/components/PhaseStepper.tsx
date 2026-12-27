import type { RunStatus, VerificationStatus } from '../types'

interface PhaseStepperProps {
  runStatus: RunStatus
  verificationStatus: VerificationStatus
}

type StepState = 'done' | 'current' | 'pending' | 'blocked'

interface Step {
  id: string
  label: string
  state: StepState
}

function deriveSteps(
  runStatus: RunStatus,
  verificationStatus: VerificationStatus,
): Step[] {
  const readiness: StepState =
    runStatus === 'created'
      ? 'pending'
      : runStatus === 'failed'
        ? 'blocked'
        : 'done'

  const migration: StepState =
    runStatus === 'migrated'
      ? 'done'
      : runStatus === 'ready-to-migrate' || runStatus === 'transformed'
        ? 'current'
        : runStatus === 'readiness-blocked' || runStatus === 'failed'
          ? 'blocked'
          : 'pending'

  const verification: StepState =
    runStatus !== 'migrated'
      ? 'pending'
      : verificationStatus === 'not-run'
        ? 'current'
        : verificationStatus === 'verification-failed'
          ? 'blocked'
          : 'done'

  return [
    { id: 'readiness', label: 'Readiness', state: readiness },
    { id: 'migration', label: 'Migration', state: migration },
    { id: 'verification', label: 'Verification', state: verification },
  ]
}

function PhaseStepper({ runStatus, verificationStatus }: PhaseStepperProps) {
  const steps = deriveSteps(runStatus, verificationStatus)

  return (
    <ol className="stepper" aria-label="Migration progress">
      {steps.map((step, index) => (
        <li key={step.id} className={`stepper__item stepper__item--${step.state}`}>
          {index > 0 ? <span className="stepper__rule" aria-hidden="true" /> : null}
          <span className="stepper__marker" aria-hidden="true">
            {step.state === 'done' ? '✓' : index + 1}
          </span>
          <span className="stepper__label">{step.label}</span>
        </li>
      ))}
    </ol>
  )
}

export default PhaseStepper
