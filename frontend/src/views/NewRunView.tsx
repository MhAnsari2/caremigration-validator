import { useEffect, useId, useState, useSyncExternalStore } from 'react'
import {
  checkCompatibility,
  createConfiguration,
  discoverSource,
  duplicateConfiguration,
  getConfiguration,
  listConfigurations,
  reviewMapping,
  reviseConfiguration,
} from '../api/client'
import {
  draftFromDocument,
  draftIsUntouched,
  emptyDraft,
  mappingDocument,
  mappingDocumentsMatch,
  type MappingDraft,
} from '../presentation/mappingDraft'
import { createConfigurationSelection } from '../presentation/configurationSelection'
import { createMappingReviewSession } from '../presentation/mappingReviewSession'
import type { PresentationMode } from '../presentation/mode'
import { discoveryStatus, sourceContractFit } from '../presentation/sourceDiscovery'
import type {
  CompatibilityReport,
  ConfigurationDetail,
  ConfigurationSummary,
  ServiceMeta,
  TargetProfile,
  View,
} from '../types'
import GuidedNewRun from './GuidedNewRun'
import ProfessionalNewRun from './ProfessionalNewRun'
import { type DiscoveryPhase, type NewRunScreenProps } from './newRunShared'

interface NewRunViewProps {
  mode: PresentationMode
  profiles: TargetProfile[]
  limits: ServiceMeta
  onNavigate: (view: View) => void
  onCreate: (input: {
    name: string
    profileId: string
    file: File
    columnMapping?: ReturnType<typeof mappingDocument> | null
    configurationRevisionId?: string | null
    configurationConfirmed?: boolean
  }) => Promise<void>
}

function draftStamp(draft: MappingDraft, profile: TargetProfile | undefined): string {
  if (!profile) {
    return ''
  }
  return JSON.stringify(mappingDocument(draft, profile.id, profile.version))
}

function NewRunView({ mode, profiles, limits, onNavigate, onCreate }: NewRunViewProps) {
  const baseId = useId()
  const [runName, setRunName] = useState('')
  const [sourceFile, setSourceFile] = useState<File | null>(null)
  const [profileId, setProfileId] = useState(profiles[0]?.id ?? '')
  const [submitting, setSubmitting] = useState(false)
  const [createError, setCreateError] = useState<string | null>(null)
  const [discovery, setDiscovery] = useState<DiscoveryPhase>({ status: 'idle' })
  const [mappingDraft, setMappingDraft] = useState<MappingDraft>(() => emptyDraft(profiles[0]?.sourceFields ?? []))
  const [fileEpoch, setFileEpoch] = useState(0)
  const [mappingSession] = useState(() => createMappingReviewSession(reviewMapping))
  const [configurations, setConfigurations] = useState<ConfigurationSummary[] | null>(null)
  const [configurationDetail, setConfigurationDetail] = useState<ConfigurationDetail | null>(null)
  const [configurationError, setConfigurationError] = useState<string | null>(null)
  const [configurationNotice, setConfigurationNotice] = useState<string | null>(null)
  const [configurationName, setConfigurationName] = useState('')
  const [selectedConfigurationId, setSelectedConfigurationId] = useState<string | null>(null)
  const [selectedRevisionId, setSelectedRevisionId] = useState<string | null>(null)
  const [configurationSelection] = useState(() => createConfigurationSelection<CompatibilityReport>())
  const selectionSnapshot = useSyncExternalStore(
    configurationSelection.subscribe,
    configurationSelection.getSnapshot,
  )
  const [savingConfiguration, setSavingConfiguration] = useState(false)
  const [configurationToken, setConfigurationToken] = useState(0)
  const mappingSnapshot = useSyncExternalStore(mappingSession.subscribe, mappingSession.getSnapshot)

  const selectedProfile = profiles.find((profile) => profile.id === profileId) ?? profiles[0]

  useEffect(() => {
    if (!sourceFile) {
      return
    }
    const file = sourceFile
    let cancelled = false
    discoverSource(file).then(
      (report) => {
        if (!cancelled) {
          setDiscovery({ status: 'ready', report })
        }
      },
      (caught: unknown) => {
        if (!cancelled) {
          setDiscovery({
            status: 'error',
            message: caught instanceof Error ? caught.message : 'The source file could not be read.',
          })
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [sourceFile])

  useEffect(() => {
    if (!sourceFile || !selectedProfile || discovery.status !== 'ready') {
      mappingSession.schedule(null)
      return
    }
    const columnMapping = draftIsUntouched(mappingDraft)
      ? null
      : mappingDocument(mappingDraft, selectedProfile.id, selectedProfile.version)
    mappingSession.schedule({
      sourceKey: `${fileEpoch}:${selectedProfile.id}`,
      profileId: selectedProfile.id,
      file: sourceFile,
      columnMapping,
    })
  }, [sourceFile, selectedProfile, discovery.status, mappingDraft, fileEpoch, mappingSession])

  useEffect(() => {
    let cancelled = false
    listConfigurations().then(
      (list) => {
        if (!cancelled) {
          setConfigurations(list.items)
        }
      },
      (caught: unknown) => {
        if (!cancelled) {
          setConfigurationError(caught instanceof Error ? caught.message : 'Saved matches could not be loaded.')
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [configurationToken])

  useEffect(() => {
    if (!selectedConfigurationId) {
      return
    }
    let cancelled = false
    getConfiguration(selectedConfigurationId).then(
      (detail) => {
        if (cancelled) {
          return
        }
        setConfigurationDetail(detail)
        setSelectedRevisionId((current) => {
          if (current && detail.revisions.some((item) => item.id === current)) {
            return current
          }
          return detail.revisions[detail.revisions.length - 1]?.id ?? null
        })
      },
      (caught: unknown) => {
        if (!cancelled) {
          setConfigurationError(caught instanceof Error ? caught.message : 'The saved match could not be loaded.')
        }
      },
    )
    return () => {
      cancelled = true
    }
  }, [selectedConfigurationId, configurationToken])

  const mappingStamp = draftStamp(mappingDraft, selectedProfile)
  useEffect(() => {
    const ready = Boolean(
      selectedConfigurationId && selectedRevisionId && sourceFile && selectedProfile && discovery.status === 'ready',
    )
    if (!ready || !sourceFile || !selectedProfile || !selectedRevisionId || !selectedConfigurationId) {
      configurationSelection.observe(null)
      return
    }
    const file = sourceFile
    const configurationId = selectedConfigurationId
    const revisionId = selectedRevisionId
    const profileId = selectedProfile.id
    configurationSelection.observe(
      { fileEpoch, profileId, revisionId, mappingStamp },
      () => checkCompatibility({ configurationId, file, revisionId, profileId }),
    )
  }, [
    configurationSelection,
    discovery.status,
    fileEpoch,
    mappingStamp,
    selectedConfigurationId,
    selectedProfile,
    selectedRevisionId,
    sourceFile,
  ])

  function fieldNames(nextProfileId: string): string[] {
    return profiles.find((profile) => profile.id === nextProfileId)?.sourceFields
      ?? selectedProfile?.sourceFields
      ?? []
  }

  function onSelectFile(file: File | null) {
    setFileEpoch((epoch) => epoch + 1)
    mappingSession.invalidate('source')
    setSourceFile(file)
    setCreateError(null)
    setMappingDraft(emptyDraft(fieldNames(profileId)))
    setDiscovery(file ? { status: 'reading' } : { status: 'idle' })
  }

  function onProfileId(nextProfileId: string) {
    mappingSession.invalidate('source')
    configurationSelection.observe(null)
    setProfileId(nextProfileId)
    setCreateError(null)
    setMappingDraft(emptyDraft(fieldNames(nextProfileId)))
  }

  const fit = discovery.status === 'ready' && selectedProfile
    ? sourceContractFit(discovery.report.headers, selectedProfile.sourceFields)
    : null
  const hasName = runName.trim().length > 0
  const strictMatch = fit?.matches === true && draftIsUntouched(mappingDraft)
  const mappingAccepted = mappingSnapshot.review?.validation.accepted === true && !mappingSnapshot.reviewing
  const mappingState = discovery.status !== 'ready'
    ? 'idle'
    : mappingAccepted
      ? 'confirmed'
      : strictMatch
        ? 'strict'
        : 'needed'
  const activeDetail = selectedConfigurationId && configurationDetail?.id === selectedConfigurationId
    ? configurationDetail
    : null
  const shownCompatibility = selectionSnapshot.report
  const shownCompatibilityError = selectionSnapshot.error
  const checkingCompatibility = selectionSnapshot.checking
  const configurationConfirmed = selectionSnapshot.confirmed && shownCompatibility?.compatible === true
  const latestRevision = activeDetail && activeDetail.revisions.length > 0
    ? activeDetail.revisions[activeDetail.revisions.length - 1]
    : null
  const draftDocument = selectedProfile
    ? mappingDocument(mappingDraft, selectedProfile.id, selectedProfile.version)
    : null
  const revisionMatchesDraft = latestRevision !== null
    && draftDocument !== null
    && configurationName.trim() === latestRevision.name
    && mappingDocumentsMatch(draftDocument, latestRevision.columnMapping)
  const canSaveConfiguration = mappingAccepted
    && configurationName.trim().length > 0
    && discovery.status === 'ready'
    && !savingConfiguration
    && !submitting
  const canReviseConfiguration = canSaveConfiguration
    && selectedConfigurationId !== null
    && !revisionMatchesDraft
  const canCheck = hasName
    && sourceFile !== null
    && selectedProfile !== undefined
    && discovery.status === 'ready'
    && !submitting
    && (strictMatch || mappingAccepted)

  const screen: NewRunScreenProps = {
    mode,
    profiles,
    limits,
    runName,
    onRunName: setRunName,
    sourceFile,
    onSelectFile,
    profileId,
    onProfileId,
    selectedProfile,
    discovery,
    fit,
    mappingDraft,
    onMappingDraft: (draft) => {
      mappingSession.invalidate('draft')
      setMappingDraft(draft)
    },
    mappingReview: mappingSnapshot.review,
    mappingReviewError: mappingSnapshot.error,
    mappingReviewing: mappingSnapshot.reviewing,
    configurations,
    configurationDetail: activeDetail,
    configurationError,
    configurationNotice,
    configurationName,
    onConfigurationName: setConfigurationName,
    selectedConfigurationId,
    onSelectConfiguration: (id) => {
      setSelectedConfigurationId(id)
      setSelectedRevisionId(null)
      setConfigurationNotice(null)
      setConfigurationError(null)
    },
    selectedRevisionId,
    onSelectRevision: setSelectedRevisionId,
    compatibility: shownCompatibility,
    compatibilityError: shownCompatibilityError,
    checkingCompatibility,
    configurationConfirmed,
    onConfirmConfiguration: (confirmed) => {
      if (!confirmed || !selectedRevisionId || !selectedProfile) {
        configurationSelection.withdraw()
        return
      }
      if (!shownCompatibility?.compatible || !activeDetail) {
        return
      }
      const revision = activeDetail.revisions.find((item) => item.id === selectedRevisionId)
      if (!revision) {
        return
      }
      const nextDraft = draftFromDocument(revision.columnMapping, selectedProfile.sourceFields)
      mappingSession.invalidate('draft')
      setMappingDraft(nextDraft)
      configurationSelection.confirm({
        fileEpoch,
        profileId: selectedProfile.id,
        revisionId: selectedRevisionId,
        mappingStamp: draftStamp(nextDraft, selectedProfile),
      })
    },
    savingConfiguration,
    onSaveConfiguration: (action) => {
      void saveConfiguration(action)
    },
    canSaveConfiguration,
    canReviseConfiguration,
    submitting,
    createError,
    statusText: discoveryStatus({
      mode,
      hasName,
      hasFile: sourceFile !== null,
      phase: discovery.status,
      fit,
      mapping: mappingState,
      submitting,
    }),
    canCheck,
    onCheck: () => {
      void handleSubmit()
    },
    onNavigate,
    baseId,
  }

  async function handleSubmit() {
    if (!canCheck || !sourceFile || !selectedProfile) {
      return
    }
    setSubmitting(true)
    setCreateError(null)
    try {
      await onCreate({
        name: runName.trim(),
        profileId: selectedProfile.id,
        file: sourceFile,
        columnMapping: strictMatch
          ? null
          : mappingDocument(mappingDraft, selectedProfile.id, selectedProfile.version),
        configurationRevisionId: configurationConfirmed ? selectedRevisionId : null,
        configurationConfirmed,
      })
    } catch (caught) {
      setCreateError(caught instanceof Error ? caught.message : 'The source file could not be ingested.')
      setSubmitting(false)
    }
  }

  async function saveConfiguration(action: 'create' | 'revise' | 'duplicate') {
    if (!selectedProfile || discovery.status !== 'ready') {
      return
    }
    const trimmed = configurationName.trim()
    setSavingConfiguration(true)
    setConfigurationError(null)
    setConfigurationNotice(null)
    try {
      let detail: ConfigurationDetail
      if (action === 'duplicate') {
        if (!selectedConfigurationId || !selectedRevisionId) {
          return
        }
        const source = configurationDetail?.revisions.find((item) => item.id === selectedRevisionId)
        const copyName = trimmed && source && trimmed !== source.name
          ? trimmed
          : `Copy of ${source?.name ?? 'match'}`.slice(0, 120)
        detail = await duplicateConfiguration(selectedConfigurationId, {
          name: copyName,
          revisionId: selectedRevisionId,
        })
      } else {
        const input = {
          name: trimmed,
          sourceHeaders: discovery.report.headers,
          originalHeaders: discovery.report.originalHeaders,
          columnMapping: mappingDocument(mappingDraft, selectedProfile.id, selectedProfile.version),
        }
        detail = action === 'revise' && selectedConfigurationId
          ? await reviseConfiguration(selectedConfigurationId, input)
          : await createConfiguration(input)
      }
      const latest = detail.revisions[detail.revisions.length - 1]
      setConfigurationDetail(detail)
      setSelectedConfigurationId(detail.id)
      setSelectedRevisionId(latest?.id ?? null)
      setConfigurationName(latest?.name ?? trimmed)
      setConfigurationToken((current) => current + 1)
      setConfigurationNotice(action === 'duplicate'
        ? 'Saved a copy. Confirm it before using it with this file.'
        : action === 'revise'
          ? 'Saved a new version. The previous version is unchanged.'
          : 'Saved this match. Confirm it before using it with this file.')
    } catch (caught) {
      setConfigurationError(caught instanceof Error ? caught.message : 'The match could not be saved.')
    } finally {
      setSavingConfiguration(false)
    }
  }

  if (mode === 'professional') {
    return <ProfessionalNewRun {...screen} />
  }
  return <GuidedNewRun {...screen} />
}

export default NewRunView
