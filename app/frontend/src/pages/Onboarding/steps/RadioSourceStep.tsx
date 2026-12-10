import { useState } from 'react'
import {
  onboardingApi,
  type ScannerControllerDiscoverResponse,
  type ScannerControllerProbeResponse,
  type SourceMode,
} from '@/lib/onboarding'
import { errorMessage } from '@/types/api'

interface RadioSourceStepProps {
  sourceMode: SourceMode
  setSourceMode: (mode: SourceMode) => void
  controllerUrl: string
  setControllerUrl: (url: string) => void
  ingestDir: string
  onBack: () => void
  onNext: () => void
}

const SOURCE_OPTIONS: Array<{
  id: SourceMode
  title: string
  badge?: string
  description: string
}> = [
  {
    id: 'scanner_controller',
    title: 'Scanner Controller (Uniden Native)',
    badge: 'Recommended',
    description:
      'Direct serial/LAN control, dual-radio mutual exclusion, and native ScanScribe metadata feeding without ProScan.',
  },
  {
    id: 'sdrtrunk',
    title: 'SDRTrunk',
    description:
      'Software-defined trunked radio recorder using embedded ID3 / RIFF tags and standard SDRTrunk filenames.',
  },
  {
    id: 'proscan_uniden',
    title: 'ProScan (Legacy Setup)',
    description:
      'Existing ProScan WAV/MP3 recordings with embedded binary pros tags and %TT/%D/%C formatters.',
  },
  {
    id: 'custom',
    title: 'Custom / Remote Uploader',
    description:
      'Trunk Recorder, custom scripts, or remote ScanScribe Uploader Client posting to /api/upload/audio.',
  },
]

export function RadioSourceStep({
  sourceMode,
  setSourceMode,
  controllerUrl,
  setControllerUrl,
  ingestDir,
  onBack,
  onNext,
}: RadioSourceStepProps) {
  const [probeState, setProbeState] = useState<ScannerControllerProbeResponse | null>(null)
  const [discoverState, setDiscoverState] = useState<ScannerControllerDiscoverResponse | null>(null)
  const [probing, setProbing] = useState(false)
  const [discovering, setDiscovering] = useState(false)
  const [configuring, setConfiguring] = useState(false)
  const [selectedPort, setSelectedPort] = useState('')
  const [selectedModel, setSelectedModel] = useState('')
  const [selectedAudioIdx, setSelectedAudioIdx] = useState<string>('')
  const [statusMessage, setStatusMessage] = useState<{ text: string; ok: boolean } | null>(null)

  const handleProbe = async () => {
    setProbing(true)
    setStatusMessage(null)
    try {
      const res = await onboardingApi.probeScannerController(controllerUrl)
      setProbeState(res)
      if (res.reachable && res.config && typeof res.config === 'object') {
        const scA = (res.config as { scanner_a?: Record<string, unknown> }).scanner_a
        if (scA) {
          if (typeof scA.port === 'string') setSelectedPort(scA.port)
          if (typeof scA.model === 'string') setSelectedModel(scA.model)
          if (typeof scA.audio_device_index === 'number') {
            setSelectedAudioIdx(String(scA.audio_device_index))
          }
        }
        setStatusMessage({ text: 'Connected to Scanner_Controller.', ok: true })
      } else {
        setStatusMessage({
          text: res.error ? `Offline: ${res.error}` : 'Scanner_Controller is not reachable at this URL.',
          ok: false,
        })
      }
    } catch (err) {
      setStatusMessage({ text: errorMessage(err, 'Probe failed'), ok: false })
    } finally {
      setProbing(false)
    }
  }

  const handleDiscover = async () => {
    setDiscovering(true)
    setStatusMessage(null)
    try {
      const res = await onboardingApi.discoverScannerController(controllerUrl)
      setDiscoverState(res)
      if (!res.reachable) {
        setStatusMessage({ text: res.error || 'Discovery failed', ok: false })
      } else {
        setStatusMessage({
          text: `Detected ${res.ports.length} serial port(s) and ${res.audio_devices.length} audio input(s).`,
          ok: true,
        })
      }
    } catch (err) {
      setStatusMessage({ text: errorMessage(err, 'Discovery failed'), ok: false })
    } finally {
      setDiscovering(false)
    }
  }

  const handleLinkAndTest = async (testDispatch: boolean) => {
    setConfiguring(true)
    setStatusMessage(null)
    try {
      const scannerA: Record<string, unknown> = {}
      if (selectedPort) scannerA.port = selectedPort
      if (selectedModel) scannerA.model = selectedModel
      if (selectedAudioIdx !== '') {
        const parsed = Number.parseInt(selectedAudioIdx, 10)
        if (!Number.isNaN(parsed)) scannerA.audio_device_index = parsed
      }
      const res = await onboardingApi.configureScannerController({
        base_url: controllerUrl,
        scanner_a: Object.keys(scannerA).length > 0 ? scannerA : undefined,
        auto_link_ingest: true,
        test_dispatch: testDispatch,
      })
      setStatusMessage({
        text: testDispatch
          ? `Linked Scanner_Controller feeder to ${ingestDir} and dispatched test recording.`
          : `Linked Scanner_Controller feeder to ${ingestDir}.`,
        ok: res.ok,
      })
    } catch (err) {
      setStatusMessage({ text: errorMessage(err, 'Failed linking Scanner_Controller'), ok: false })
    } finally {
      setConfiguring(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-white">Radio &amp; Audio Source</h2>
        <p className="mt-1 text-sm text-slate-400">
          Choose how radio transmissions reach ScanScribe. All recordings land in{' '}
          <code className="rounded bg-black/40 px-1.5 py-0.5 text-xs text-sky-300">{ingestDir}</code>.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {SOURCE_OPTIONS.map((opt) => {
          const active = sourceMode === opt.id
          return (
            <button
              key={opt.id}
              type="button"
              onClick={() => setSourceMode(opt.id)}
              className={`rounded-lg border p-4 text-left transition cursor-pointer ${
                active
                  ? 'border-indigo-500/70 bg-indigo-500/10'
                  : 'border-white/10 bg-white/[0.02] hover:border-white/25'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-white">{opt.title}</span>
                {opt.badge && (
                  <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-indigo-300">
                    {opt.badge}
                  </span>
                )}
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">{opt.description}</p>
            </button>
          )
        })}
      </div>

      {sourceMode === 'scanner_controller' && (
        <div className="space-y-4 rounded-xl border border-white/10 bg-black/25 p-4">
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-[220px] flex-1">
              <label htmlFor="sc-url" className="ss-form-label">
                Scanner_Controller API URL
              </label>
              <input
                id="sc-url"
                type="url"
                value={controllerUrl}
                onChange={(e) => setControllerUrl(e.target.value)}
                className="ss-input font-mono text-xs"
                placeholder="http://127.0.0.1:8080"
              />
            </div>
            <button
              type="button"
              onClick={() => void handleProbe()}
              disabled={probing}
              className="ss-btn-primary text-xs"
            >
              {probing ? 'Probing…' : 'Connect & Probe'}
            </button>
            {probeState?.reachable && (
              <button
                type="button"
                onClick={() => void handleDiscover()}
                disabled={discovering}
                className="ss-btn-ghost text-xs"
              >
                {discovering ? 'Scanning…' : 'Detect Ports & Audio'}
              </button>
            )}
          </div>

          {statusMessage && (
            <p
              className={`rounded-md border px-3 py-2 text-xs ${
                statusMessage.ok
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                  : 'border-amber-500/30 bg-amber-500/10 text-amber-200'
              }`}
            >
              {statusMessage.text}
            </p>
          )}

          {probeState?.reachable && (
            <div className="space-y-4 border-t border-white/10 pt-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-white/10 bg-white/[0.02] p-3 text-xs">
                  <p className="font-semibold text-slate-200">Scanner A</p>
                  <p className="mt-1 text-slate-400">
                    {probeState.health?.scanner_a?.connected ? 'Connected' : 'Standby'} ·{' '}
                    {probeState.health?.scanner_a?.model || 'Unassigned'}
                  </p>
                </div>
                <div className="rounded-lg border border-white/10 bg-white/[0.02] p-3 text-xs">
                  <p className="font-semibold text-slate-200">Scanner B</p>
                  <p className="mt-1 text-slate-400">
                    {probeState.health?.scanner_b?.connected ? 'Connected' : 'Standby'} ·{' '}
                    {probeState.health?.scanner_b?.model || 'Disabled / Standby'}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div>
                  <label htmlFor="sc-port" className="ss-form-label">
                    Serial Port / Host
                  </label>
                  {discoverState && discoverState.ports.length > 0 ? (
                    <select
                      id="sc-port"
                      value={selectedPort}
                      onChange={(e) => setSelectedPort(e.target.value)}
                      className="ss-input text-xs"
                    >
                      <option value="">Keep existing</option>
                      {discoverState.ports.map((p, idx) => {
                        const dev = String(p.port ?? p.device ?? p.name ?? `PORT_${idx}`)
                        const desc = String(p.description ?? p.model ?? '')
                        return (
                          <option key={dev} value={dev}>
                            {desc ? `${dev} — ${desc}` : dev}
                          </option>
                        )
                      })}
                    </select>
                  ) : (
                    <input
                      id="sc-port"
                      type="text"
                      value={selectedPort}
                      onChange={(e) => setSelectedPort(e.target.value)}
                      className="ss-input text-xs"
                      placeholder="COM5 or /dev/ttyACM0"
                    />
                  )}
                </div>

                <div>
                  <label htmlFor="sc-model" className="ss-form-label">
                    Scanner Model
                  </label>
                  {discoverState && discoverState.models_catalog.length > 0 ? (
                    <select
                      id="sc-model"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="ss-input text-xs"
                    >
                      <option value="">Keep existing</option>
                      {discoverState.models_catalog.map((m) => (
                        <option key={m.model} value={m.model}>
                          {m.model}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id="sc-model"
                      type="text"
                      value={selectedModel}
                      onChange={(e) => setSelectedModel(e.target.value)}
                      className="ss-input text-xs"
                      placeholder="BCD996P2 / SDS200"
                    />
                  )}
                </div>

                <div>
                  <label htmlFor="sc-audio" className="ss-form-label">
                    Audio Input Device
                  </label>
                  {discoverState && discoverState.audio_devices.length > 0 ? (
                    <select
                      id="sc-audio"
                      value={selectedAudioIdx}
                      onChange={(e) => setSelectedAudioIdx(e.target.value)}
                      className="ss-input text-xs"
                    >
                      <option value="">Keep existing</option>
                      {discoverState.audio_devices.map((d, idx) => {
                        const devId = String(d.index ?? d.id ?? idx)
                        const devName = String(d.name ?? `Input ${devId}`)
                        return (
                          <option key={devId} value={devId}>
                            [{devId}] {devName}
                          </option>
                        )
                      })}
                    </select>
                  ) : (
                    <input
                      id="sc-audio"
                      type="text"
                      value={selectedAudioIdx}
                      onChange={(e) => setSelectedAudioIdx(e.target.value)}
                      className="ss-input text-xs"
                      placeholder="Device index (optional)"
                    />
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => void handleLinkAndTest(false)}
                  disabled={configuring}
                  className="ss-btn-ghost text-xs"
                >
                  Link Feeder to ingest/
                </button>
                <button
                  type="button"
                  onClick={() => void handleLinkAndTest(true)}
                  disabled={configuring}
                  className="ss-btn-primary text-xs"
                >
                  {configuring ? 'Applying…' : 'Link Feeder & Send Test File'}
                </button>
              </div>
            </div>
          )}

          {!probeState?.reachable && (
            <p className="text-xs text-slate-400">
              Don&apos;t have <code className="text-slate-200">Scanner_Controller</code> running right now? You can still continue — point its feeder <code className="text-slate-200">inbox_directory</code> to <code className="text-sky-300">{ingestDir}</code> whenever you start it.
            </p>
          )}
        </div>
      )}

      {sourceMode === 'sdrtrunk' && (
        <div className="rounded-xl border border-white/10 bg-black/25 p-4 text-xs leading-relaxed text-slate-300">
          <p className="font-semibold text-white">SDRTrunk Setup</p>
          <p className="mt-1 text-slate-400">
            Configure SDRTrunk&apos;s audio recording folder (or copy/sync script) to write <code className="text-slate-200">.wav</code> or <code className="text-slate-200">.mp3</code> files into:
          </p>
          <pre className="mt-2 overflow-x-auto rounded bg-black/50 p-2 font-mono text-sky-300">{ingestDir}</pre>
          <p className="mt-2 text-slate-400">
            ScanScribe automatically extracts SDRTrunk ID3/RIFF tags (<code className="text-slate-200">TIT2</code>, <code className="text-slate-200">TPE1</code>, <code className="text-slate-200">TCON</code>, <code className="text-slate-200">TXXX</code>) and Talkgroup/Radio IDs.
          </p>
        </div>
      )}

      {sourceMode === 'proscan_uniden' && (
        <div className="rounded-xl border border-white/10 bg-black/25 p-4 text-xs leading-relaxed text-slate-300">
          <p className="font-semibold text-white">ProScan Setup</p>
          <p className="mt-1 text-slate-400">
            Point ProScan&apos;s recording path to <code className="text-sky-300">{ingestDir}</code>. Recommended formats: Filename <code className="text-slate-200">%TT %D %C</code> and MP3 Title Tag <code className="text-slate-200">%TG %G %C</code>. ScanScribe also parses ProScan&apos;s binary <code className="text-slate-200">pros</code> chunk natively.
          </p>
        </div>
      )}

      {sourceMode === 'custom' && (
        <div className="rounded-xl border border-white/10 bg-black/25 p-4 text-xs leading-relaxed text-slate-300">
          <p className="font-semibold text-white">Custom Directory / Remote Uploader</p>
          <p className="mt-1 text-slate-400">
            Drop audio files directly into <code className="text-sky-300">{ingestDir}</code> or upload over HTTP from a remote scanner PC to <code className="text-slate-200">POST /api/upload/audio</code> with a Bearer token. You&apos;ll configure your filename pattern in the next step.
          </p>
        </div>
      )}

      <div className="flex items-center justify-between pt-2">
        <button type="button" onClick={onBack} className="ss-btn-ghost">
          Back
        </button>
        <button type="button" onClick={onNext} className="ss-btn-primary">
          Continue to Metadata &amp; Filenames
        </button>
      </div>
    </div>
  )
}
