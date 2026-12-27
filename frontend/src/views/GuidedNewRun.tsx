import { uploadLimitText } from '../presentation/sourceDiscovery'
import ConfigurationPanel from './ConfigurationPanel'
import MappingWorkspace from './MappingWorkspace'
import ContractReview from '../components/ContractReview'
import { CheckButton, DestinationMark, DiscoveryRegion, GuidancePanel, NameField, ProfileField, SampleFiles, SourceFileField, UploadMotif, type NewRunScreenProps } from './newRunShared'

function GuidedNewRun(screen: NewRunScreenProps) {
  const profile = screen.selectedProfile
  return (
    <div className="new-migration">
      <header className="nm-head">
        <p className="nm-kicker">
          <button
            type="button"
            className="nm-back"
            onClick={() => screen.onNavigate({ name: 'runs' })}
          >
            Back to migrations
          </button>
        </p>
        <h1>Start a new migration</h1>
        <p className="nm-purpose">
          Name the rehearsal, choose a synthetic CSV, match its columns, and
          check whether the records are ready.
        </p>
      </header>
      <div className="guided-upload">
        <section className="nm-panel nm-form decorated-panel">
          <UploadMotif />
          <div className="step-heading">
            <span>1</span>
            <div>
              <h2>Name and choose your file</h2>
              <p>Your selections stay in place when you change modes.</p>
            </div>
          </div>
          <div className="nm-form-grid">
            <NameField
              id={`${screen.baseId}-name`}
              label="Name this migration"
              value={screen.runName}
              placeholder="For example: Ward rehearsal"
              disabled={screen.submitting}
              onChange={screen.onRunName}
            />
            <SourceFileField
              id={`${screen.baseId}-file`}
              label="Source data file"
              screen={screen}
            />
            <DiscoveryRegion screen={screen} />
            <ProfileField
              id={`${screen.baseId}-profile`}
              label="Destination format"
              profiles={screen.profiles}
              profileId={screen.profileId}
              disabled={screen.submitting}
              onChange={screen.onProfileId}
            />
            {profile ? (
              <DestinationMark>
                <strong>Destination format</strong>
                <p>
                  {profile.name} {profile.version}
                  {' · '}
                  {profile.entity}
                  {' · destination contract.'}
                </p>
                <ContractReview profile={profile} mode="guided" />
              </DestinationMark>
            ) : null}
          </div>
          {screen.discovery.status === 'ready' ? (
            <MappingWorkspace
              mode="guided"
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
          <details className="nm-details">
            <summary>What the file needs</summary>
            <p>
              {uploadLimitText(screen.limits)} A structurally valid file can be previewed
              even when its column names are unfamiliar. Confirm a column match
              before checking, unless the columns already match the destination.
              A bad file stores no run.
            </p>
          </details>
          <CheckButton screen={screen} label="Check data" busyLabel="Checking data…" />
        </section>
        <aside className="nm-aside">
          <GuidancePanel />
          <SampleFiles
            title="Sample files"
            intro="Download a file, then choose it above. Choosing a sample here does not upload it. A stored test migration is labeled separately and replays a saved result."
          />
        </aside>
      </div>
    </div>
  )
}

export default GuidedNewRun
