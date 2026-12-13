import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuth } from '@/context/AuthContext'
import { useToast } from '@/context/ToastContext'
import { onboardingApi, type SourceMode } from '@/lib/onboarding'
import { errorMessage } from '@/types/api'
import { ScanScribeLogo } from '@/components/ui/ScanScribeLogo'
import { AccountStep } from './steps/AccountStep'
import { RadioSourceStep } from './steps/RadioSourceStep'
import { MetadataStep } from './steps/MetadataStep'
import { ModelsStep } from './steps/ModelsStep'
import { ReviewStep } from './steps/ReviewStep'

const STEP_LABELS = [
  'Account',
  'Radio Source',
  'Metadata',
  'Models & AI',
  'Review',
] as const

export function OnboardingPage() {
  const { user, token } = useAuth()
  const { addToast } = useToast()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const statusQuery = useQuery({
    queryKey: ['onboarding-status'],
    queryFn: () => onboardingApi.status(),
    retry: false,
  })

  const isAdmin = Boolean(token && user?.is_admin)
  const detailsQuery = useQuery({
    queryKey: ['onboarding-details'],
    queryFn: () => onboardingApi.details(),
    enabled: isAdmin,
    retry: false,
  })

  const [step, setStep] = useState<number>(1)
  const [hydrated, setHydrated] = useState(false)

  const [sourceMode, setSourceMode] = useState<SourceMode>('scanner_controller')
  const [controllerUrl, setControllerUrl] = useState('http://127.0.0.1:8080')
  const [customFilenameTemplate, setCustomFilenameTemplate] = useState(
    '{date}_{time}_{system}_{talkgroup}',
  )
  const [customTitleTemplate, setCustomTitleTemplate] = useState('{talkgroup}')

  const [whisperModel, setWhisperModel] = useState('scanscribe-public-safety-radio-v1.0.0')
  const [device, setDevice] = useState<'cpu' | 'cuda'>('cpu')
  const [workers, setWorkers] = useState<number>(4)
  const [pipelineMode, setPipelineMode] = useState<'full' | 'ner_only' | 'transcription_only'>('full')
  const [nerModelPath, setNerModelPath] = useState('./models/incident_NER_public-safety_v1.0.0')
  const [openrouterApiKey, setOpenrouterApiKey] = useState('')
  const [openrouterModel, setOpenrouterModel] = useState('google/gemini-2.5-flash')
  const [retentionDays, setRetentionDays] = useState<number>(30)
  const [allowPublicRegistration, setAllowPublicRegistration] = useState(false)

  const [saving, setSaving] = useState(false)
  const [applyError, setApplyError] = useState('')

  useEffect(() => {
    if (statusQuery.data?.claimed && isAdmin && step === 1 && statusQuery.data.needs_onboarding) {
      setStep(2)
    }
  }, [statusQuery.data?.claimed, statusQuery.data?.needs_onboarding, isAdmin, step])

  useEffect(() => {
    const d = detailsQuery.data
    if (!d || hydrated) return
    setWhisperModel(d.current_config.whisper_model || 'scanscribe-public-safety-radio-v1.0.0')
    setDevice(d.current_config.device || d.hardware.recommended_device)
    setWorkers(d.current_config.workers || d.hardware.recommended_workers)
    setPipelineMode(d.current_config.pipeline_mode || 'full')
    setNerModelPath(
      d.current_config.ner_model_path || './models/incident_NER_public-safety_v1.0.0',
    )
    setOpenrouterModel(d.current_config.openrouter_model || 'google/gemini-2.5-flash')
    setRetentionDays(d.current_config.retention_days ?? 30)
    setAllowPublicRegistration(Boolean(d.current_config.allow_public_registration))

    const savedSrc = d.saved_onboarding?.source_mode
    if (
      savedSrc === 'scanner_controller' ||
      savedSrc === 'sdrtrunk' ||
      savedSrc === 'proscan_uniden' ||
      savedSrc === 'custom'
    ) {
      setSourceMode(savedSrc)
    }
    const savedUrl = d.saved_onboarding?.scanner_controller_url
    if (typeof savedUrl === 'string' && savedUrl.trim()) {
      setControllerUrl(savedUrl)
    }
    setHydrated(true)
  }, [detailsQuery.data, hydrated])

  const handleSkip = async () => {
    try {
      await onboardingApi.skip()
      await queryClient.invalidateQueries({ queryKey: ['onboarding-status'] })
      addToast('Setup skipped. You can re-run it anytime in Settings.', 'info')
      navigate('/')
    } catch (err) {
      addToast(errorMessage(err, 'Failed to skip setup'), 'error')
    }
  }

  const handleApply = async (restartIfNeeded: boolean) => {
    setSaving(true)
    setApplyError('')
    try {
      const res = await onboardingApi.apply({
        source_mode: sourceMode,
        scanner_controller_url:
          sourceMode === 'scanner_controller' ? controllerUrl.trim() : undefined,
        custom_filename_template:
          sourceMode === 'custom' ? customFilenameTemplate.trim() : undefined,
        custom_title_template:
          sourceMode === 'custom' ? customTitleTemplate.trim() : undefined,
        whisper_model: whisperModel,
        device,
        workers,
        pipeline_mode: pipelineMode,
        ner_model_path: pipelineMode === 'transcription_only' ? undefined : nerModelPath,
        openrouter_api_key: openrouterApiKey.trim() || undefined,
        openrouter_model: openrouterModel.trim() || undefined,
        retention_days: retentionDays,
        allow_public_registration: allowPublicRegistration,
        restart_if_needed: restartIfNeeded,
      })

      await queryClient.invalidateQueries({ queryKey: ['onboarding-status'] })
      await queryClient.invalidateQueries({ queryKey: ['auth-registration-status'] })
      await queryClient.invalidateQueries({ queryKey: ['settings-config'] })

      if (res.restarting) {
        addToast('Setup saved. Restarting ScanScribe to load models…', 'warning')
        window.setTimeout(() => {
          window.location.assign('/app/')
        }, 3500)
        return
      }

      if (res.requires_restart) {
        addToast('Setup saved. Restart ScanScribe in Settings when ready to load new models.', 'warning')
      } else {
        addToast('ScanScribe setup saved and ready.', 'success')
      }
      navigate('/')
    } catch (err) {
      const msg = errorMessage(err, 'Failed applying onboarding configuration')
      setApplyError(msg)
      addToast(msg, 'error')
    } finally {
      setSaving(false)
    }
  }

  const details = detailsQuery.data
  const claimed = statusQuery.data?.claimed ?? false
  const minPasswordLen = statusQuery.data?.min_password_length ?? 8

  return (
    <div className="min-h-screen bg-[#0a0c12] px-4 py-8 text-slate-200">
      <div className="mx-auto w-full max-w-3xl space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-4">
            <ScanScribeLogo variant="hybrid" size={44} className="shrink-0" />
            <div>
              <p className="text-xs font-semibold uppercase tracking-widest text-indigo-400">
                ScanScribe Station Setup
              </p>
              <h1 className="mt-1 text-2xl font-bold tracking-tight text-white">
                First-Run Onboarding Wizard
              </h1>
            </div>
          </div>
          {isAdmin && (
            <button
              type="button"
              onClick={() => void handleSkip()}
              className="ss-btn-ghost text-xs"
            >
              Skip setup
            </button>
          )}
        </div>

        {/* Stepper */}
        <nav aria-label="Onboarding steps" className="grid grid-cols-5 gap-2">
          {STEP_LABELS.map((label, idx) => {
            const num = idx + 1
            const active = step === num
            const done = step > num
            const clickable = isAdmin && num >= 1 && (num <= step || Boolean(details))
            return (
              <button
                key={label}
                type="button"
                disabled={!clickable}
                onClick={() => clickable && setStep(num)}
                className={`flex flex-col items-start rounded-lg border px-3 py-2 text-left transition ${
                  active
                    ? 'border-indigo-500/70 bg-indigo-500/15 text-white'
                    : done
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                      : 'border-white/10 bg-white/[0.02] text-slate-500'
                } ${clickable ? 'cursor-pointer hover:border-white/30' : 'cursor-default'}`}
              >
                <span className="text-[10px] font-semibold uppercase tracking-wider">
                  Step {num}
                </span>
                <span className="mt-0.5 truncate text-xs font-medium">{label}</span>
              </button>
            )
          })}
        </nav>

        {/* Active Step Card */}
        <div className="rounded-2xl border border-white/10 bg-[#11141e] p-6 shadow-2xl shadow-black/50">
          {step === 1 && (
            <AccountStep
              claimed={claimed}
              minPasswordLength={minPasswordLen}
              onNext={() => setStep(2)}
            />
          )}

          {step >= 2 && !isAdmin && (
            <div className="space-y-4">
              <p className="text-sm text-amber-200">
                Sign in with an administrator account first to configure ScanScribe.
              </p>
              <button type="button" onClick={() => setStep(1)} className="ss-btn-primary">
                Return to Step 1
              </button>
            </div>
          )}

          {step >= 2 && isAdmin && detailsQuery.isLoading && (
            <p className="py-8 text-center text-sm text-slate-400">
              Loading station configuration and detected hardware…
            </p>
          )}

          {step >= 2 && isAdmin && detailsQuery.isError && (
            <p className="ss-form-error">
              {errorMessage(detailsQuery.error, 'Failed loading onboarding details')}
            </p>
          )}

          {step === 2 && isAdmin && details && (
            <RadioSourceStep
              sourceMode={sourceMode}
              setSourceMode={setSourceMode}
              controllerUrl={controllerUrl}
              setControllerUrl={setControllerUrl}
              ingestDir={details.ingest_dir}
              onBack={() => setStep(1)}
              onNext={() => setStep(3)}
            />
          )}

          {step === 3 && isAdmin && details && (
            <MetadataStep
              sourceMode={sourceMode}
              customFilenameTemplate={customFilenameTemplate}
              setCustomFilenameTemplate={setCustomFilenameTemplate}
              customTitleTemplate={customTitleTemplate}
              setCustomTitleTemplate={setCustomTitleTemplate}
              onBack={() => setStep(2)}
              onNext={() => setStep(4)}
            />
          )}

          {step === 4 && isAdmin && details && (
            <ModelsStep
              whisperCatalog={details.whisper_catalog}
              nerCatalog={details.ner_catalog}
              hardware={details.hardware}
              whisperModel={whisperModel}
              setWhisperModel={setWhisperModel}
              device={device}
              setDevice={setDevice}
              workers={workers}
              setWorkers={setWorkers}
              pipelineMode={pipelineMode}
              setPipelineMode={setPipelineMode}
              nerModelPath={nerModelPath}
              setNerModelPath={setNerModelPath}
              openrouterApiKey={openrouterApiKey}
              setOpenrouterApiKey={setOpenrouterApiKey}
              openrouterKeyConfigured={details.current_config.openrouter_key_configured}
              openrouterModel={openrouterModel}
              setOpenrouterModel={setOpenrouterModel}
              onBack={() => setStep(3)}
              onNext={() => setStep(5)}
            />
          )}

          {step === 5 && isAdmin && details && (
            <ReviewStep
              username={user?.username || ''}
              ingestDir={details.ingest_dir}
              configPath={details.config_path}
              sourceMode={sourceMode}
              controllerUrl={controllerUrl}
              whisperModel={whisperModel}
              device={device}
              workers={workers}
              pipelineMode={pipelineMode}
              nerModelPath={nerModelPath}
              openrouterModel={openrouterModel}
              retentionDays={retentionDays}
              setRetentionDays={setRetentionDays}
              allowPublicRegistration={allowPublicRegistration}
              setAllowPublicRegistration={setAllowPublicRegistration}
              saving={saving}
              error={applyError}
              onBack={() => setStep(4)}
              onApply={(restart) => void handleApply(restart)}
            />
          )}
        </div>
      </div>
    </div>
  )
}
