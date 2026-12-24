import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useToast } from '@/context/ToastContext'
import {
  maintenanceApi,
  type DatabaseOptimizeMode,
  type PurgeOldDataResult,
} from '@/lib/maintenance'
import {
  downloadAudioZip,
  settingsApi,
  type AudioStorageStats,
} from '@/lib/settings'
import { InfoTooltip } from '@/components/ui/InfoTooltip'
import { Spinner } from '@/components/ui/Spinner'
import { isExportCancelledError } from '@/lib/exportTracker'
import { errorMessage } from '@/types/api'

const ADV_MODE_STORAGE_KEY = 'scanscribe.storage.advancedMode'

function readSavedAdvancedMode(): boolean {
  try {
    return localStorage.getItem(ADV_MODE_STORAGE_KEY) === 'true'
  } catch {
    return false
  }
}

function formatBytes(bytes: number | undefined | null): string {
  const b = Number(bytes ?? 0)
  if (!Number.isFinite(b) || b <= 0) return '0 MB'
  if (b >= 1024 * 1024 * 1024) return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`
  return `${b} B`
}

function formatStorageSize(stats: AudioStorageStats): string {
  if (stats.total_size_gb >= 1) return `${stats.total_size_gb.toFixed(2)} GB`
  return `${stats.total_size_mb} MB`
}

function formatHour12(hour: number): string {
  const h = ((hour % 24) + 24) % 24
  if (h === 0) return '12:00 AM'
  if (h < 12) return `${h}:00 AM`
  if (h === 12) return '12:00 PM'
  return `${h - 12}:00 PM`
}

function formatHour24(hour: number): string {
  return `${String(((hour % 24) + 24) % 24).padStart(2, '0')}:00`
}

interface InlineFeedback {
  text: string
  tone: 'ok' | 'err'
}

interface StorageSettingsPanelProps {
  isAdmin: boolean
}

export function StorageSettingsPanel({ isAdmin }: StorageSettingsPanelProps) {
  const { addToast } = useToast()
  const queryClient = useQueryClient()

  const [advancedMode, setAdvancedMode] = useState<boolean>(readSavedAdvancedMode)

  // Synchronized policy form state (backed by GET/PUT /api/maintenance/retention-config)
  const [policyHydrated, setPolicyHydrated] = useState(false)
  const [saveAudio, setSaveAudio] = useState(true)
  const [sanitizeFilenames, setSanitizeFilenames] = useState(true)
  const [keepDaysInput, setKeepDaysInput] = useState('30')
  const [cleanupHour, setCleanupHour] = useState(3)

  // Synchronized manual cleanup state
  const [manualDaysInput, setManualDaysInput] = useState('30')
  const [vacuumAfterPurge, setVacuumAfterPurge] = useState(true)
  const [purgeResult, setPurgeResult] = useState<PurgeOldDataResult | null>(null)
  const [confirmDirectPurge, setConfirmDirectPurge] = useState(false)
  const [confirmWipeAudio, setConfirmWipeAudio] = useState(false)
  const [zipLoading, setZipLoading] = useState(false)

  // Section-scoped feedback banners
  const [overviewFeedback, setOverviewFeedback] = useState<InlineFeedback | null>(null)
  const [dbFeedback, setDbFeedback] = useState<InlineFeedback | null>(null)
  const [policyFeedback, setPolicyFeedback] = useState<InlineFeedback | null>(null)
  const [manualFeedback, setManualFeedback] = useState<InlineFeedback | null>(null)

  const toggleAdvancedMode = (enabled: boolean) => {
    setAdvancedMode(enabled)
    setConfirmDirectPurge(false)
    setConfirmWipeAudio(false)
    try {
      localStorage.setItem(ADV_MODE_STORAGE_KEY, String(enabled))
    } catch {
      // Ignore storage quota / privacy mode restrictions
    }
  }

  const retentionConfigQuery = useQuery({
    queryKey: ['maintenance-retention-config'],
    queryFn: () => maintenanceApi.retentionConfig(),
    staleTime: 60_000,
  })

  const storageQuery = useQuery({
    queryKey: ['settings-audio-storage-stats'],
    queryFn: () => settingsApi.audioStorageStats(),
    staleTime: 30_000,
  })

  const dbStatsQuery = useQuery({
    queryKey: ['maintenance-stats'],
    queryFn: () => maintenanceApi.stats(),
    staleTime: 30_000,
  })

  const overviewQuery = useQuery({
    queryKey: ['maintenance-overview'],
    queryFn: () => maintenanceApi.overview(),
    enabled: isAdmin,
    staleTime: 30_000,
  })

  useEffect(() => {
    const cfg = retentionConfigQuery.data
    if (!cfg || policyHydrated) return
    setSaveAudio(cfg.save_audio_for_playback ?? true)
    setSanitizeFilenames(cfg.sanitize_audio_filenames ?? true)
    setKeepDaysInput(String(cfg.retention_days ?? 30))
    setCleanupHour(cfg.cleanup_hour ?? 3)
    if (cfg.retention_days > 0) {
      setManualDaysInput(String(cfg.retention_days))
    }
    setPolicyHydrated(true)
  }, [retentionConfigQuery.data, policyHydrated])

  const refreshAllStorageQueries = () => {
    void storageQuery.refetch()
    void dbStatsQuery.refetch()
    if (isAdmin) void overviewQuery.refetch()
  }

  const optimizeMutation = useMutation({
    mutationFn: (mode: DatabaseOptimizeMode) => maintenanceApi.optimizeDatabase(mode),
    onSuccess: (res) => {
      if (advancedMode) {
        setDbFeedback({ text: res.message, tone: 'ok' })
      } else {
        setOverviewFeedback({ text: res.message, tone: 'ok' })
      }
      addToast(res.message, 'success')
      void queryClient.invalidateQueries({ queryKey: ['maintenance-overview'] })
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Database optimization failed')
      if (advancedMode) setDbFeedback({ text: msg, tone: 'err' })
      else setOverviewFeedback({ text: msg, tone: 'err' })
      addToast(msg, 'error')
    },
  })

  const savePolicyMutation = useMutation({
    mutationFn: () => {
      const parsedDays = Number.parseInt(keepDaysInput, 10)
      if (Number.isNaN(parsedDays) || parsedDays < 0 || parsedDays > 3650) {
        throw new Error('Keep days must be between 0 and 3650.')
      }
      return maintenanceApi.updateRetentionConfig({
        save_audio_for_playback: saveAudio,
        sanitize_audio_filenames: sanitizeFilenames,
        retention_days: parsedDays,
        cleanup_hour: cleanupHour,
      })
    },
    onSuccess: (cfg) => {
      setSaveAudio(cfg.save_audio_for_playback ?? saveAudio)
      setSanitizeFilenames(cfg.sanitize_audio_filenames ?? sanitizeFilenames)
      setKeepDaysInput(String(cfg.retention_days))
      setCleanupHour(cfg.cleanup_hour ?? cleanupHour)
      if (cfg.retention_days > 0) setManualDaysInput(String(cfg.retention_days))
      setPolicyFeedback({ text: 'Cleanup policy saved to config.yml.', tone: 'ok' })
      addToast('Storage policy saved', 'success')
      void queryClient.invalidateQueries({ queryKey: ['maintenance-retention-config'] })
      void queryClient.invalidateQueries({ queryKey: ['settings-config'] })
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Failed to save policy')
      setPolicyFeedback({ text: msg, tone: 'err' })
      addToast(msg, 'error')
    },
  })

  const wipeAudioMutation = useMutation({
    mutationFn: () => settingsApi.purgeAudio(),
    onSuccess: (r) => {
      setConfirmWipeAudio(false)
      const errPart = r.errors.length ? ` (${r.errors.length} errors)` : ''
      setOverviewFeedback({
        text: `Purged ${r.deleted_files.toLocaleString()} files (${r.deleted_size_mb} MB)${errPart}.`,
        tone: 'ok',
      })
      addToast('Audio storage purged', 'success')
      refreshAllStorageQueries()
    },
    onError: (err: unknown) => {
      setConfirmWipeAudio(false)
      const msg = errorMessage(err, 'Audio purge failed')
      setOverviewFeedback({ text: msg, tone: 'err' })
      addToast(msg, 'error')
    },
  })

  const purgeMutation = useMutation({
    mutationFn: ({ days, dryRun, vacuum }: { days: number; dryRun: boolean; vacuum: boolean }) =>
      maintenanceApi.purgeOldData(days, { dryRun, vacuum }),
    onSuccess: (res, vars) => {
      setPurgeResult(res)
      setConfirmDirectPurge(false)
      if (!vars.dryRun) {
        setManualFeedback({ text: res.message, tone: 'ok' })
        addToast('Retention cleanup finished', 'success')
        refreshAllStorageQueries()
        void queryClient.invalidateQueries({ queryKey: ['database-logs'] })
        void queryClient.invalidateQueries({ queryKey: ['dataset-logs'] })
      } else {
        setManualFeedback(null)
      }
    },
    onError: (err: unknown) => {
      setConfirmDirectPurge(false)
      const msg = errorMessage(err, 'Retention cleanup failed')
      setManualFeedback({ text: msg, tone: 'err' })
      addToast(msg, 'error')
    },
  })

  const onDownloadZip = async () => {
    setZipLoading(true)
    try {
      await downloadAudioZip()
      setOverviewFeedback({ text: 'ZIP download complete.', tone: 'ok' })
    } catch (err: unknown) {
      if (isExportCancelledError(err)) {
        setOverviewFeedback({ text: 'Export cancelled.', tone: 'ok' })
      } else {
        setOverviewFeedback({ text: errorMessage(err, 'Download failed'), tone: 'err' })
      }
    } finally {
      setZipLoading(false)
    }
  }

  const parseManualDays = (): number | null => {
    const days = Number.parseInt(manualDaysInput, 10)
    if (Number.isNaN(days) || days < 1 || days > 3650) {
      setManualFeedback({ text: 'Enter a valid number of days between 1 and 3650.', tone: 'err' })
      return null
    }
    return days
  }

  const runPreviewPurge = () => {
    const days = parseManualDays()
    if (days == null) return
    setManualFeedback(null)
    setConfirmDirectPurge(false)
    purgeMutation.mutate({ days, dryRun: true, vacuum: vacuumAfterPurge })
  }

  const executeLivePurge = () => {
    const days = parseManualDays()
    if (days == null) return
    setManualFeedback(null)
    purgeMutation.mutate({ days, dryRun: false, vacuum: vacuumAfterPurge })
  }

  // Derived telemetry
  const audioStats = storageQuery.data
  const dbStats = dbStatsQuery.data
  const storageHealth = overviewQuery.data?.storage
  const activePolicyCfg = retentionConfigQuery.data

  const totalSqliteBytes = storageHealth?.total_sqlite_bytes ?? 0
  const mainDbBytes = storageHealth?.db_bytes ?? 0
  const walBytes = storageHealth?.wal_bytes ?? 0
  const shmBytes = storageHealth?.shm_bytes ?? 0
  const freelistBytes = storageHealth?.reclaimable_bytes ?? 0
  const reclaimableBytes = freelistBytes + walBytes
  const activeDbBytes = Math.max(0, mainDbBytes - freelistBytes)
  const freelistPct = mainDbBytes > 0 ? ((freelistBytes / mainDbBytes) * 100).toFixed(1) : '0.0'

  const activeBarPct =
    totalSqliteBytes > 0 ? Math.max(0, (activeDbBytes / totalSqliteBytes) * 100) : 100
  const freelistBarPct =
    totalSqliteBytes > 0 ? Math.max(0, (freelistBytes / totalSqliteBytes) * 100) : 0
  const walBarPct =
    totalSqliteBytes > 0 ? Math.max(0, (walBytes / totalSqliteBytes) * 100) : 0

  const canOptimize = isAdmin && totalSqliteBytes > 0 && reclaimableBytes >= 256 * 1024
  const spanDays = dbStats?.days_of_data ?? 0
  const spanText =
    dbStats?.oldest_date && dbStats?.newest_date
      ? `${dbStats.oldest_date} to ${dbStats.newest_date}`
      : 'No dated records'

  const savedRetentionDays = activePolicyCfg?.retention_days ?? (Number.parseInt(keepDaysInput, 10) || 0)
  const savedCleanupHour = activePolicyCfg?.cleanup_hour ?? cleanupHour
  const savedAudioFlag = activePolicyCfg?.save_audio_for_playback ?? saveAudio

  const relatedRowsTotal = purgeResult
    ? (purgeResult.span_store ?? 0) +
      (purgeResult.entity_observations ?? 0) +
      (purgeResult.event_links ?? 0) +
      (purgeResult.hour_summaries ?? 0) +
      (purgeResult.pipeline_debug_logs ?? 0)
    : 0

  const techBreakdownItems = purgeResult
    ? [
        ['Transmissions (log_entries)', (purgeResult.log_entries ?? 0).toLocaleString()],
        [
          'Linked audio files',
          `${(purgeResult.audio_files_deleted ?? 0).toLocaleString()} (${formatBytes(purgeResult.audio_bytes_freed)})`,
        ],
        ['Orphan audio files', (purgeResult.orphan_files_deleted ?? 0).toLocaleString()],
        ['Empty YYYY/MM/DD dirs', (purgeResult.empty_dirs_removed ?? 0).toLocaleString()],
        ['NER spans (span_store)', (purgeResult.span_store ?? 0).toLocaleString()],
        ['Entity observations', (purgeResult.entity_observations ?? 0).toLocaleString()],
        ['Event transcript links', (purgeResult.event_links ?? 0).toLocaleString()],
        ['Closed events', (purgeResult.events ?? 0).toLocaleString()],
        ['Open events preserved', (purgeResult.events_skipped_open ?? 0).toLocaleString()],
        ['Hour summaries', (purgeResult.hour_summaries ?? 0).toLocaleString()],
        ['Pipeline debug logs', (purgeResult.pipeline_debug_logs ?? 0).toLocaleString()],
        ['Failed unlinks (protected)', (purgeResult.audio_files_failed ?? 0).toLocaleString()],
      ]
    : []

  const hourOptions = Array.from({ length: 24 }, (_, h) => h)

  return (
    <div className="flex w-full flex-col gap-4">
      {/* Mode Switch Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          {advancedMode
            ? 'Advanced mode: SQLite WAL/freelist telemetry, config keys, and per-table purge diagnostics.'
            : 'Manage saved radio audio, database optimization, and automatic cleanup schedules.'}
        </p>
        <div className="flex items-center gap-2">
          <label
            htmlFor="storage-advanced-toggle"
            className={`inline-flex cursor-pointer select-none items-center gap-2 rounded border px-2.5 py-1.5 text-xs font-medium transition ${
              advancedMode
                ? 'border-indigo-500/60 bg-indigo-500/15 text-indigo-200'
                : 'border-white/15 bg-white/[0.03] text-slate-300 hover:border-white/25'
            }`}
          >
            <input
              id="storage-advanced-toggle"
              type="checkbox"
              className="sr-only"
              checked={advancedMode}
              onChange={(e) => toggleAdvancedMode(e.target.checked)}
            />
            <span
              aria-hidden="true"
              className={`relative inline-block h-4 w-7 rounded-full transition-colors ${
                advancedMode ? 'bg-indigo-500' : 'bg-white/15'
              }`}
            >
              <span
                className={`absolute left-0.5 top-0.5 h-3 w-3 rounded-full bg-white transition-transform ${
                  advancedMode ? 'translate-x-3' : 'translate-x-0'
                }`}
              />
            </span>
            <span>Advanced mode</span>
          </label>
          <InfoTooltip
            label="About view modes"
            title="Simple vs. Advanced View"
            content="Simple mode focuses on plain-English storage status and safe cleanup previews. Advanced mode exposes SQLite WAL/freelist page health, config.yml keys, and per-table purge diagnostics."
          />
        </div>
      </div>

      {/* ============================================================
          SIMPLE MODE (DEFAULT) — Clean 3-Card Plain-English Layout
          ============================================================ */}
      {!advancedMode ? (
        <>
          {/* Card 1: Storage Overview */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <h2 className="ss-page-h2">Storage Overview</h2>
            <p className="mt-1 mb-4 text-sm text-gray-500">
              Current disk space used by saved radio recordings and the ScanScribe database.
            </p>

            <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
              {/* Audio Recordings */}
              <div className="flex flex-col justify-between gap-4 rounded border border-white/10 bg-black/25 p-4">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-gray-400">
                      Audio Recordings
                      <InfoTooltip
                        label="Info: Audio Recordings"
                        title="Saved Radio Audio"
                        content="Recordings are organized on disk under audio_storage/YYYY/MM/DD/. Deleting all audio removes the sound files only — your searchable transcripts and incident logs stay intact."
                      />
                    </span>
                    <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-emerald-300">
                      {spanDays} {spanDays === 1 ? 'day' : 'days'} saved
                    </span>
                  </div>
                  <div className="mt-1.5 text-2xl font-bold tabular-nums text-white">
                    {storageQuery.isLoading
                      ? '…'
                      : storageQuery.isError || !audioStats
                        ? '—'
                        : formatStorageSize(audioStats)}
                  </div>
                  <div className="mt-1 truncate text-xs text-gray-400 tabular-nums" title={audioStats?.directory}>
                    {audioStats ? `${audioStats.total_files.toLocaleString()} audio files` : '—'}{' '}
                    {audioStats?.directory ? (
                      <span className="font-mono text-gray-500">· {audioStats.directory}</span>
                    ) : null}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="ss-btn-primary inline-flex items-center gap-1.5"
                    disabled={zipLoading}
                    onClick={() => void onDownloadZip()}
                  >
                    {zipLoading && <Spinner />}
                    <span>{zipLoading ? 'Creating ZIP…' : 'Download ZIP'}</span>
                  </button>
                  <button
                    type="button"
                    className="ss-btn-danger-soft"
                    disabled={!isAdmin || wipeAudioMutation.isPending}
                    title={!isAdmin ? 'Admin only' : undefined}
                    onClick={() => setConfirmWipeAudio((v) => !v)}
                  >
                    {wipeAudioMutation.isPending ? 'Deleting…' : 'Delete All Audio'}
                  </button>
                </div>
              </div>

              {/* Database */}
              <div className="flex flex-col justify-between gap-4 rounded border border-white/10 bg-black/25 p-4">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-gray-400">
                      Database
                      <InfoTooltip
                        label="Info: Database Optimization"
                        title="SQLite Storage & Optimization"
                        content="Deleting old records leaves unused space inside scanscribe.db until compacted. Clicking Optimize Database flushes pending WAL write buffers and shrinks the database file on disk."
                      />
                    </span>
                    {isAdmin && storageHealth ? (
                      reclaimableBytes >= 256 * 1024 ? (
                        <span className="rounded border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-amber-300">
                          {formatBytes(reclaimableBytes)} reclaimable
                        </span>
                      ) : (
                        <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                          Optimized
                        </span>
                      )
                    ) : null}
                  </div>
                  <div className="mt-1.5 text-2xl font-bold tabular-nums text-white">
                    {!isAdmin
                      ? 'Admin only'
                      : overviewQuery.isLoading
                        ? '…'
                        : overviewQuery.isError
                          ? '—'
                          : formatBytes(totalSqliteBytes)}
                  </div>
                  <div className="mt-1 text-xs text-gray-400">
                    Transcriptions, extracted entities, and incidents
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="ss-btn-filter-clear"
                    disabled={!canOptimize || optimizeMutation.isPending}
                    title={!isAdmin ? 'Admin only' : undefined}
                    onClick={() => optimizeMutation.mutate('optimize')}
                  >
                    {optimizeMutation.isPending ? 'Optimizing…' : 'Optimize Database'}
                  </button>
                </div>
              </div>
            </div>

            {confirmWipeAudio && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded border border-red-500/40 bg-red-500/10 p-3">
                <p className="text-xs text-red-200">
                  Permanently delete all saved audio files? Database transcripts stay intact and their audio status becomes &ldquo;file not saved&rdquo;.
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="ss-ghost-sm"
                    onClick={() => setConfirmWipeAudio(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="rounded border border-red-500/50 bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500 cursor-pointer"
                    disabled={wipeAudioMutation.isPending}
                    onClick={() => wipeAudioMutation.mutate()}
                  >
                    {wipeAudioMutation.isPending ? 'Deleting…' : 'Confirm delete all audio'}
                  </button>
                </div>
              </div>
            )}

            {overviewFeedback && (
              <p
                className={`mt-3 text-sm ${overviewFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={overviewFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {overviewFeedback.text}
              </p>
            )}
          </section>

          {/* Card 2: Automatic Cleanup */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <h2 className="ss-page-h2">Automatic Cleanup</h2>
            <p className="mt-1 mb-4 text-sm text-gray-500">
              Control whether audio files are saved and when old recordings and logs are automatically removed.
            </p>

            <div className="flex flex-wrap items-end gap-4">
              <div className="flex flex-col gap-1.5">
                <span className="ss-form-label mb-0 inline-flex items-center gap-1.5">
                  Audio saving
                  <InfoTooltip
                    label="About audio archiving"
                    title="Save Audio Recordings"
                    content="When enabled, incoming radio clips are archived to audio_storage/ for playback and ZIP export. Turn off to store transcripts and extracted entities only."
                  />
                </span>
                <label className="flex h-[38px] cursor-pointer select-none items-center gap-2 rounded border border-white/15 bg-black/30 px-3 text-sm text-gray-200">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={saveAudio}
                    disabled={!isAdmin}
                    onChange={(e) => setSaveAudio(e.target.checked)}
                  />
                  <span>Save audio recordings</span>
                </label>
              </div>

              <div className="flex flex-col gap-1.5">
                <span className="ss-form-label mb-0 inline-flex items-center gap-1.5">
                  Filename safety
                  <InfoTooltip
                    label="About filename sanitization"
                    title="Sanitize Audio Filenames"
                    content="When enabled, replaces Windows/URL-unsafe characters (< > : \u0022 | ? * # %), strips hidden leading dots, prefixes Windows reserved device names, and caps long stems at 180 chars before storage and ZIP export. Path-traversal protection always stays active."
                  />
                </span>
                <label className="flex h-[38px] cursor-pointer select-none items-center gap-2 rounded border border-white/15 bg-black/30 px-3 text-sm text-gray-200">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={sanitizeFilenames}
                    disabled={!isAdmin}
                    onChange={(e) => setSanitizeFilenames(e.target.checked)}
                  />
                  <span>Sanitize audio filenames</span>
                </label>
              </div>

              <div>
                <div className="flex items-center gap-1.5">
                  <label className="ss-form-label" htmlFor="simple-keep-days">
                    Keep data for (days)
                  </label>
                  <InfoTooltip
                    label="About retention window"
                    title="Automatic Retention Window"
                    content="Entries and audio files older than this many days are removed during the scheduled daily cleanup. Set to 0 to keep all history indefinitely."
                  />
                </div>
                <input
                  id="simple-keep-days"
                  type="number"
                  min={0}
                  max={3650}
                  step={1}
                  className="ss-input w-32 tabular-nums"
                  disabled={!isAdmin}
                  value={keepDaysInput}
                  onChange={(e) => setKeepDaysInput(e.target.value)}
                />
              </div>

              <div>
                <div className="flex items-center gap-1.5">
                  <label className="ss-form-label" htmlFor="simple-cleanup-hour">
                    Daily cleanup time
                  </label>
                  <InfoTooltip
                    label="About cleanup schedule"
                    title="Cleanup Schedule"
                    content="Server local hour when the automatic retention job runs each day (requires Keep data > 0 days). Pick a quiet hour when radio traffic is low."
                  />
                </div>
                <select
                  id="simple-cleanup-hour"
                  className="ss-input w-36 tabular-nums"
                  disabled={!isAdmin}
                  value={cleanupHour}
                  onChange={(e) => setCleanupHour(Number(e.target.value))}
                >
                  {hourOptions.map((h) => (
                    <option key={h} value={h}>
                      {formatHour12(h)}
                    </option>
                  ))}
                </select>
              </div>

              <button
                type="button"
                className="ss-btn-primary"
                disabled={!isAdmin || savePolicyMutation.isPending}
                title={!isAdmin ? 'Admin only' : undefined}
                onClick={() => savePolicyMutation.mutate()}
              >
                {savePolicyMutation.isPending ? 'Saving…' : 'Save Policy'}
              </button>
            </div>

            <p className="mt-3 text-xs text-gray-400">
              {savedRetentionDays === 0 ? (
                <>
                  Automatic cleanup is <strong className="text-gray-200">off</strong> (data is kept forever)
                  {savedAudioFlag ? '.' : ' · new audio files are not saved.'}
                </>
              ) : (
                <>
                  Automatic cleanup runs every day at{' '}
                  <strong className="text-gray-200">{formatHour12(savedCleanupHour)}</strong> and deletes data older than{' '}
                  <strong className="text-gray-200">{savedRetentionDays} days</strong>
                  {savedAudioFlag ? '.' : ' (audio saving off).'}
                </>
              )}
            </p>

            {policyFeedback && (
              <p
                className={`mt-2 text-sm ${policyFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={policyFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {policyFeedback.text}
              </p>
            )}
          </section>

          {/* Card 3: Clean Up Old Data Now */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <div className="flex items-center gap-2">
              <h2 className="ss-page-h2">Clean Up Old Data Now</h2>
              <InfoTooltip
                label="Info: Manual Cleanup"
                title="Safe Two-Step Cleanup"
                content="Preview Cleanup runs a read-only dry run so you can inspect exact audio, transcript, and incident counts before anything is deleted. Open incidents are never deleted."
              />
            </div>
            <p className="mt-1 mb-4 text-sm text-gray-500">
              Delete recordings and transcriptions older than a chosen number of days. You can preview what will be removed first.
            </p>

            <div className="flex flex-wrap items-end gap-4">
              <div>
                <label className="ss-form-label" htmlFor="simple-manual-days">
                  Delete data older than (days)
                </label>
                <input
                  id="simple-manual-days"
                  type="number"
                  min={1}
                  max={3650}
                  step={1}
                  className="ss-input w-32 tabular-nums"
                  disabled={!isAdmin}
                  value={manualDaysInput}
                  onChange={(e) => setManualDaysInput(e.target.value)}
                />
              </div>

              <div className="flex h-[38px] items-center gap-1.5">
                <label className="flex cursor-pointer select-none items-center gap-2 text-sm text-gray-300">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={vacuumAfterPurge}
                    disabled={!isAdmin}
                    onChange={(e) => setVacuumAfterPurge(e.target.checked)}
                  />
                  <span>Reclaim disk space after deleting</span>
                </label>
                <InfoTooltip
                  label="About compacting after delete"
                  title="Compact Database After Purge"
                  content="Runs SQLite VACUUM right after deleting expired rows so freed space is returned to the OS filesystem immediately. Briefly locks database writes during compaction."
                />
              </div>

              <button
                type="button"
                className="ss-btn-primary"
                disabled={!isAdmin || purgeMutation.isPending}
                title={!isAdmin ? 'Admin only' : undefined}
                onClick={runPreviewPurge}
              >
                {purgeMutation.isPending && purgeMutation.variables?.dryRun
                  ? 'Checking…'
                  : 'Preview Cleanup'}
              </button>
            </div>

            {purgeResult?.dry_run && (
              <div className="mt-4 rounded border border-white/15 bg-black/30 p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-white">
                    Preview: data older than {manualDaysInput} days (cutoff {purgeResult.cutoff_date ?? '—'})
                  </span>
                  <span className="rounded border border-amber-500/35 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                    Nothing deleted yet
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded border border-white/10 bg-white/[0.02] p-3">
                    <div className="text-base font-semibold tabular-nums text-white">
                      {formatBytes(purgeResult.audio_bytes_freed)}
                    </div>
                    <div className="text-xs text-gray-400 tabular-nums">
                      {(purgeResult.audio_files_deleted ?? 0).toLocaleString()} audio recordings
                    </div>
                  </div>
                  <div className="rounded border border-white/10 bg-white/[0.02] p-3">
                    <div className="text-base font-semibold tabular-nums text-white">
                      {(purgeResult.log_entries ?? 0).toLocaleString()}
                    </div>
                    <div className="text-xs text-gray-400">Transcriptions</div>
                  </div>
                  <div className="rounded border border-white/10 bg-white/[0.02] p-3">
                    <div className="text-base font-semibold tabular-nums text-white">
                      {(purgeResult.events ?? 0).toLocaleString()}
                    </div>
                    <div className="text-xs text-gray-400">Closed incidents</div>
                    <div className="text-[11px] text-gray-500 tabular-nums">
                      {(purgeResult.events_skipped_open ?? 0).toLocaleString()} open preserved
                    </div>
                  </div>
                  <div className="rounded border border-white/10 bg-white/[0.02] p-3">
                    <div className="text-base font-semibold tabular-nums text-white">
                      {relatedRowsTotal.toLocaleString()}
                    </div>
                    <div className="text-xs text-gray-400">Related index &amp; log rows</div>
                  </div>
                </div>

                <details className="mt-3 text-xs text-gray-400">
                  <summary className="w-fit cursor-pointer select-none text-indigo-300 hover:text-indigo-200">
                    Show technical breakdown
                  </summary>
                  <div className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1.5 rounded border border-white/10 bg-white/[0.02] p-3 sm:grid-cols-2 lg:grid-cols-3">
                    {techBreakdownItems.map(([label, value]) => (
                      <div key={label} className="flex justify-between gap-2">
                        <span className="text-gray-400">{label}</span>
                        <strong className="tabular-nums text-gray-200">{value}</strong>
                      </div>
                    ))}
                  </div>
                </details>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-3">
                  <span className="text-xs text-gray-500">Open incidents are never deleted.</span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className="ss-ghost-sm"
                      onClick={() => setPurgeResult(null)}
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      className="rounded border border-red-500/50 bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500 cursor-pointer"
                      disabled={purgeMutation.isPending}
                      onClick={executeLivePurge}
                    >
                      {purgeMutation.isPending && !purgeMutation.variables?.dryRun
                        ? 'Deleting…'
                        : 'Delete Permanently'}
                    </button>
                  </div>
                </div>
              </div>
            )}

            {manualFeedback && (
              <p
                className={`mt-3 text-sm ${manualFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={manualFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {manualFeedback.text}
              </p>
            )}
          </section>
        </>
      ) : (
        /* ============================================================
           ADVANCED MODE — Full 4-Panel SQLite / WAL & Cascade Console
           ============================================================ */
        <>
          {/* 1. Audio storage management */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="ss-page-h2">Audio storage management</h2>
                  {storageHealth?.audio_layout && (
                    <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-300">
                      {storageHealth.audio_layout}
                    </span>
                  )}
                  <InfoTooltip
                    label="Info: Sharded Audio Storage"
                    title="Sharded Disk Layout & Unlink Guard"
                    content="New recordings are sharded by date under audio_storage/YYYY/MM/DD/ with paths stored in log_entries.audio_path. Audio unlinks run before clearing DB paths so OS permission/lock failures never orphan files."
                  />
                </div>
                <p className="mt-1 text-xs text-gray-500">
                  Recorded radio transmissions on disk linked from <code className="font-mono text-gray-400">log_entries.audio_path</code>.
                </p>
              </div>
            </div>

            <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {storageQuery.isLoading ? '…' : (audioStats?.total_files ?? 0).toLocaleString()}
                </div>
                <div className="text-xs text-gray-500">Total audio files</div>
              </div>
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {storageQuery.isLoading ? '…' : audioStats ? formatStorageSize(audioStats) : '—'}
                </div>
                <div className="text-xs text-gray-500">Total audio size</div>
              </div>
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {dbStatsQuery.isLoading ? '…' : `${spanDays} days`}
                </div>
                <div className="truncate text-xs text-gray-500" title={spanText}>
                  {spanText}
                </div>
              </div>
              <div className="min-w-0 rounded border border-white/10 bg-black/25 p-3">
                <div className="truncate font-mono text-sm text-gray-300" title={audioStats?.directory}>
                  {storageQuery.isLoading ? '…' : audioStats?.directory ?? '—'}
                </div>
                <div className="text-xs text-gray-500">Storage directory</div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                className="ss-btn-filter-clear"
                onClick={refreshAllStorageQueries}
              >
                Refresh stats
              </button>
              <button
                type="button"
                className="ss-btn-primary inline-flex items-center gap-1.5"
                disabled={zipLoading}
                onClick={() => void onDownloadZip()}
              >
                {zipLoading && <Spinner />}
                <span>{zipLoading ? 'Creating ZIP…' : 'Download all as ZIP'}</span>
              </button>
              <button
                type="button"
                className="ss-btn-danger-soft"
                disabled={!isAdmin || wipeAudioMutation.isPending}
                title={!isAdmin ? 'Admin only' : undefined}
                onClick={() => setConfirmWipeAudio((v) => !v)}
              >
                {wipeAudioMutation.isPending ? 'Purging…' : 'Purge saved audio'}
              </button>
            </div>

            {confirmWipeAudio && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded border border-red-500/40 bg-red-500/10 p-3">
                <p className="text-xs text-red-200">
                  WARNING: Permanently delete ALL saved audio files? Database entries remain with <code className="font-mono">audio_path = &quot;file not saved&quot;</code>.
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="ss-ghost-sm"
                    onClick={() => setConfirmWipeAudio(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="rounded border border-red-500/50 bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500 cursor-pointer"
                    disabled={wipeAudioMutation.isPending}
                    onClick={() => wipeAudioMutation.mutate()}
                  >
                    {wipeAudioMutation.isPending ? 'Purging…' : 'Confirm purge audio'}
                  </button>
                </div>
              </div>
            )}

            {overviewFeedback && (
              <p
                className={`mt-3 text-sm ${overviewFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={overviewFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {overviewFeedback.text}
              </p>
            )}
          </section>

          {/* 2. SQLite database & WAL health */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="ss-page-h2">SQLite database &amp; WAL health</h2>
                  <InfoTooltip
                    label="Info: SQLite & WAL"
                    title="Write-Ahead Logging & Freelist Pages"
                    content="SQLite writes recent transactions to scanscribe.db-wal before checkpointing them into scanscribe.db. Deleted rows become reusable freelist pages until VACUUM rewrites the database to reclaim OS disk space."
                  />
                </div>
                <p className="mt-1 text-xs text-gray-500">
                  Inspect WAL buffer growth and reclaimable freelist pages after deletions.
                </p>
              </div>
              {storageHealth && (
                <span className="rounded border border-emerald-500/35 bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold uppercase text-emerald-300">
                  PRAGMA journal_mode = {storageHealth.journal_mode}
                </span>
              )}
            </div>

            <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {!isAdmin ? 'Admin only' : overviewQuery.isLoading ? '…' : formatBytes(mainDbBytes)}
                </div>
                <div className="text-xs text-gray-500">Main DB (<code className="font-mono">scanscribe.db</code>)</div>
                <div className="mt-0.5 text-[11px] text-gray-500 tabular-nums">
                  {(storageHealth?.page_count ?? 0).toLocaleString()} pages ·{' '}
                  {storageHealth?.page_size ? `${Math.round(storageHealth.page_size / 1024)} KB` : '—'} page size
                </div>
              </div>
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {!isAdmin ? 'Admin only' : overviewQuery.isLoading ? '…' : formatBytes(walBytes)}
                </div>
                <div className="inline-flex items-center gap-1 text-xs text-gray-500">
                  WAL buffer
                  <InfoTooltip
                    label="Info: WAL buffer"
                    title="WAL Buffer (scanscribe.db-wal)"
                    content="Concurrent reader/writer pages buffered outside scanscribe.db. Use Checkpoint WAL (TRUNCATE) to flush committed frames into the main DB and reset the WAL file to 0 bytes."
                  />
                </div>
                <div className="mt-0.5 text-[11px] text-gray-500 tabular-nums">
                  SHM: {formatBytes(shmBytes)}
                </div>
              </div>
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div
                  className={`text-lg font-semibold tabular-nums ${
                    freelistBytes > 10 * 1024 * 1024 ? 'text-amber-300' : 'text-emerald-300'
                  }`}
                >
                  {!isAdmin ? 'Admin only' : overviewQuery.isLoading ? '…' : `${formatBytes(freelistBytes)} (${freelistPct}%)`}
                </div>
                <div className="inline-flex items-center gap-1 text-xs text-gray-500">
                  Reclaimable freelist pages
                  <InfoTooltip
                    label="Info: Freelist pages"
                    title="SQLite Freelist Reclamation"
                    content="Unused 4 KB pages freed by row purges that SQLite keeps allocated for future writes. Compact DB (VACUUM) rebuilds the database file to return this space to the host disk."
                  />
                </div>
                <div className="mt-0.5 text-[11px] text-gray-500 tabular-nums">
                  {(storageHealth?.freelist_count ?? 0).toLocaleString()} unused pages
                </div>
              </div>
              <div className="rounded border border-white/10 bg-black/25 p-3">
                <div className="text-lg font-semibold tabular-nums text-gray-200">
                  {!isAdmin ? 'Admin only' : overviewQuery.isLoading ? '…' : formatBytes(totalSqliteBytes)}
                </div>
                <div className="text-xs text-gray-500">Total SQLite footprint</div>
                <div className="mt-0.5 text-[11px] text-gray-500">DB + WAL + SHM</div>
              </div>
            </div>

            {isAdmin && totalSqliteBytes > 0 && (
              <div className="mb-4 rounded border border-white/10 bg-black/25 p-3">
                <div
                  className="mb-2 flex h-2 w-full gap-px overflow-hidden rounded-sm bg-white/5"
                  aria-label="SQLite footprint breakdown"
                >
                  <div className="bg-indigo-500 transition-all" style={{ width: `${activeBarPct}%` }} />
                  <div className="bg-amber-500 transition-all" style={{ width: `${freelistBarPct}%` }} />
                  <div className="bg-emerald-500 transition-all" style={{ width: `${walBarPct}%` }} />
                </div>
                <div className="flex flex-wrap gap-4 text-xs text-gray-400 tabular-nums">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="inline-block h-2 w-2 rounded-xs bg-indigo-500" />
                    Active pages: <strong className="text-gray-200">{formatBytes(activeDbBytes)}</strong>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="inline-block h-2 w-2 rounded-xs bg-amber-500" />
                    Reclaimable freelist: <strong className="text-gray-200">{formatBytes(freelistBytes)}</strong>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="inline-block h-2 w-2 rounded-xs bg-emerald-500" />
                    WAL buffer: <strong className="text-gray-200">{formatBytes(walBytes)}</strong>
                  </span>
                </div>
              </div>
            )}

            <div className="flex flex-wrap gap-2.5">
              <button
                type="button"
                className="ss-btn-filter-clear"
                disabled={!isAdmin || optimizeMutation.isPending}
                onClick={() => optimizeMutation.mutate('checkpoint')}
              >
                {optimizeMutation.isPending && optimizeMutation.variables === 'checkpoint'
                  ? 'Checkpointing…'
                  : 'Checkpoint WAL (TRUNCATE)'}
              </button>
              <button
                type="button"
                className="rounded border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-sm font-medium text-amber-200 transition hover:bg-amber-500/25 disabled:opacity-45 cursor-pointer"
                disabled={!isAdmin || optimizeMutation.isPending}
                onClick={() => optimizeMutation.mutate('vacuum')}
              >
                {optimizeMutation.isPending && optimizeMutation.variables === 'vacuum'
                  ? 'Compacting…'
                  : 'Compact DB (VACUUM)'}
              </button>
            </div>

            {dbFeedback && (
              <p
                className={`mt-3 text-sm ${dbFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={dbFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {dbFeedback.text}
              </p>
            )}
          </section>

          {/* 3. Scheduled retention & audio policy */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <div className="flex items-center gap-2">
              <h2 className="ss-page-h2">Scheduled retention &amp; audio policy</h2>
              <InfoTooltip
                label="Info: Scheduled retention policy"
                title="Live config.yml Persistence"
                content="Updates storage.save_audio_for_playback, retention_days, and cleanup_hour in config.yml via PUT /api/maintenance/retention-config and reloads Settings in memory without restarting Whisper."
              />
            </div>
            <p className="mt-1 mb-4 text-xs text-gray-500">
              Update <code className="font-mono text-gray-400">config.yml</code> storage policy keys without opening the raw YAML editor.
            </p>

            <div className="flex flex-wrap items-end gap-4">
              <div className="flex flex-col gap-1.5">
                <span className="ss-form-label mb-0">Recording persistence</span>
                <label className="flex h-[38px] cursor-pointer select-none items-center gap-2 rounded border border-white/15 bg-black/30 px-3 text-sm text-gray-200">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={saveAudio}
                    disabled={!isAdmin}
                    onChange={(e) => setSaveAudio(e.target.checked)}
                  />
                  <span>
                    Save audio (<code className="font-mono text-xs text-indigo-300">save_audio_for_playback</code>)
                  </span>
                </label>
              </div>

              <div className="flex flex-col gap-1.5">
                <span className="ss-form-label mb-0 inline-flex items-center gap-1.5">
                  Filename normalization
                  <InfoTooltip
                    label="About filename sanitization"
                    title="Sanitize Audio Filenames"
                    content="Replaces <>:\u0022|?*#% with _, strips leading/trailing dots, prefixes Windows device names, and clamps stems to 180 chars during upload and sharded archival (after metadata parsing). Traversal and control-char defense remain unconditionally enforced."
                  />
                </span>
                <label className="flex h-[38px] cursor-pointer select-none items-center gap-2 rounded border border-white/15 bg-black/30 px-3 text-sm text-gray-200">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={sanitizeFilenames}
                    disabled={!isAdmin}
                    onChange={(e) => setSanitizeFilenames(e.target.checked)}
                  />
                  <span>
                    Sanitize filenames (<code className="font-mono text-xs text-indigo-300">sanitize_audio_filenames</code>)
                  </span>
                </label>
              </div>

              <div>
                <label className="ss-form-label" htmlFor="adv-keep-days">
                  Retention window (<code className="font-mono text-xs text-indigo-300">retention_days</code>, 0 = forever)
                </label>
                <input
                  id="adv-keep-days"
                  type="number"
                  min={0}
                  max={3650}
                  step={1}
                  className="ss-input w-36 tabular-nums"
                  disabled={!isAdmin}
                  value={keepDaysInput}
                  onChange={(e) => setKeepDaysInput(e.target.value)}
                />
              </div>

              <div>
                <label className="ss-form-label" htmlFor="adv-cleanup-hour">
                  Daily cleanup hour (<code className="font-mono text-xs text-indigo-300">cleanup_hour</code>)
                </label>
                <select
                  id="adv-cleanup-hour"
                  className="ss-input w-36 tabular-nums"
                  disabled={!isAdmin}
                  value={cleanupHour}
                  onChange={(e) => setCleanupHour(Number(e.target.value))}
                >
                  {hourOptions.map((h) => (
                    <option key={h} value={h}>
                      {formatHour24(h)}
                    </option>
                  ))}
                </select>
              </div>

              <button
                type="button"
                className="ss-btn-primary"
                disabled={!isAdmin || savePolicyMutation.isPending}
                onClick={() => savePolicyMutation.mutate()}
              >
                {savePolicyMutation.isPending ? 'Saving…' : 'Save policy'}
              </button>
            </div>

            <p className="mt-3 text-xs text-gray-400">
              {savedRetentionDays === 0 ? (
                <>
                  Active schedule: retention set to <strong className="text-gray-200">keep forever (0 days)</strong>. Automatic cleanup is idle
                  {savedAudioFlag ? '.' : ' (new audio files are not written to disk).'}
                </>
              ) : (
                <>
                  Active schedule: automatic purge runs daily at{' '}
                  <strong className="text-gray-200">{formatHour24(savedCleanupHour)}</strong> deleting records and audio older than{' '}
                  <strong className="text-gray-200">{savedRetentionDays} days</strong>
                  {savedAudioFlag ? '.' : ' (audio saving disabled).'}
                </>
              )}
            </p>

            {policyFeedback && (
              <p
                className={`mt-2 text-sm ${policyFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={policyFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {policyFeedback.text}
              </p>
            )}
          </section>

          {/* 4. Manual data retention cleanup */}
          <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
            <div className="flex items-center gap-2">
              <h2 className="ss-page-h2">Manual data retention cleanup</h2>
              <InfoTooltip
                label="Info: Purge engine"
                title="Zero-Leftover Cascade Purge"
                content="Audio files are unlinked before DB rows are deleted; failed unlinks preserve the DB row and dependents. Explicitly deletes span_store, entity_observations, event_transcript_links, closed events, hour_summaries, and pipeline_debug_log (protected by a 409 concurrency lock). Open events are always skipped."
              />
            </div>
            <p className="mt-1 mb-4 text-xs text-gray-500">
              Preview exact deletions across transmissions, audio files, spans, NER observations, closed events, hour summaries, and debug logs via{' '}
              <code className="font-mono text-gray-400">POST /api/maintenance/purge</code>.
            </p>

            <div className="flex flex-wrap items-end gap-4">
              <div>
                <label className="ss-form-label" htmlFor="adv-manual-days">
                  Delete data older than (days)
                </label>
                <input
                  id="adv-manual-days"
                  type="number"
                  min={1}
                  max={3650}
                  step={1}
                  className="ss-input w-32 tabular-nums"
                  disabled={!isAdmin}
                  value={manualDaysInput}
                  onChange={(e) => setManualDaysInput(e.target.value)}
                />
              </div>

              <div className="flex h-[38px] items-center gap-1.5">
                <label className="flex cursor-pointer select-none items-center gap-2 text-sm text-gray-300">
                  <input
                    type="checkbox"
                    className="rounded border-white/20 bg-black/40 text-indigo-500"
                    checked={vacuumAfterPurge}
                    disabled={!isAdmin}
                    onChange={(e) => setVacuumAfterPurge(e.target.checked)}
                  />
                  <span>
                    Compact database (<code className="font-mono text-xs text-indigo-300">VACUUM</code>) after purge
                  </span>
                </label>
                <InfoTooltip
                  label="About post-purge compaction"
                  title="Post-Purge WAL Checkpoint + VACUUM"
                  content="Executes PRAGMA wal_checkpoint(TRUNCATE) and VACUUM immediately after deleting rows. Takes an exclusive write lock briefly — avoid while heavy SDR ingest is active."
                />
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className="ss-btn-filter-clear"
                  disabled={!isAdmin || purgeMutation.isPending}
                  onClick={runPreviewPurge}
                >
                  {purgeMutation.isPending && purgeMutation.variables?.dryRun
                    ? 'Previewing…'
                    : 'Preview cleanup (Dry Run)'}
                </button>
                <button
                  type="button"
                  className="ss-btn-danger-soft"
                  disabled={!isAdmin || purgeMutation.isPending}
                  onClick={() => {
                    if (parseManualDays() != null) setConfirmDirectPurge(true)
                  }}
                >
                  Run cleanup
                </button>
              </div>
            </div>

            {confirmDirectPurge && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded border border-red-500/40 bg-red-500/10 p-3">
                <p className="text-xs text-red-200">
                  Permanently delete transmissions, audio files, dependents, and closed events older than {manualDaysInput} days?
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="ss-ghost-sm"
                    onClick={() => setConfirmDirectPurge(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="rounded border border-red-500/50 bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500 cursor-pointer"
                    disabled={purgeMutation.isPending}
                    onClick={executeLivePurge}
                  >
                    {purgeMutation.isPending ? 'Purging…' : 'Confirm permanent delete'}
                  </button>
                </div>
              </div>
            )}

            {purgeResult && (
              <div className="mt-4 overflow-hidden rounded border border-white/15 bg-black/30">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 bg-white/[0.03] px-3 py-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                        purgeResult.dry_run
                          ? 'border-amber-500/35 bg-amber-500/15 text-amber-300'
                          : 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
                      }`}
                    >
                      {purgeResult.dry_run ? 'Dry Run Preview (No changes written)' : 'Purge Executed'}
                    </span>
                    <span className="text-xs text-gray-200 tabular-nums">
                      Cutoff &lt; {purgeResult.cutoff_date ?? '—'}
                    </span>
                  </div>
                  <span className="text-xs text-gray-400">
                    {purgeResult.vacuumed ? 'VACUUM compacted DB' : 'Zero FK leftovers'}
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-px bg-white/10 sm:grid-cols-2 lg:grid-cols-3">
                  {techBreakdownItems.map(([label, value]) => (
                    <div key={label} className="flex items-center justify-between gap-2 bg-[#0b0d13] px-3 py-2">
                      <span className="text-xs text-gray-400">{label}</span>
                      <span className="text-xs font-semibold tabular-nums text-white">{value}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {manualFeedback && (
              <p
                className={`mt-3 text-sm ${manualFeedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
                role={manualFeedback.tone === 'err' ? 'alert' : 'status'}
              >
                {manualFeedback.text}
              </p>
            )}
          </section>
        </>
      )}
    </div>
  )
}
