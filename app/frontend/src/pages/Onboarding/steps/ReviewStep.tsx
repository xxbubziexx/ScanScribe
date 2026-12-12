import type { SourceMode } from '@/lib/onboarding'

interface ReviewStepProps {
  username: string
  ingestDir: string
  configPath: string
  sourceMode: SourceMode
  controllerUrl: string
  whisperModel: string
  device: 'cpu' | 'cuda'
  workers: number
  pipelineMode: 'full' | 'ner_only' | 'transcription_only'
  nerModelPath: string
  openrouterModel: string
  retentionDays: number
  setRetentionDays: (v: number) => void
  allowPublicRegistration: boolean
  setAllowPublicRegistration: (v: boolean) => void
  saving: boolean
  error: string
  onBack: () => void
  onApply: (restartIfNeeded: boolean) => void
}

export function ReviewStep({
  username,
  ingestDir,
  configPath,
  sourceMode,
  controllerUrl,
  whisperModel,
  device,
  workers,
  pipelineMode,
  nerModelPath,
  openrouterModel,
  retentionDays,
  setRetentionDays,
  allowPublicRegistration,
  setAllowPublicRegistration,
  saving,
  error,
  onBack,
  onApply,
}: ReviewStepProps) {
  const sourceLabels: Record<SourceMode, string> = {
    scanner_controller: `Scanner Controller (${controllerUrl})`,
    sdrtrunk: 'SDRTrunk',
    proscan_uniden: 'ProScan (Uniden)',
    custom: 'Custom / Remote Uploader',
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-white">Quick Configuration Overview</h2>
        <p className="mt-1 text-sm text-slate-400">
          Review your station profile before writing <code className="text-slate-300">{configPath}</code>. Every setting remains editable anytime in <strong className="text-slate-200">Settings</strong>.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="rounded-lg border border-white/10 bg-black/25 p-3.5 text-xs">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Account &amp; Access
          </p>
          <p className="mt-1.5 text-sm font-medium text-white">{username || 'Administrator'}</p>
          <p className="mt-0.5 text-slate-400">
            Public signup:{' '}
            <span className="text-slate-200">
              {allowPublicRegistration ? 'Open (non-admin accounts)' : 'Closed (admin creates users)'}
            </span>
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-black/25 p-3.5 text-xs">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Audio Source &amp; Ingest
          </p>
          <p className="mt-1.5 text-sm font-medium text-white">{sourceLabels[sourceMode]}</p>
          <p className="mt-0.5 truncate font-mono text-[11px] text-sky-300" title={ingestDir}>
            {ingestDir}
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-black/25 p-3.5 text-xs">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Whisper ASR &amp; Compute
          </p>
          <p className="mt-1.5 font-mono text-xs font-medium text-white">{whisperModel}</p>
          <p className="mt-0.5 text-slate-400">
            Device: <span className="uppercase text-slate-200">{device}</span> · Workers:{' '}
            <span className="text-slate-200">{workers}</span>
          </p>
        </div>

        <div className="rounded-lg border border-white/10 bg-black/25 p-3.5 text-xs">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Intelligence Pipeline
          </p>
          <p className="mt-1.5 text-sm font-medium text-white">
            {pipelineMode === 'full'
              ? 'Full Incident Tracker'
              : pipelineMode === 'ner_only'
                ? 'Local NER-Only'
                : 'Transcription Only'}
          </p>
          <p className="mt-0.5 truncate font-mono text-[11px] text-slate-400">
            {pipelineMode === 'transcription_only'
              ? 'NER & LLM routing disabled'
              : `${nerModelPath}${pipelineMode === 'full' ? ` · ${openrouterModel}` : ''}`}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 rounded-xl border border-white/10 bg-black/25 p-4 sm:grid-cols-2">
        <div>
          <label htmlFor="ob-retention" className="ss-form-label">
            Audio &amp; Log Retention
          </label>
          <select
            id="ob-retention"
            value={retentionDays}
            onChange={(e) => setRetentionDays(Number.parseInt(e.target.value, 10))}
            className="ss-input text-xs"
          >
            <option value={30}>30 days (Recommended default)</option>
            <option value={90}>90 days</option>
            <option value={365}>365 days</option>
            <option value={0}>Keep forever (0 = disabled)</option>
          </select>
        </div>

        <div className="flex items-center">
          <label className="flex items-start gap-2.5 text-xs text-slate-300 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={allowPublicRegistration}
              onChange={(e) => setAllowPublicRegistration(e.target.checked)}
              className="mt-0.5 rounded border-white/20 bg-black/40 text-indigo-500"
            />
            <span>
              <strong className="block text-white">Allow open public registration</strong>
              <span className="text-slate-400">
                Keep unchecked for private or LAN stations; add users manually in Settings → Users instead.
              </span>
            </span>
          </label>
        </div>
      </div>

      {error && <p className="ss-form-error">{error}</p>}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
        <button type="button" onClick={onBack} className="ss-btn-ghost">
          Back
        </button>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={saving}
            onClick={() => onApply(false)}
            className="ss-btn-ghost"
          >
            {saving ? 'Saving…' : 'Save & Launch'}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => onApply(true)}
            className="ss-btn-primary"
          >
            {saving ? 'Applying…' : 'Apply & Launch ScanScribe'}
          </button>
        </div>
      </div>
    </div>
  )
}
