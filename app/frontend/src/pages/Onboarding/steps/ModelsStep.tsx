import type { HardwareSummary, NerModelOption, WhisperModelOption } from '@/lib/onboarding'

interface ModelsStepProps {
  whisperCatalog: WhisperModelOption[]
  nerCatalog: NerModelOption[]
  hardware: HardwareSummary
  whisperModel: string
  setWhisperModel: (v: string) => void
  device: 'cpu' | 'cuda'
  setDevice: (v: 'cpu' | 'cuda') => void
  workers: number
  setWorkers: (v: number) => void
  pipelineMode: 'full' | 'ner_only' | 'transcription_only'
  setPipelineMode: (v: 'full' | 'ner_only' | 'transcription_only') => void
  nerModelPath: string
  setNerModelPath: (v: string) => void
  openrouterApiKey: string
  setOpenrouterApiKey: (v: string) => void
  openrouterKeyConfigured: boolean
  openrouterModel: string
  setOpenrouterModel: (v: string) => void
  onBack: () => void
  onNext: () => void
}

const OPENROUTER_PRESETS = [
  'google/gemini-2.5-flash',
  'nvidia/nemotron-3.5-super-vl:free',
  'anthropic/claude-3.5-haiku',
]

export function ModelsStep({
  whisperCatalog,
  nerCatalog,
  hardware,
  whisperModel,
  setWhisperModel,
  device,
  setDevice,
  workers,
  setWorkers,
  pipelineMode,
  setPipelineMode,
  nerModelPath,
  setNerModelPath,
  openrouterApiKey,
  setOpenrouterApiKey,
  openrouterKeyConfigured,
  openrouterModel,
  setOpenrouterModel,
  onBack,
  onNext,
}: ModelsStepProps) {
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-white">Whisper ASR, NER &amp; Pipeline Mode</h2>
        <p className="mt-1 text-sm text-slate-400">
          Select speech-to-text and entity-extraction models. Models not yet cached in{' '}
          <code className="text-slate-300">models/</code> download automatically from Hugging Face when loaded.
        </p>
      </div>

      {/* Whisper Catalog */}
      <div className="space-y-2.5">
        <label className="ss-form-label">Whisper Speech-to-Text Model</label>
        <div className="grid grid-cols-1 gap-2.5">
          {whisperCatalog.map((m) => {
            const active = whisperModel === m.id
            return (
              <button
                key={m.id}
                type="button"
                onClick={() => setWhisperModel(m.id)}
                className={`rounded-lg border p-3.5 text-left transition cursor-pointer ${
                  active
                    ? 'border-indigo-500/70 bg-indigo-500/10'
                    : 'border-white/10 bg-white/[0.02] hover:border-white/25'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-white">{m.label}</span>
                  <div className="flex items-center gap-1.5">
                    {m.recommended && (
                      <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase text-indigo-300">
                        Recommended
                      </span>
                    )}
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        m.installed_locally
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-white/10 text-slate-400'
                      }`}
                    >
                      {m.installed_locally ? 'Installed' : 'Downloads on load'}
                    </span>
                  </div>
                </div>
                <p className="mt-1 text-xs text-slate-400">{m.description}</p>
                <p className="mt-1 font-mono text-[11px] text-slate-500">{m.repo_id}</p>
              </button>
            )
          })}
        </div>
      </div>

      {/* Compute & Workers */}
      <div className="grid grid-cols-1 gap-4 rounded-xl border border-white/10 bg-black/25 p-4 sm:grid-cols-2">
        <div>
          <span className="ss-form-label">Compute Device</span>
          <div className="mt-1 flex gap-2">
            {(['cpu', 'cuda'] as const).map((dev) => (
              <button
                key={dev}
                type="button"
                onClick={() => setDevice(dev)}
                className={`flex-1 rounded-md border px-3 py-2 text-xs font-semibold uppercase transition cursor-pointer ${
                  device === dev
                    ? 'border-indigo-500/70 bg-indigo-500/15 text-white'
                    : 'border-white/10 bg-white/[0.02] text-slate-400 hover:text-white'
                }`}
              >
                {dev === 'cuda' ? 'NVIDIA CUDA' : 'CPU'}
              </button>
            ))}
          </div>
          <p className="mt-1.5 text-[11px] text-slate-500">
            {hardware.cuda_available
              ? `Detected GPU: ${hardware.gpu_name || 'CUDA device'}`
              : `No CUDA GPU detected (${hardware.cpu_count} CPU threads available)`}
          </p>
        </div>

        <div>
          <label htmlFor="ob-workers" className="ss-form-label">
            Worker Threads
          </label>
          <input
            id="ob-workers"
            type="number"
            min={0}
            max={64}
            value={workers}
            onChange={(e) => setWorkers(Math.max(0, Number.parseInt(e.target.value || '0', 10) || 0))}
            className="ss-input text-xs"
          />
          <p className="mt-1.5 text-[11px] text-slate-500">
            Recommended for this machine: {hardware.recommended_workers} (0 = auto-detect all cores).
          </p>
        </div>
      </div>

      {/* Intelligence Pipeline Mode */}
      <div className="space-y-3">
        <label className="ss-form-label">Incident Intelligence Mode</label>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          {(
            [
              {
                id: 'full',
                title: 'Full Incident Tracker',
                desc: 'Local NER + OpenRouter LLM thread clustering & summaries.',
              },
              {
                id: 'ner_only',
                title: 'Local NER-Only',
                desc: 'ModernBERT entity & call classification with zero external API calls.',
              },
              {
                id: 'transcription_only',
                title: 'Transcription Only',
                desc: 'Whisper ASR + Silero VAD only (no NER or LLM routing).',
              },
            ] as const
          ).map((mode) => {
            const active = pipelineMode === mode.id
            return (
              <button
                key={mode.id}
                type="button"
                onClick={() => setPipelineMode(mode.id)}
                className={`rounded-lg border p-3 text-left transition cursor-pointer ${
                  active
                    ? 'border-indigo-500/70 bg-indigo-500/10'
                    : 'border-white/10 bg-white/[0.02] hover:border-white/25'
                }`}
              >
                <p className="text-xs font-semibold text-white">{mode.title}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{mode.desc}</p>
              </button>
            )
          })}
        </div>
      </div>

      {/* NER Selection */}
      {pipelineMode !== 'transcription_only' && (
        <div className="space-y-2.5">
          <label className="ss-form-label">Public Safety NER Model</label>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {nerCatalog.map((ner) => {
              const active = nerModelPath === ner.local_path || nerModelPath === ner.repo_id
              return (
                <button
                  key={ner.id}
                  type="button"
                  onClick={() => setNerModelPath(ner.local_path)}
                  className={`rounded-lg border p-3 text-left transition cursor-pointer ${
                    active
                      ? 'border-indigo-500/70 bg-indigo-500/10'
                      : 'border-white/10 bg-white/[0.02] hover:border-white/25'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-xs font-semibold text-white">{ner.label}</span>
                    {ner.recommended && (
                      <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-indigo-300">
                        Default
                      </span>
                    )}
                    {ner.legacy && (
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-400">
                        Legacy
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{ner.description}</p>
                  <p className="mt-1 font-mono text-[10px] text-slate-500">
                    {ner.repo_id} · {ner.installed_locally ? 'Installed' : 'Downloads on load'}
                  </p>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* OpenRouter Settings */}
      {pipelineMode === 'full' && (
        <div className="grid grid-cols-1 gap-3 rounded-xl border border-white/10 bg-black/25 p-4 sm:grid-cols-2">
          <div>
            <label htmlFor="ob-or-key" className="ss-form-label">
              OpenRouter API Key
            </label>
            <input
              id="ob-or-key"
              type="password"
              value={openrouterApiKey}
              onChange={(e) => setOpenrouterApiKey(e.target.value)}
              className="ss-input font-mono text-xs"
              placeholder={
                openrouterKeyConfigured
                  ? 'Already configured (leave blank to keep)'
                  : 'sk-or-v1-... (optional, can add later)'
              }
            />
          </div>
          <div>
            <label htmlFor="ob-or-model" className="ss-form-label">
              OpenRouter Routing Model
            </label>
            <input
              id="ob-or-model"
              type="text"
              list="ob-or-presets"
              value={openrouterModel}
              onChange={(e) => setOpenrouterModel(e.target.value)}
              className="ss-input font-mono text-xs"
            />
            <datalist id="ob-or-presets">
              {OPENROUTER_PRESETS.map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
          </div>
        </div>
      )}

      <div className="flex items-center justify-between pt-2">
        <button type="button" onClick={onBack} className="ss-btn-ghost">
          Back
        </button>
        <button type="button" onClick={onNext} className="ss-btn-primary">
          Continue to Review
        </button>
      </div>
    </div>
  )
}
