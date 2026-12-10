import { useState } from 'react'
import { settingsApi, type MetadataTestResponse } from '@/lib/settings'
import type { SourceMode } from '@/lib/onboarding'
import { errorMessage } from '@/types/api'

interface MetadataStepProps {
  sourceMode: SourceMode
  customFilenameTemplate: string
  setCustomFilenameTemplate: (v: string) => void
  customTitleTemplate: string
  setCustomTitleTemplate: (v: string) => void
  onBack: () => void
  onNext: () => void
}

const DEFAULT_SAMPLES: Record<SourceMode, string> = {
  scanner_controller: '20261209_181500_Fire_Dispatch_101.mp3',
  proscan_uniden: '12-36-13 PM 12-09-26 Fire_Dispatch_101.mp3',
  sdrtrunk: '20261209_181500_County_P25_TO_101_FROM_44120.mp3',
  custom: '20261209_181500_County_PD_104.wav',
}

export function MetadataStep({
  sourceMode,
  customFilenameTemplate,
  setCustomFilenameTemplate,
  customTitleTemplate,
  setCustomTitleTemplate,
  onBack,
  onNext,
}: MetadataStepProps) {
  const [sampleFilename, setSampleFilename] = useState(DEFAULT_SAMPLES[sourceMode])
  const [sampleFile, setSampleFile] = useState<File | null>(null)
  const [testing, setTesting] = useState(false)
  const [testError, setTestError] = useState('')
  const [result, setResult] = useState<MetadataTestResponse | null>(null)

  const activeProfileLabel =
    sourceMode === 'scanner_controller' || sourceMode === 'proscan_uniden'
      ? 'ProScan / Uniden (pros + % formatters)'
      : sourceMode === 'sdrtrunk'
        ? 'SDRTrunk (ID3 / RIFF + SDRTrunk filenames)'
        : 'Custom Filename Template (Generic Fallback)'

  const runLiveTest = async () => {
    setTesting(true)
    setTestError('')
    try {
      const res = await settingsApi.testMetadataConfig({
        file: sampleFile,
        filename: sampleFilename.trim() || undefined,
      })
      setResult(res)
    } catch (err) {
      setTestError(errorMessage(err, 'Metadata test failed'))
    } finally {
      setTesting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-white">Filename Structure &amp; Metadata</h2>
        <p className="mt-1 text-sm text-slate-400">
          ScanScribe prioritizes the extraction profile matching your radio source:{' '}
          <span className="font-medium text-indigo-300">{activeProfileLabel}</span>. You can customize every field and policy later in{' '}
          <strong className="text-slate-200">Settings → File Metadata</strong>.
        </p>
      </div>

      {sourceMode === 'custom' && (
        <div className="space-y-3 rounded-xl border border-white/10 bg-black/25 p-4">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-300">
            Custom Pattern Tokens
          </p>
          <p className="text-xs text-slate-400">
            Supported tokens include <code className="text-sky-300">{'{date}'}</code>,{' '}
            <code className="text-sky-300">{'{time}'}</code>,{' '}
            <code className="text-sky-300">{'{system}'}</code>,{' '}
            <code className="text-sky-300">{'{talkgroup}'}</code>,{' '}
            <code className="text-sky-300">{'{tgid}'}</code>,{' '}
            <code className="text-sky-300">{'{radio_id}'}</code>,{' '}
            <code className="text-sky-300">{'{frequency}'}</code>, or ProScan <code className="text-sky-300">%TT %D %C</code>.
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="ob-fn-tpl" className="ss-form-label">
                Filename Template
              </label>
              <input
                id="ob-fn-tpl"
                type="text"
                value={customFilenameTemplate}
                onChange={(e) => setCustomFilenameTemplate(e.target.value)}
                className="ss-input font-mono text-xs"
                placeholder="{date}_{time}_{system}_{talkgroup}"
              />
            </div>
            <div>
              <label htmlFor="ob-title-tpl" className="ss-form-label">
                Talkgroup / Title Template (Optional)
              </label>
              <input
                id="ob-title-tpl"
                type="text"
                value={customTitleTemplate}
                onChange={(e) => setCustomTitleTemplate(e.target.value)}
                className="ss-input font-mono text-xs"
                placeholder="{talkgroup}"
              />
            </div>
          </div>
        </div>
      )}

      <div className="space-y-4 rounded-xl border border-white/10 bg-black/25 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-white">Live Sample Tester</h3>
            <p className="text-xs text-slate-400">
              Test a sample filename or upload a real recording to preview extracted Talkgroup, Radio ID, and Timestamp.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="ob-sample-fn" className="ss-form-label">
              Sample Filename
            </label>
            <input
              id="ob-sample-fn"
              type="text"
              value={sampleFilename}
              onChange={(e) => setSampleFilename(e.target.value)}
              className="ss-input font-mono text-xs"
            />
          </div>
          <div>
            <label htmlFor="ob-sample-file" className="ss-form-label">
              Or Sample Audio File (.wav / .mp3)
            </label>
            <input
              id="ob-sample-file"
              type="file"
              accept=".wav,.mp3,.ogg,.m4a,.flac"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null
                setSampleFile(f)
                if (f) setSampleFilename(f.name)
              }}
              className="block w-full text-xs text-slate-300 file:mr-3 file:rounded file:border-0 file:bg-white/10 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white hover:file:bg-white/20"
            />
          </div>
        </div>

        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => void runLiveTest()}
            disabled={testing}
            className="ss-btn-ghost text-xs"
          >
            {testing ? 'Testing…' : 'Test Metadata Extraction'}
          </button>
        </div>

        {testError && <p className="ss-form-error">{testError}</p>}

        {result && (
          <div className="rounded-lg border border-white/10 bg-[#0d1018] p-3 text-xs">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-2">
              <span className="text-slate-400">
                Matched Profile:{' '}
                <strong className="text-indigo-300">
                  {result.matched_profile_name || result.matched_profile_id || 'Default'}
                </strong>
              </span>
              <span className="font-mono text-slate-500">{result.filename}</span>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <div>
                <span className="text-slate-500">Talkgroup:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.talkgroup || '—'}</span>
              </div>
              <div>
                <span className="text-slate-500">Radio ID:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.radio_id || '—'}</span>
              </div>
              <div>
                <span className="text-slate-500">Radio Alias:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.radio_alias || '—'}</span>
              </div>
              <div>
                <span className="text-slate-500">System:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.system_name || '—'}</span>
              </div>
              <div>
                <span className="text-slate-500">TGID:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.tgid || '—'}</span>
              </div>
              <div>
                <span className="text-slate-500">Frequency:</span>{' '}
                <span className="font-medium text-white">{result.db_preview.frequency || '—'}</span>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between pt-2">
        <button type="button" onClick={onBack} className="ss-btn-ghost">
          Back
        </button>
        <button type="button" onClick={onNext} className="ss-btn-primary">
          Continue to Models &amp; AI
        </button>
      </div>
    </div>
  )
}
