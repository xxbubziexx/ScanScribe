import { type ChangeEvent, useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useToast } from '@/context/ToastContext'
import { InfoTooltip } from '@/components/ui/InfoTooltip'
import { errorMessage } from '@/types/api'
import {
  settingsApi,
  type FieldPolicy,
  type FileMetadataConfig,
  type MetadataMatchMode,
  type MetadataProfile,
  type MetadataSourceKind,
  type MetadataTestResponse,
} from '@/lib/settings'

const SAMPLE_FILENAMES = [
  {
    label: 'SDRTrunk MOSWIN',
    filename: '20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3',
  },
  {
    label: 'ProScan Timestamped',
    filename: '5-23-50 PM 11-25-26 Law 1- Dispatch 1 [Farmington PD].mp3',
  },
] as const

type PolicyPreset = 'minimal' | 'trunking' | 'full'

function applyPresetToFields(
  current: Record<string, FieldPolicy>,
  preset: PolicyPreset,
  coreKeys: Set<string>,
): Record<string, FieldPolicy> {
  const next: Record<string, FieldPolicy> = {}
  for (const [key, policy] of Object.entries(current)) {
    if (preset === 'minimal') {
      const keep = key === 'radio_id' || key === 'radio_alias' || key === 'system_name'
      next[key] = {
        store: keep,
        show_in_ui: keep,
        export_csv: key === 'radio_id' || key === 'radio_alias',
        send_to_llm: key === 'radio_id' || key === 'radio_alias',
      }
    } else if (preset === 'trunking') {
      const isCore = coreKeys.has(key)
      const isExtraKeep = key === 'digital_status' || key === 'tone' || key === 'dmr_slot'
      next[key] = {
        store: isCore || isExtraKeep,
        show_in_ui: isCore || isExtraKeep,
        export_csv: isCore,
        send_to_llm: key === 'radio_id' || key === 'radio_alias' || key === 'system_name' || key === 'tgid',
      }
    } else {
      next[key] = {
        ...policy,
        store: true,
        show_in_ui: true,
        export_csv: true,
        send_to_llm: coreKeys.has(key),
      }
    }
  }
  return next
}

export function MetadataSettingsPanel() {
  const { addToast } = useToast()
  const queryClient = useQueryClient()

  const configQuery = useQuery({
    queryKey: ['settings-metadata'],
    queryFn: () => settingsApi.getMetadataConfig(),
    staleTime: 30_000,
  })

  const [draft, setDraft] = useState<FileMetadataConfig | null>(null)
  const [selectedProfileId, setSelectedProfileId] = useState<string>('')
  const [dirty, setDirty] = useState(false)

  // Live Sample Tester state
  const [sampleFilename, setSampleFilename] = useState<string>(SAMPLE_FILENAMES[0].filename)
  const [sampleFile, setSampleFile] = useState<File | null>(null)
  const [testResult, setTestResult] = useState<MetadataTestResponse | null>(null)
  const [testError, setTestError] = useState<string | null>(null)

  useEffect(() => {
    if (configQuery.data?.config) {
      setDraft(configQuery.data.config)
      setSelectedProfileId((prev) =>
        configQuery.data.config.profiles.some((p) => p.id === prev)
          ? prev
          : configQuery.data.config.profiles[0]?.id ?? '',
      )
      setDirty(false)
    }
  }, [configQuery.data])

  const saveMutation = useMutation({
    mutationFn: (cfg: FileMetadataConfig) => settingsApi.saveMetadataConfig(cfg),
    onSuccess: (res) => {
      setDraft(res.config)
      setDirty(false)
      void queryClient.invalidateQueries({ queryKey: ['settings-metadata'] })
      void queryClient.invalidateQueries({ queryKey: ['metadata-ui-policy'] })
      addToast('File metadata configuration saved (live hot-reload applied)', 'success')
    },
    onError: (err: unknown) => addToast(errorMessage(err, 'Failed to save metadata config'), 'error'),
  })

  const resetMutation = useMutation({
    mutationFn: () => settingsApi.resetMetadataConfig(),
    onSuccess: (res) => {
      setDraft(res.config)
      setDirty(false)
      void queryClient.invalidateQueries({ queryKey: ['settings-metadata'] })
      void queryClient.invalidateQueries({ queryKey: ['metadata-ui-policy'] })
      addToast('File metadata configuration reset to defaults', 'success')
    },
    onError: (err: unknown) => addToast(errorMessage(err, 'Reset failed'), 'error'),
  })

  const testMutation = useMutation({
    mutationFn: (payload: { file?: File | null; filename?: string; config?: FileMetadataConfig }) =>
      settingsApi.testMetadataConfig(payload),
    onSuccess: (res) => {
      setTestError(null)
      setTestResult(res)
    },
    onError: (err: unknown) => {
      setTestResult(null)
      setTestError(errorMessage(err, 'Metadata test failed'))
    },
  })

  if (configQuery.isLoading || !draft || !configQuery.data) {
    return (
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-5">
        <p className="text-sm text-gray-400">Loading file metadata configuration…</p>
      </section>
    )
  }

  if (configQuery.isError) {
    return (
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-5">
        <p className="ss-form-error" role="alert">
          {errorMessage(configQuery.error, 'Failed to load metadata settings')}
        </p>
      </section>
    )
  }

  const catalog = configQuery.data.field_catalog
  const coreKeys = new Set(catalog.filter((f) => f.core).map((f) => f.key))
  const coreCatalog = catalog.filter((f) => f.core)
  const extraCatalog = catalog.filter((f) => !f.core)
  const placeholderTokens = configQuery.data.placeholder_tokens
  const proscanTokens = configQuery.data.proscan_tokens

  const updateDraft = (updater: (prev: FileMetadataConfig) => FileMetadataConfig) => {
    setDraft((prev) => (prev ? updater(prev) : prev))
    setDirty(true)
  }

  const updateProfile = (profileId: string, patch: Partial<MetadataProfile>) => {
    updateDraft((prev) => ({
      ...prev,
      profiles: prev.profiles.map((p) => (p.id === profileId ? { ...p, ...patch } : p)),
    }))
  }

  const moveProfile = (index: number, delta: -1 | 1) => {
    const nextIdx = index + delta
    if (nextIdx < 0 || nextIdx >= draft.profiles.length) return
    updateDraft((prev) => {
      const next = [...prev.profiles]
      const [item] = next.splice(index, 1)
      next.splice(nextIdx, 0, item)
      return { ...prev, profiles: next }
    })
  }

  const addCustomProfile = () => {
    const id = `custom_${Date.now().toString(36)}`
    const newProfile: MetadataProfile = {
      id,
      name: 'Custom Recorder Profile',
      enabled: true,
      builtin: false,
      match_mode: 'filename_regex',
      match_pattern: '',
      sources: ['pros', 'tags', 'filename'],
      filename_template: '{date}_{time}_{system}_{channel}_U{radio_id}',
      tag_mappings: {},
      talkgroup_template: '',
    }
    updateDraft((prev) => ({ ...prev, profiles: [newProfile, ...prev.profiles] }))
    setSelectedProfileId(id)
  }

  const deleteProfile = (profileId: string) => {
    updateDraft((prev) => {
      const remaining = prev.profiles.filter((p) => p.id !== profileId)
      if (selectedProfileId === profileId) {
        setSelectedProfileId(remaining[0]?.id ?? '')
      }
      return { ...prev, profiles: remaining }
    })
  }

  const activeProfile =
    draft.profiles.find((p) => p.id === selectedProfileId) ?? draft.profiles[0] ?? null

  const insertTokenIntoProfile = (token: string, target: 'filename_template' | 'talkgroup_template') => {
    if (!activeProfile) return
    const current = activeProfile[target] || ''
    const sep = current && !current.endsWith('_') && !current.endsWith(' ') && !current.endsWith('-') ? '_' : ''
    updateProfile(activeProfile.id, {
      [target]: target === 'filename_template' ? `${current}${sep}${token}` : `${current ? `${current} ` : ''}${token}`,
    })
  }

  const toggleSource = (profile: MetadataProfile, source: MetadataSourceKind) => {
    const exists = profile.sources.includes(source)
    if (exists && profile.sources.length <= 1) return
    const nextSources = exists
      ? profile.sources.filter((s) => s !== source)
      : [...profile.sources, source]
    updateProfile(profile.id, { sources: nextSources })
  }

  const togglePolicyFlag = (fieldKey: string, flag: keyof FieldPolicy) => {
    updateDraft((prev) => {
      const current = prev.fields[fieldKey] ?? {
        store: false,
        show_in_ui: false,
        export_csv: false,
        send_to_llm: false,
      }
      const nextPolicy = { ...current, [flag]: !current[flag] }
      if (flag === 'store' && !nextPolicy.store) {
        nextPolicy.show_in_ui = false
        nextPolicy.export_csv = false
        nextPolicy.send_to_llm = false
      }
      if (flag !== 'store' && nextPolicy[flag]) {
        nextPolicy.store = true
      }
      return { ...prev, fields: { ...prev.fields, [fieldKey]: nextPolicy } }
    })
  }

  const onSampleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0] ?? null
    setSampleFile(f)
    if (f) {
      setSampleFilename(f.name)
    }
  }

  const runLiveTest = () => {
    testMutation.mutate({
      file: sampleFile,
      filename: sampleFilename,
      config: draft,
    })
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Header & Hot-reload Save Bar */}
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="ss-db-title mb-0">File Metadata &amp; Unit ID Engine</h2>
              <span className="rounded-sm border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase text-emerald-300">
                Hot Reload
              </span>
              <InfoTooltip
                label="Info: Hot Reload & Storage"
                title="Hot Reload & Read-Only Audio"
                content="Saving writes this config to SQLite (system_settings) and reloads the parser immediately with no Whisper or CUDA restart. ScanScribe only reads metadata from incoming files and stores results in SQLite — it never modifies audio files."
              />
              {dirty ? (
                <span className="rounded-sm border border-amber-500/35 bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
                  Unsaved changes
                </span>
              ) : null}
            </div>
            <p className="mt-1 text-xs text-gray-400">
              Configure ordered recorder profiles (ProScan / Scanner_Controller <code className="text-sky-300">pros</code> chunks, SDRTrunk placeholders, ID3/WAV tags) and pick which fields ScanScribe stores, displays, exports, or passes to the Events LLM. Applies immediately without restarting Whisper.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="ss-ghost-sm"
              disabled={resetMutation.isPending}
              onClick={() => {
                if (window.confirm('Reset all file metadata profiles and field policies to defaults?')) {
                  resetMutation.mutate()
                }
              }}
            >
              {resetMutation.isPending ? 'Resetting…' : 'Reset Defaults'}
            </button>
            <button
              type="button"
              className="ss-btn-primary"
              disabled={saveMutation.isPending || !dirty}
              onClick={() => saveMutation.mutate(draft)}
            >
              {saveMutation.isPending ? 'Saving…' : 'Save Metadata Config'}
            </button>
          </div>
        </div>
      </section>

      {/* Live Sample Tester */}
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-1.5">
              <h3 className="text-sm font-semibold text-slate-100">Live Sample Tester</h3>
              <InfoTooltip
                label="Info: Live Sample Tester"
                title="Dry-Run Extraction Preview"
                content="Runs your current unsaved draft profiles and field policies against the backend extractor without saving config or writing to the database."
              />
            </div>
            <p className="text-xs text-gray-400">
              Test your unsaved profiles and field toggles against a sample recording or filename string before saving.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {SAMPLE_FILENAMES.map((s) => (
              <button
                key={s.label}
                type="button"
                className="rounded-sm border border-[#273045] bg-[#101521] px-2 py-1 text-[11px] text-slate-300 hover:border-sky-500/40 hover:text-sky-200 cursor-pointer"
                onClick={() => {
                  setSampleFile(null)
                  setSampleFilename(s.filename)
                }}
              >
                Sample: {s.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[16rem] flex-1">
            <div className="mb-1 flex items-center gap-1.5">
              <label className="ss-form-label mb-0" htmlFor="meta-test-filename">
                Sample Filename
              </label>
              <InfoTooltip
                label="Info: Sample Filename"
                title="Filename Template Matching"
                content="Matches against the filename stem (without extension) unless your filename template includes an explicit extension like .mp3 or .wav."
              />
            </div>
            <input
              id="meta-test-filename"
              type="text"
              className="ss-input font-mono text-xs"
              placeholder="e.g. 20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3"
              value={sampleFilename}
              onChange={(e) => setSampleFilename(e.target.value)}
            />
          </div>
          <div>
            <div className="mb-1 flex items-center gap-1.5">
              <label className="ss-form-label mb-0" htmlFor="meta-test-file">
                Audio File (Optional)
              </label>
              <InfoTooltip
                label="Info: Audio File Upload"
                title="Embedded Binary & ID3 Inspection"
                content="Upload a real .mp3 or .wav file (max 25 MB) to inspect embedded ProScan/Scanner_Controller binary pros chunks and ID3/RIFF container tags alongside the filename. Discarded immediately after testing."
              />
            </div>
            <input
              id="meta-test-file"
              type="file"
              accept=".mp3,.wav,.m4a,.ogg,.flac"
              className="block max-w-[14rem] text-xs text-gray-300 file:mr-2 file:rounded-sm file:border file:border-white/15 file:bg-[#141926] file:px-2.5 file:py-1 file:text-xs file:text-slate-200 hover:file:border-sky-500/40"
              onChange={onSampleFileChange}
            />
          </div>
          <button
            type="button"
            className="ss-btn-primary h-9 px-4 text-xs cursor-pointer"
            disabled={testMutation.isPending}
            onClick={runLiveTest}
          >
            {testMutation.isPending ? 'Testing…' : 'Test Extraction'}
          </button>
        </div>

        {sampleFile ? (
          <div className="mt-2 flex items-center gap-2 text-xs text-sky-300">
            <span>Attached file: {sampleFile.name} ({(sampleFile.size / 1024).toFixed(1)} KB)</span>
            <button
              type="button"
              className="text-gray-400 hover:text-white underline cursor-pointer"
              onClick={() => setSampleFile(null)}
            >
              Clear file
            </button>
          </div>
        ) : null}

        {testError ? (
          <p className="ss-form-error mt-3" role="alert">
            {testError}
          </p>
        ) : null}

        {testResult ? (
          <div className="mt-4 grid gap-3 lg:grid-cols-3">
            <div className="rounded-sm border border-white/10 bg-black/30 p-3">
              <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-gray-400">
                <span>1. Matched Profile</span>
                <InfoTooltip
                  label="Info: Matched Profile"
                  title="Matched Profile & Canonical Fields"
                  content="First enabled recorder profile whose match condition succeeded, plus all canonical fields merged across its enabled sources before Field Policy filtering."
                />
              </div>
              <div className="text-xs font-semibold text-sky-300">
                {testResult.matched_profile_name ?? 'None (Fallback)'}
              </div>
              <div className="mt-0.5 font-mono text-[11px] text-gray-500">
                id={testResult.matched_profile_id ?? '—'}
              </div>
              <div className="mt-2 text-[10px] font-semibold uppercase tracking-wider text-gray-500">
                Resolved Canonical Fields
              </div>
              <pre className="mt-1 max-h-40 overflow-auto font-mono text-[11px] text-slate-300">
                {JSON.stringify(testResult.resolved_fields, null, 2)}
              </pre>
            </div>

            <div className="rounded-sm border border-white/10 bg-black/30 p-3">
              <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-gray-400">
                <span>2. Raw Sources Found</span>
                <InfoTooltip
                  label="Info: Raw Sources Found"
                  title="Unmerged Per-Source Extraction"
                  content="Shows raw extracted fields found separately in binary pros chunks, Mutagen ID3/WAV tags, and filename template matching — useful for diagnosing missing tags or regex mismatches."
                />
              </div>
              <pre className="max-h-56 overflow-auto font-mono text-[11px] text-amber-200/90">
                {JSON.stringify(testResult.raw_sources, null, 2)}
              </pre>
            </div>

            <div className="rounded-sm border border-white/10 bg-black/30 p-3">
              <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-gray-400">
                <span>3. Final DB Record Preview</span>
                <InfoTooltip
                  label="Info: Final DB Record Preview"
                  title="SQLite Persistence Preview"
                  content="Exact indexed columns and opt-in extra_metadata JSON that will be written to log_entries after applying your current Store in DB field toggles."
                />
              </div>
              <pre className="max-h-56 overflow-auto font-mono text-[11px] text-emerald-300">
                {JSON.stringify(testResult.db_preview, null, 2)}
              </pre>
            </div>
          </div>
        ) : null}
      </section>

      {/* Recorder Profiles & Placeholder Editor */}
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-1.5">
              <h3 className="text-sm font-semibold text-slate-100">Recorder Profiles (Ordered Top-to-Bottom)</h3>
              <InfoTooltip
                label="Info: Recorder Profiles"
                title="Priority Order"
                content="Profiles are evaluated top-to-bottom and the first enabled match wins. Place specific rules (has binary pros chunk, filename regex) above catch-all 'Always match' fallback profiles."
              />
            </div>
            <p className="text-xs text-gray-400">
              ScanScribe evaluates enabled profiles in order and uses the first matching profile.
            </p>
          </div>
          <button
            type="button"
            className="ss-btn-primary h-8 px-3 text-xs cursor-pointer"
            onClick={addCustomProfile}
          >
            + Add Custom Profile
          </button>
        </div>

        <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
          {/* Left list */}
          <div className="space-y-1.5">
            {draft.profiles.map((prof, idx) => {
              const selected = activeProfile?.id === prof.id
              return (
                <div
                  key={prof.id}
                  onClick={() => setSelectedProfileId(prof.id)}
                  className={`flex items-center justify-between gap-2 rounded-sm border px-2.5 py-2 text-xs transition cursor-pointer ${
                    selected
                      ? 'border-sky-500/50 bg-sky-500/10 text-white'
                      : 'border-white/10 bg-black/25 text-slate-300 hover:border-white/25'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[10px] text-gray-500">#{idx + 1}</span>
                      <span className={`truncate font-semibold ${prof.enabled ? '' : 'line-through text-gray-500'}`}>
                        {prof.name}
                      </span>
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-gray-500">
                      {prof.match_mode}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] text-gray-300 hover:text-white disabled:opacity-30 cursor-pointer"
                      disabled={idx === 0}
                      onClick={() => moveProfile(idx, -1)}
                      title="Move priority up"
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] text-gray-300 hover:text-white disabled:opacity-30 cursor-pointer"
                      disabled={idx === draft.profiles.length - 1}
                      onClick={() => moveProfile(idx, 1)}
                      title="Move priority down"
                    >
                      ↓
                    </button>
                  </div>
                </div>
              )
            })}
          </div>

          {/* Active profile editor */}
          {activeProfile ? (
            <div className="space-y-3 rounded-sm border border-white/10 bg-black/25 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2.5">
                <div className="flex flex-wrap items-center gap-3">
                  <input
                    type="text"
                    aria-label="Profile name"
                    className="ss-input h-8 w-56 text-xs font-semibold"
                    value={activeProfile.name}
                    onChange={(e) => updateProfile(activeProfile.id, { name: e.target.value })}
                  />
                  <label className="flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      className="h-3.5 w-3.5 accent-emerald-500"
                      checked={activeProfile.enabled}
                      onChange={(e) => updateProfile(activeProfile.id, { enabled: e.target.checked })}
                    />
                    <span>Enabled</span>
                  </label>
                </div>
                {!activeProfile.builtin ? (
                  <button
                    type="button"
                    className="ss-btn-danger-soft h-7 px-2.5 text-xs"
                    onClick={() => deleteProfile(activeProfile.id)}
                  >
                    Delete Profile
                  </button>
                ) : (
                  <span className="font-mono text-[10px] uppercase text-gray-500">Built-in</span>
                )}
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <div className="mb-1 flex items-center gap-1.5">
                    <label className="ss-form-label mb-0" htmlFor="prof-match-mode">
                      Match Condition
                    </label>
                    <InfoTooltip
                      label="Info: Match Condition"
                      title="When This Profile Applies"
                      content="has_pros detects ProScan / Scanner_Controller binary pros chunks; filename_regex tests a Python regex against the filename (e.g. SDRTrunk _TO_..._FROM_...); always acts as a catch-all fallback."
                    />
                  </div>
                  <select
                    id="prof-match-mode"
                    className="ss-select h-8 text-xs"
                    value={activeProfile.match_mode}
                    onChange={(e) =>
                      updateProfile(activeProfile.id, {
                        match_mode: e.target.value as MetadataMatchMode,
                      })
                    }
                  >
                    <option value="has_pros">Has binary pros chunk (ProScan / Scanner_Controller)</option>
                    <option value="filename_regex">Filename matches regex</option>
                    <option value="always">Always match (fallback)</option>
                  </select>
                </div>

                <div>
                  <div className="mb-1 flex items-center gap-1.5">
                    <label className="ss-form-label mb-0" htmlFor="prof-match-pattern">
                      Match Regex
                    </label>
                    <InfoTooltip
                      label="Info: Match Regex"
                      title="Filename Filter Pattern"
                      content="Standard Python regex searched against the incoming filename. Only active when Match Condition is set to 'Filename matches regex'."
                    />
                  </div>
                  <input
                    id="prof-match-pattern"
                    type="text"
                    disabled={activeProfile.match_mode !== 'filename_regex'}
                    className="ss-input h-8 font-mono text-xs disabled:opacity-40"
                    placeholder="(?:^|_)TO_[^_]+_FROM_[^_]+"
                    value={activeProfile.match_pattern}
                    onChange={(e) => updateProfile(activeProfile.id, { match_pattern: e.target.value })}
                  />
                </div>
              </div>

              <div>
                <div className="mb-1 flex items-center gap-1.5">
                  <span className="ss-form-label mb-0">Enabled Sources (Precedence Order)</span>
                  <InfoTooltip
                    label="Info: Enabled Sources"
                    title="Source Merge Precedence"
                    content="Reads selected sources (binary pros chunk, Mutagen ID3/WAV container tags, filename template). Earlier sources in the list take priority; later sources fill in any missing fields."
                  />
                </div>
                <div className="flex flex-wrap gap-3 text-xs text-slate-300">
                  {(['pros', 'tags', 'filename'] as MetadataSourceKind[]).map((src) => (
                    <label key={src} className="flex items-center gap-1.5 cursor-pointer">
                      <input
                        type="checkbox"
                        className="h-3.5 w-3.5 accent-sky-500"
                        checked={activeProfile.sources.includes(src)}
                        onChange={() => toggleSource(activeProfile, src)}
                      />
                      <span className="font-mono">
                        {src === 'pros' ? 'pros chunk' : src === 'tags' ? 'ID3 / WAV tags' : 'Filename template'}
                      </span>
                    </label>
                  ))}
                </div>
              </div>

              <div>
                <div className="mb-1 flex items-center gap-1.5">
                  <label className="ss-form-label mb-0" htmlFor="prof-fn-tpl">
                    Filename Placeholder Template
                  </label>
                  <InfoTooltip
                    label="Info: Filename Placeholder Template"
                    title="Placeholder Parser"
                    content="Accepts both ScanScribe {token} placeholders and ProScan %XX Engine A specifiers, compiled longest-first into capture groups. Click any chip below to insert it into the template."
                  />
                </div>
                <input
                  id="prof-fn-tpl"
                  type="text"
                  className="ss-input h-8 font-mono text-xs"
                  placeholder="e.g. {date}_{time}_{system}_{ignore}_TO_{tgid}_FROM_{radio_id} or %DT - %S - %C %U1"
                  value={activeProfile.filename_template}
                  onChange={(e) => updateProfile(activeProfile.id, { filename_template: e.target.value })}
                />
                <div className="mt-2 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500 mr-1">
                      ScanScribe:
                    </span>
                    {placeholderTokens.map((tok) => (
                      <button
                        key={tok.token}
                        type="button"
                        title={tok.description}
                        onClick={() => insertTokenIntoProfile(tok.token, 'filename_template')}
                        className="rounded-sm border border-sky-500/30 bg-sky-500/10 px-1.5 py-0.5 font-mono text-[10px] text-sky-300 hover:bg-sky-500/20 cursor-pointer"
                      >
                        {tok.token}
                      </button>
                    ))}
                  </div>
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500 mr-1">
                      ProScan %:
                    </span>
                    {proscanTokens.map((tok) => (
                      <button
                        key={tok.token}
                        type="button"
                        title={tok.description}
                        onClick={() => insertTokenIntoProfile(tok.token, 'filename_template')}
                        className="rounded-sm border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300 hover:bg-amber-500/20 cursor-pointer"
                      >
                        {tok.token}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div>
                <div className="mb-1 flex items-center gap-1.5">
                  <label className="ss-form-label mb-0" htmlFor="prof-tg-tpl">
                    Talkgroup Display Template (Optional — blank preserves legacy Monitor compatibility)
                  </label>
                  <InfoTooltip
                    label="Info: Talkgroup Display Template"
                    title="Override Talkgroup Column"
                    content="Leave blank to keep standard TIT2 / filename channel extraction so existing Monitors keep matching unchanged. Setting a template (e.g. {system} - {channel}) overrides log_entries.talkgroup for this profile."
                  />
                </div>
                <input
                  id="prof-tg-tpl"
                  type="text"
                  className="ss-input h-8 font-mono text-xs"
                  placeholder="Leave blank for default TIT2 / filename channel name (or e.g. {system} - {channel})"
                  value={activeProfile.talkgroup_template}
                  onChange={(e) => updateProfile(activeProfile.id, { talkgroup_template: e.target.value })}
                />
              </div>
            </div>
          ) : null}
        </div>
      </section>

      {/* Field Policy Matrix ("Pick & Choose") */}
      <section className="ss-settings-panel rounded-xl border border-white/10 bg-white/[0.02] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-1.5">
              <h3 className="text-sm font-semibold text-slate-100">Field Storage &amp; Routing Policy</h3>
              <InfoTooltip
                label="Info: Field Policy Behavior"
                title="Linked Field Toggles"
                content="Unchecking 'Store in DB' automatically clears Show in UI, Export CSV, and Events LLM for that field. Checking any downstream toggle automatically turns 'Store in DB' on."
              />
            </div>
            <p className="text-xs text-gray-400">
              Choose which recorder fields ScanScribe stores in SQLite, shows in tables, includes in CSV exports, or passes into the Events LLM prompt.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <InfoTooltip
              label="Info: Policy Presets"
              title="Policy Matrix Presets"
              content="Minimal: stores & shows Radio ID, Alias, and System. Digital Trunking: keeps all 5 indexed core columns plus Digital Status, Tone, and DMR Slot. Full Telemetry: stores, shows, and exports all 22 fields and sends core fields to the Events LLM."
            />
            {([
              ['minimal', 'Minimal (UID + System)'],
              ['trunking', 'Digital Trunking'],
              ['full', 'Full Telemetry'],
            ] as [PolicyPreset, string][]).map(([preset, label]) => (
              <button
                key={preset}
                type="button"
                className="rounded-sm border border-[#273045] bg-[#101521] px-2.5 py-1 text-[11px] text-slate-300 hover:border-indigo-500/40 hover:text-indigo-200 cursor-pointer"
                onClick={() =>
                  updateDraft((prev) => ({
                    ...prev,
                    fields: applyPresetToFields(prev.fields, preset, coreKeys),
                  }))
                }
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto rounded-sm border border-white/10">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-white/10 bg-black/40 text-[10px] uppercase tracking-wider text-gray-400">
              <tr>
                <th className="px-3 py-2">Field</th>
                <th className="px-3 py-2">
                  <span className="inline-flex items-center gap-1">
                    <span>Tier</span>
                    <InfoTooltip
                      label="Info: Tier"
                      title="Storage Tier"
                      content="Indexed Col writes to a dedicated indexed SQLite column on log_entries for fast search/filtering. Opt-in JSON stores inside log_entries.extra_metadata only when Store in DB is checked."
                    />
                  </span>
                </th>
                <th className="px-3 py-2">
                  <span className="inline-flex items-center gap-1">
                    <span>Sources / Specifiers</span>
                    <InfoTooltip
                      label="Info: Sources / Specifiers"
                      title="Field Mappings"
                      content="Shows the ScanScribe {placeholder} token, ProScan/Scanner_Controller binary pros key (pros:Key), and ProScan Engine A %XX specifiers mapped to this canonical field."
                    />
                  </span>
                </th>
                <th className="px-3 py-2 text-center">
                  <span className="inline-flex items-center justify-center gap-1">
                    <span>Store in DB</span>
                    <InfoTooltip
                      label="Info: Store in DB"
                      title="Persist to SQLite"
                      content="Saves this field to log_entries when audio is ingested. Required before Show in UI, Export CSV, or Events LLM can be enabled."
                    />
                  </span>
                </th>
                <th className="px-3 py-2 text-center">
                  <span className="inline-flex items-center justify-center gap-1">
                    <span>Show in UI</span>
                    <InfoTooltip
                      label="Info: Show in UI"
                      title="Display in Application Views"
                      content="Exposes this field in Transmissions, Search, Live Feed, and Entity Classification API responses and row badges/details."
                    />
                  </span>
                </th>
                <th className="px-3 py-2 text-center">
                  <span className="inline-flex items-center justify-center gap-1">
                    <span>Export CSV</span>
                    <InfoTooltip
                      label="Info: Export CSV"
                      title="Include in Exports"
                      content="Appends this field as a column in Transmissions CSV (/api/logs/export), Bulk Audio ZIP, Fine-Tuning Dataset ZIP, and Audio Storage ZIP metadata.csv files."
                    />
                  </span>
                </th>
                <th className="px-3 py-2 text-center">
                  <span className="inline-flex items-center justify-center gap-1">
                    <span>Events LLM</span>
                    <InfoTooltip
                      label="Info: Events LLM"
                      title="Pass to Events Router Prompt"
                      content="Injects this field into the Events LLM Router prompt (Radio Metadata: key=value) so the model can correlate units across talkgroups. Keep selective to avoid prompt bloat."
                    />
                  </span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {[...coreCatalog, ...extraCatalog].map((item) => {
                const policy = draft.fields[item.key] ?? {
                  store: false,
                  show_in_ui: false,
                  export_csv: false,
                  send_to_llm: false,
                }
                return (
                  <tr key={item.key} className="hover:bg-white/[0.02]">
                    <td className="px-3 py-2">
                      <div className="font-semibold text-slate-100">{item.label}</div>
                      <div className="text-[11px] text-gray-500">{item.description}</div>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {item.core ? (
                        <span className="rounded-sm border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                          Indexed Col
                        </span>
                      ) : (
                        <span className="rounded-sm border border-slate-600/50 bg-slate-800/70 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                          Opt-in JSON
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 font-mono text-[11px] text-gray-400">
                      <span className="text-sky-300">{item.placeholder}</span>
                      {item.pros_key ? <span className="ml-1.5 text-gray-500">pros:{item.pros_key}</span> : null}
                      {item.proscan_specs.length > 0 ? (
                        <span className="ml-1.5 text-amber-300/80">{item.proscan_specs.join(' ')}</span>
                      ) : null}
                    </td>
                    {(['store', 'show_in_ui', 'export_csv', 'send_to_llm'] as (keyof FieldPolicy)[]).map((flag) => (
                      <td key={flag} className="px-3 py-2 text-center">
                        <input
                          type="checkbox"
                          aria-label={`${item.label} ${flag}`}
                          className="h-3.5 w-3.5 accent-indigo-500 cursor-pointer"
                          checked={policy[flag]}
                          onChange={() => togglePolicyFlag(item.key, flag)}
                        />
                      </td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
