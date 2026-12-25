import { useEffect, useMemo, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Icon } from '@/components/ui/Icon'
import { Spinner } from '@/components/ui/Spinner'
import { useToast } from '@/context/ToastContext'
import { logsApi } from '@/lib/logs'
import { errorMessage } from '@/types/api'
import type { LogListEntry, ReprocessEnqueueResponse } from '@/types/logs'

export interface ReprocessModalProps {
  open: boolean
  rows: LogListEntry[]
  selectedIds: number[]
  onClose: () => void
  onSubmitted: (res: ReprocessEnqueueResponse) => void
}

export function ReprocessModal({
  open,
  rows,
  selectedIds,
  onClose,
  onSubmitted,
}: ReprocessModalProps) {
  const { addToast } = useToast()
  const [refreshNer, setRefreshNer] = useState(true)
  const [skipReviewed, setSkipReviewed] = useState(true)

  useEffect(() => {
    if (!open) return
    setRefreshNer(true)
    setSkipReviewed(true)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  const summary = useMemo(() => {
    let withAudio = 0
    let withoutAudio = 0
    let reviewed = 0
    for (const row of rows) {
      if (row.audio_path && row.audio_path !== 'file not saved') {
        withAudio += 1
      } else {
        withoutAudio += 1
      }
      if (row.is_reviewed) {
        reviewed += 1
      }
    }
    const unknownCount = Math.max(0, selectedIds.length - rows.length)
    return { total: selectedIds.length, withAudio, withoutAudio, reviewed, unknownCount }
  }, [rows, selectedIds])

  const mutation = useMutation({
    mutationFn: () =>
      logsApi.reprocess({
        ids: selectedIds,
        refresh_ner: refreshNer,
        skip_reviewed: skipReviewed,
      }),
    onSuccess: (res) => {
      const parts: string[] = []
      if (res.queued > 0) parts.push(`Queued ${res.queued} clip${res.queued === 1 ? '' : 's'}`)
      if (res.already_queued > 0) parts.push(`${res.already_queued} already queued`)
      if (res.skipped_no_audio > 0) parts.push(`${res.skipped_no_audio} without audio`)
      if (res.skipped_reviewed > 0) parts.push(`${res.skipped_reviewed} reviewed skipped`)
      addToast(parts.join(' · ') || 'No clips queued', res.queued > 0 ? 'success' : 'info')
      onSubmitted(res)
      onClose()
    },
    onError: (e: unknown) => {
      addToast(errorMessage(e, 'Failed to queue reprocessing'), 'error')
    },
  })

  if (!open) return null

  const singleRow = rows.length === 1 && summary.total === 1 ? rows[0] : null
  const canSubmit = summary.total > 0 && (summary.withAudio > 0 || summary.unknownCount > 0)

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reprocess-modal-title"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-sm border border-[#273147] bg-[#0e121c] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-[#1c2334] bg-[#121726] px-4 py-3">
          <div>
            <h3 id="reprocess-modal-title" className="text-sm font-semibold text-slate-100">
              Schedule for Reprocessing
            </h3>
            <p className="mt-0.5 font-mono text-[11px] text-slate-400">
              {singleRow
                ? `#${singleRow.id} · ${singleRow.filename}`
                : `${summary.total.toLocaleString()} transmission${summary.total === 1 ? '' : 's'} selected`}
            </p>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="flex h-7 w-7 items-center justify-center rounded-sm text-slate-400 hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <Icon name="close" size={14} />
          </button>
        </div>

        <div className="space-y-4 p-4 text-xs text-slate-300">
          <div className="rounded-sm border border-[#1f293d] bg-[#090d16] p-3">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px]">
              <span className="text-slate-200">
                <span className="font-semibold text-sky-300">{summary.withAudio}</span> with audio
              </span>
              {summary.withoutAudio > 0 && (
                <span className="text-amber-300">
                  <span className="font-semibold">{summary.withoutAudio}</span> without saved audio
                </span>
              )}
              {summary.reviewed > 0 && (
                <span className="text-emerald-300">
                  <span className="font-semibold">{summary.reviewed}</span> reviewed
                </span>
              )}
              {summary.unknownCount > 0 && (
                <span className="text-slate-400">
                  +{summary.unknownCount} on other page{summary.unknownCount === 1 ? '' : 's'}
                </span>
              )}
            </div>
            <p className="mt-2 leading-relaxed text-slate-400">
              Queued clips run automatically through the configured Whisper model whenever live
              ingest is idle. Rows update in place without creating duplicates or re-triggering
              OpenRouter alerts.
            </p>
          </div>

          <div className="space-y-2.5">
            <label className="flex cursor-pointer items-start gap-2.5 rounded-sm border border-[#1c2334] bg-[#101522] p-2.5 transition-colors hover:border-[#2a354d]">
              <input
                type="checkbox"
                checked={refreshNer}
                onChange={(e) => setRefreshNer(e.target.checked)}
                className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-indigo-500 cursor-pointer"
              />
              <span>
                <span className="block font-medium text-slate-100">
                  Refresh local NER &amp; classification
                </span>
                <span className="mt-0.5 block text-[11px] text-slate-400">
                  Re-runs local ModernBERT on the updated transcript to refresh spans and entities
                  in place (no OpenRouter LLM calls).
                </span>
              </span>
            </label>

            {summary.reviewed > 0 && (
              <label className="flex cursor-pointer items-start gap-2.5 rounded-sm border border-[#1c2334] bg-[#101522] p-2.5 transition-colors hover:border-[#2a354d]">
                <input
                  type="checkbox"
                  checked={skipReviewed}
                  onChange={(e) => setSkipReviewed(e.target.checked)}
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-indigo-500 cursor-pointer"
                />
                <span>
                  <span className="block font-medium text-slate-100">
                    Skip reviewed transcripts
                  </span>
                  <span className="mt-0.5 block text-[11px] text-slate-400">
                    Protects Fine-Tuning Dataset edits from being overwritten by Whisper.
                  </span>
                </span>
              </label>
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#1c2334] bg-[#121726] px-4 py-3">
          <button
            type="button"
            className="ss-btn-ghost h-8 px-3 text-xs cursor-pointer"
            onClick={onClose}
            disabled={mutation.isPending}
          >
            Cancel
          </button>
          <button
            type="button"
            className="ss-btn-primary inline-flex h-8 items-center gap-1.5 px-3 text-xs cursor-pointer disabled:opacity-50"
            onClick={() => mutation.mutate()}
            disabled={!canSubmit || mutation.isPending}
          >
            {mutation.isPending && <Spinner />}
            <span>{mutation.isPending ? 'Queueing…' : 'Queue for Reprocessing'}</span>
          </button>
        </div>
      </div>
    </div>
  )
}
