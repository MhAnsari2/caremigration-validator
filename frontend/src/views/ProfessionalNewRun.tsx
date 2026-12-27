import ContractReview from '../components/ContractReview'
import { uploadLimitText } from '../presentation/sourceDiscovery'
import ConfigurationPanel from './ConfigurationPanel'
import MappingWorkspace from './MappingWorkspace'
import { CheckButton, DiscoveryRegion, NameField, ProfileField, SampleFiles, SourceFileField, type NewRunScreenProps } from './newRunShared'

function ProfessionalNewRun(screen: NewRunScreenProps) {
  const profile = screen.selectedProfile
  return (
    <div className="new-migration new-migration--professional">
      <header className="nm-head nm-head-split">
        <div>
          <p className="nm-kicker">
            <button
              type="button"
              className="nm-back"
              onClick={() => screen.onNavigate({ name: 'runs' })}
            >
              Migration runs
            </button>
          </p>
          <h1>New migration run</h1>
          <p className="nm-purpose">
            Ingest one legacy source extract, preview its columns, confirm an
            explicit source-to-target mapping, and run deterministic
            source-readiness checks.
          </p>
        </div>
        {screen.sourceFile ? (
          <p className="nm-chip">File selected</p>
        ) : (
          <p className="nm-chip nm-chip-muted">No file selected</p>
        )}
      </header>
      <ol className="setup-steps" aria-label="Migration stages">
        <li className="is-active">
          <b>1</b>
          <span>Source extract</span>
        </li>
        <li>
          <b>2</b>
          <span>Readiness result</span>
        </li>
        <li>
          <b>3</b>
          <span>Migration</span>
        </li>
        <li>
          <b>4</b>
          <span>Verification</span>
        </li>
      </ol>
      <div className="setup-grid">
        <section className="nm-panel nm-form">
          <div className="step-heading">
            <span>1</span>
            <div>
              <h2>Source extract</h2>
              <p>Selected synthetic input for this run.</p>
            </div>
          </div>
          <NameField
            id={`${screen.baseId}-name`}
            label="Run name"
            value={screen.runName}
            placeholder="For example: Ward rehearsal"
            disabled={screen.submitting}
            onChange={screen.onRunName}
          />
          <SourceFileField
            id={`${screen.baseId}-file`}
            label="Legacy source extract"
            screen={screen}
          />
          <DiscoveryRegion screen={screen} />
          {screen.discovery.status === 'ready' ? (
            <MappingWorkspace
              mode="professional"
              baseId={screen.baseId}
              columns={screen.discovery.report.columns}
              review={screen.mappingReview}
              reviewError={screen.mappingReviewError}
              reviewing={screen.mappingReviewing}
              draft={screen.mappingDraft}
              disabled={screen.submitting}
              onDraft={screen.onMappingDraft}
            />
          ) : null}
          {screen.discovery.status === 'ready' ? <ConfigurationPanel screen={screen} /> : null}
          <p className="nm-footnote">{uploadLimitText(screen.limits)}</p>
          <CheckButton
            screen={screen}
            label="Run source-readiness checks"
            busyLabel="Running source-readiness checks…"
          />
        </section>
        <section className="nm-panel nm-contract">
          <div className="step-heading">
            <span>2</span>
            <div>
              <h2>Target profile / destination contract</h2>
              <p>Versioned contract used for readiness and transformation.</p>
            </div>
          </div>
          <ProfileField
            id={`${screen.baseId}-profile`}
            label="Profile"
            profiles={screen.profiles}
            profileId={screen.profileId}
            disabled={screen.submitting}
            onChange={screen.onProfileId}
          />
          {profile ? (
            <>
              <p className="nm-footnote">
                {profile.entity} · key <span className="mono">{profile.keyField}</span>
                {' · '}
                {profile.outputContract}
              </p>
              <ContractReview profile={profile} mode="professional" />
            </>
          ) : null}
          <p className="nm-footnote">
            A null character, a bad header, or an extra row is rejected and stores
            no run. Unfamiliar columns stay unmapped until each one is mapped or
            explicitly ignored. Suggestions are not applied automatically.
          </p>
        </section>
      </div>
      <SampleFiles
        title="Sample source files"
        intro="Handwritten synthetic examples with known outcomes. Download one, then choose it in the source extract. The download does not upload the file."
      />
    </div>
  )
}

export default ProfessionalNewRun
