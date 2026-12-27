import ContractReview from './ContractReview'
import type { TargetProfile } from '../types'

interface ProfileDetailsProps {
  profile: TargetProfile
}

/**
 * Compact, read-only target-profile information. Rendered inside a collapsed
 * section so it stays available without competing with the main workflow.
 */
function ProfileDetails({ profile }: ProfileDetailsProps) {
  return (
    <>
      <dl className="definition-grid">
        <div className="definition-grid__row">
          <dt>Profile</dt>
          <dd>
            {profile.name} <code>{profile.version}</code>
          </dd>
        </div>
        <div className="definition-grid__row">
          <dt>Record type</dt>
          <dd>{profile.entity}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Matched on</dt>
          <dd>
            <code>{profile.keyField}</code>
          </dd>
        </div>
        <div className="definition-grid__row">
          <dt>Input contract</dt>
          <dd>{profile.inputContract}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Output contract</dt>
          <dd>{profile.outputContract}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Fields</dt>
          <dd>{profile.fieldCount}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Readiness checks</dt>
          <dd>{profile.readinessCheckCount}</dd>
        </div>
        <div className="definition-grid__row">
          <dt>Output checks</dt>
          <dd>{profile.outputCheckCount}</dd>
        </div>
      </dl>
      <ContractReview profile={profile} mode="professional" />
      <p className="collapsible__footnote">
        Target profiles are versioned files chosen by your team. They cannot be
        edited here.
      </p>
    </>
  )
}

export default ProfileDetails
