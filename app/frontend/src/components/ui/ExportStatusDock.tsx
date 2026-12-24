import { useEffect, useState, useSyncExternalStore } from 'react'
import { Icon } from '@/components/ui/Icon'
import { exportTracker, type ExportJob, type ExportPhase } from '@/lib/exportTracker'
import { formatBytes } from '@/pages/Database/utils/formatBytes'

function isActivePhase(phase: ExportPhase): boolean {
  return phase === 'preparing' || phase === 'downloading' || phase === 'saving'
}

function formatElapsed(ms: number): string {
  const safeMs = Math.max(0, ms)
  const totalSec = safeMs / 1000
  if (totalSec < 60) {
    return `${totalSec.toFixed(1)}s`
  }
  const mins = Math.floor(totalSec / 60)
  const secs = Math.floor(totalSec % 60)
  return `${mins}m ${String(secs).padStart(2, '0')}s`
}

function formatSpeed(bytesPerSecond: number): string | null {
  if (!Number.isFinite(bytesPerSecond) || bytesPerSecond <= 0) return null
  return `${formatBytes(bytesPerSecond)}/s`
}

interface StageRailProps {
  phase: ExportPhase
}

function StageRail({ phase }: StageRailProps) {
  const isError = phase === 'error'
  const isCancelled = phase === 'cancelled'
  const isComplete = phase === 'complete'

  const stage1Done = phase === 'downloading' || phase === 'saving' || isComplete
  const stage1Active = phase === 'preparing'
  const stage2Done = phase === 'saving' || isComplete
  const stage2Active = phase === 'downloading'
  const stage3Done = isComplete
  const stage3Active = phase === 'saving'

  const stepClass = (done: boolean, active: boolean) => {
    if (isError && active) return 'text-rose-300'
    if (done) return 'text-emerald-400'
    if (active) return 'text-indigo-300 font-medium'
    if (isCancelled) return 'text-slate-500'
    return 'text-slate-500'
  }

  return (
    <div className="flex items-center gap-1.5 text-[10px] tracking-[0.02em]">
      <span className={`inline-flex items-center gap-1 ${stepClass(stage1Done, stage1Active)}`}>
        {stage1Done ? <Icon name="check" size={10} /> : <span>1.</span>}
        <span>Generating</span>
      </span>
      <span className="text-slate-600">→</span>
      <span className={`inline-flex items-center gap-1 ${stepClass(stage2Done, stage2Active)}`}>
        {stage2Done ? <Icon name="check" size={10} /> : <span>2.</span>}
        <span>Transferring</span>
      </span>
      <span className="text-slate-600">→</span>
      <span className={`inline-flex items-center gap-1 ${stepClass(stage3Done, stage3Active)}`}>
        {stage3Done ? <Icon name="check" size={10} /> : <span>3.</span>}
        <span>Saved</span>
      </span>
    </div>
  )
}

interface ExportJobCardProps {
  job: ExportJob
  now: number
}

function ExportJobCard({ job, now }: ExportJobCardProps) {
  const active = isActivePhase(job.phase)
  const elapsedMs = (job.finishedAt ?? now) - job.startedAt
  const hasTotal = typeof job.totalBytes === 'number' && job.totalBytes > 0
  const percent =
    job.phase === 'complete' || job.phase === 'saving'
      ? 100
      : job.phase === 'downloading' && hasTotal
        ? Math.min(100, Math.round((job.loadedBytes / job.totalBytes!) * 100))
        : null

  const indeterminate =
    job.phase === 'preparing' || (job.phase === 'downloading' && !hasTotal)

  const borderClass =
    job.phase === 'complete'
      ? 'border-emerald-500/40'
      : job.phase === 'error'
        ? 'border-rose-500/45'
        : job.phase === 'cancelled'
          ? 'border-slate-600/50'
          : 'border-[#273147]'

  const barFillClass =
    job.phase === 'complete'
      ? 'bg-emerald-500'
      : job.phase === 'error'
        ? 'bg-rose-500'
        : job.phase === 'cancelled'
          ? 'bg-slate-500'
          : 'bg-indigo-500'

  const formatBadgeClass =
    job.format === 'ZIP'
      ? 'border-amber-500/35 bg-amber-500/15 text-amber-300'
      : 'border-indigo-500/35 bg-indigo-500/15 text-indigo-300'

  const speedText = job.phase === 'downloading' ? formatSpeed(job.bytesPerSecond) : null

  return (
    <div
      role="status"
      className={`rounded-sm border bg-[#0e121c]/95 px-3 py-2.5 text-xs text-slate-200 shadow-2xl backdrop-blur-md ${borderClass}`}
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={`shrink-0 rounded-sm border px-1.5 py-0.5 font-mono text-[9.5px] font-semibold tracking-wider ${formatBadgeClass}`}
          >
            {job.format}
          </span>
          <span className="truncate font-medium text-slate-100" title={job.label}>
            {job.label}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <span className="font-mono text-[10.5px] tabular-nums text-slate-400">
            {formatElapsed(elapsedMs)}
          </span>
          {active && job.cancellable ? (
            <button
              type="button"
              onClick={() => exportTracker.cancelJob(job.id)}
              className="rounded-sm border border-white/10 bg-white/[0.04] px-1.5 py-0.5 text-[10px] font-medium text-slate-300 hover:border-rose-500/40 hover:bg-rose-500/15 hover:text-rose-200 cursor-pointer"
            >
              Cancel
            </button>
          ) : !active ? (
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => exportTracker.dismissJob(job.id)}
              className="flex h-5 w-5 items-center justify-center rounded-sm text-slate-400 hover:bg-white/10 hover:text-white cursor-pointer"
            >
              <Icon name="close" size={12} />
            </button>
          ) : null}
        </div>
      </div>

      {/* Stage Rail */}
      <div className="mt-2">
        <StageRail phase={job.phase} />
      </div>

      {/* Progress Bar */}
      <div
        role="progressbar"
        aria-label={job.label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent ?? undefined}
        className="mt-2 h-1.5 w-full overflow-hidden rounded-sm bg-white/[0.07]"
      >
        {indeterminate ? (
          <div className={`h-full rounded-sm ss-export-bar-indeterminate ${barFillClass}`} />
        ) : (
          <div
            className={`h-full rounded-sm transition-[width] duration-150 ${barFillClass}`}
            style={{ width: `${percent ?? 100}%` }}
          />
        )}
      </div>

      {/* Telemetry Line */}
      <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] tabular-nums">
        {job.phase === 'preparing' && (
          <span className="truncate text-slate-400">
            Building on server…{job.summary ? ` · ${job.summary}` : ''}
          </span>
        )}
        {job.phase === 'downloading' && (
          <>
            <span className="truncate text-slate-300">
              {hasTotal
                ? `${formatBytes(job.loadedBytes)} / ${formatBytes(job.totalBytes!)} · ${percent}%`
                : `${formatBytes(job.loadedBytes)} received`}
            </span>
            {speedText && <span className="shrink-0 text-slate-400">{speedText}</span>}
          </>
        )}
        {job.phase === 'saving' && (
          <span className="truncate text-indigo-300">Saving file…</span>
        )}
        {job.phase === 'complete' && (
          <span className="truncate text-emerald-300" title={job.filename ?? undefined}>
            {[
              job.loadedBytes > 0 ? formatBytes(job.loadedBytes) : null,
              job.summary,
              job.filename,
            ]
              .filter(Boolean)
              .join(' · ') || 'Complete'}
          </span>
        )}
        {job.phase === 'error' && (
          <span className="truncate text-rose-300" title={job.error ?? undefined}>
            {job.error || 'Export failed'}
          </span>
        )}
        {job.phase === 'cancelled' && (
          <span className="truncate text-slate-400">Export cancelled</span>
        )}
      </div>
    </div>
  )
}

export function ExportStatusDock() {
  const jobs = useSyncExternalStore(exportTracker.subscribe, exportTracker.getSnapshot)
  const hasActive = jobs.some((job) => isActivePhase(job.phase))
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!hasActive) return
    setNow(Date.now())
    const timer = window.setInterval(() => {
      setNow(Date.now())
    }, 100)
    return () => window.clearInterval(timer)
  }, [hasActive])

  if (jobs.length === 0) return null

  return (
    <div className="flex flex-col gap-2" aria-label="Export status">
      {jobs.map((job) => (
        <ExportJobCard key={job.id} job={job} now={now} />
      ))}
    </div>
  )
}
