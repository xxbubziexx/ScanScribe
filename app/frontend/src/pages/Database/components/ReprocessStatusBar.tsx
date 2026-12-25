import { Spinner } from '@/components/ui/Spinner'
import type { ReprocessStatusResponse } from '@/types/logs'

export interface ReprocessStatusBarProps {
  status: ReprocessStatusResponse | undefined
  isAdmin: boolean
  isCancelling: boolean
  onCancelQueue: () => void
}

export function ReprocessStatusBar({
  status,
  isAdmin,
  isCancelling,
  onCancelQueue,
}: ReprocessStatusBarProps) {
  if (!status) return null
  const { queued, running, completed_recent, live_queue_count, processor_running, processor_paused, active_job, recent_failures } =
    status

  const hasPending = queued > 0 || running > 0
  if (!hasPending && recent_failures.length === 0) return null

  const totalBatch = completed_recent + queued + running
  const progressPct = hasPending && totalBatch > 0 ? Math.round((completed_recent / totalBatch) * 100) : 0

  let headline = ''
  let toneClass = 'border-indigo-500/35 bg-indigo-500/[0.08] text-indigo-100'
  if (running > 0 && active_job) {
    headline = `Reprocessing #${active_job.log_entry_id}${queued > 0 ? ` · ${queued} queued` : ''}`
  } else if (queued > 0 && live_queue_count > 0) {
    headline = `Yielding to live ingest (${live_queue_count} live ahead · ${queued} queued)`
    toneClass = 'border-amber-500/35 bg-amber-500/[0.08] text-amber-100'
  } else if (queued > 0 && processor_paused) {
    headline = `Reprocess queue paused (${queued} queued — resume watcher to run)`
    toneClass = 'border-amber-500/35 bg-amber-500/[0.08] text-amber-100'
  } else if (queued > 0 && !processor_running) {
    headline = `Waiting for processor (${queued} queued — start watcher to run)`
    toneClass = 'border-amber-500/35 bg-amber-500/[0.08] text-amber-100'
  } else if (queued > 0) {
    headline = `Reprocess queue ready (${queued} queued — starting when idle)`
  } else {
    headline = `${recent_failures.length} recent reprocess failure${recent_failures.length === 1 ? '' : 's'}`
    toneClass = 'border-rose-500/35 bg-rose-500/[0.08] text-rose-100'
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex shrink-0 flex-wrap items-center justify-between gap-3 border-b px-4 py-2 text-xs sm:px-5 ${toneClass}`}
    >
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
        <div className="flex min-w-0 items-center gap-2 font-medium">
          {running > 0 && <Spinner size={12} />}
          <span className="truncate">{headline}</span>
        </div>

        {hasPending && totalBatch > 0 && (
          <div className="flex items-center gap-2">
            <div
              role="progressbar"
              aria-label="Reprocess queue progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progressPct}
              className="h-1.5 w-28 overflow-hidden rounded-sm bg-white/10"
            >
              <div
                className={`h-full rounded-sm transition-[width] duration-200 ${
                  live_queue_count > 0 || processor_paused || !processor_running
                    ? 'bg-amber-400'
                    : 'bg-indigo-400'
                }`}
                style={{ width: `${Math.max(progressPct, running > 0 ? 5 : 0)}%` }}
              />
            </div>
            <span className="font-mono text-[11px] tabular-nums opacity-80">
              {completed_recent}/{totalBatch}
            </span>
          </div>
        )}

        {recent_failures.length > 0 && (
          <span
            className="truncate font-mono text-[11px] text-rose-300"
            title={recent_failures.map((f) => `#${f.log_entry_id}: ${f.error ?? 'failed'}`).join('\n')}
          >
            Last error: #{recent_failures[0].log_entry_id} — {recent_failures[0].error || 'failed'}
          </span>
        )}
      </div>

      {isAdmin && queued > 0 && (
        <button
          type="button"
          className="ss-btn-ghost h-6 shrink-0 border-white/15 px-2.5 text-[11px] text-slate-200 hover:border-rose-500/40 hover:bg-rose-500/15 hover:text-rose-200 cursor-pointer disabled:opacity-50"
          onClick={onCancelQueue}
          disabled={isCancelling}
        >
          {isCancelling ? 'Cancelling…' : 'Cancel Queue'}
        </button>
      )}
    </div>
  )
}
