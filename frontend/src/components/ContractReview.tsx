import { contractFieldLines } from '../presentation/contractFields'
import type { PresentationMode } from '../presentation/mode'
import type { TargetProfile } from '../types'

interface ContractReviewProps {
  profile: TargetProfile
  mode: PresentationMode
}

function ContractReview({ profile, mode }: ContractReviewProps) {
  const lines = contractFieldLines(profile, mode)
  return (
    <ul className="contract-review" aria-label={`${profile.name} fields`}>
      {lines.map((line) => (
        <li key={line.name}>
          <span className="contract-review__name">
            {line.title}
            {line.technicalName ? (
              <span className="mono contract-review__id">{line.technicalName}</span>
            ) : null}
          </span>
          <span className="contract-review__meta">{line.detail}</span>
        </li>
      ))}
    </ul>
  )
}

export default ContractReview
