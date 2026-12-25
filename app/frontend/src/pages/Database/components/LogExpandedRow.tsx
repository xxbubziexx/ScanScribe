import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useToast } from '@/context/ToastContext'
import { logsApi } from '@/lib/logs'
import { errorMessage } from '@/types/api'
import type { LogListEntry } from '@/types/logs'
import {
  formatScorePct,
  getEntityLabelClasses,
  getSeqLabelMeta,
} from '@/pages/DataExplorer/utils/classificationStyles'
import { formatBytes } from '../utils/formatBytes'
import { ScAudioPlayer } from './ScAudioPlayer'

function confidenceTone(confidence: number | null | undefined): string {
  if (confidence == null || !Number.isFinite(confidence)) return 'text-slate-400'
  const pct = confidence * 100
  if (pct >= 85) return 'text-emerald-400'
  if (pct >= 65) return 'text-amber-300'
  return 'text-rose-400'
}

export interface LogExpandedRowProps {
  row: LogListEntry
  showUnreview?: boolean
  isAdmin?: boolean
  reprocessState?: 'running' | 'queued' | null
  onScheduleReprocess?: (row: LogListEntry) => void
}

export function LogExpandedRow({
  row,
  showUnreview = false,
  isAdmin = false,
  reprocessState = null,
  onScheduleReprocess,
}: LogExpandedRowProps) {
  const hasAudio = !!row.audio_path && row.audio_path !== 'file not saved'
  const audioSrc = hasAudio ? `/${row.audio_path}` : ''
  const ts = row.timestamp
    ? new Date(row.timestamp).toLocaleString(undefined, {
        dateStyle: 'short',
        timeStyle: 'medium',
      })
    : '—'
  const confidence = row.confidence != null ? `${Math.round(row.confidence * 100)}%` : '—'

  const [text, setText] = useState(row.corrected_transcript ?? row.transcript ?? '')
  const [copied, setCopied] = useState(false)
  const copyTimerRef = useRef<number | null>(null)
  const queryClient = useQueryClient()
  const { addToast } = useToast()

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current)
      }
    }
  }, [])

  const copyTranscript = () => {
    void navigator.clipboard.writeText(text).then(() => {
      setCopied(true)
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current)
      }
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 1500)
    })
  }

  const reviewMutation = useMutation({
    mutationFn: (newText: string) => logsApi.review(row.id, newText),
    onSuccess: () => {
      addToast('Transcript updated', 'success')
      void queryClient.invalidateQueries({ queryKey: ['database-logs'] })
      void queryClient.invalidateQueries({ queryKey: ['dataset-logs'] })
    },
    onError: (e: unknown) => addToast(errorMessage(e, 'Update failed'), 'error'),
  })

  const unreviewMutation = useMutation({
    mutationFn: () => logsApi.unreview(row.id),
    onSuccess: () => {
      addToast('Removed from dataset', 'success')
      void queryClient.invalidateQueries({ queryKey: ['dataset-logs'] })
      void queryClient.invalidateQueries({ queryKey: ['database-logs'] })
      void queryClient.invalidateQueries({ queryKey: ['database-overview'] })
    },
    onError: (e: unknown) => addToast(errorMessage(e, 'Remove failed'), 'error'),
  })

  return (
    <div className="ss-db-expand">
      <div className="ss-db-expand-inner">
        <div className="ss-db-expand-meta">
          <div className="ss-db-expand-strip">
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">ID</span>
              <span className="ss-db-expand-value font-mono font-semibold text-slate-300">#{row.id}</span>
            </div>
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">Talkgroup</span>
              <span className="ss-db-expand-value font-semibold text-sky-300">
                {row.talkgroup || '—'}
              </span>
            </div>
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">Date &amp; Time</span>
              <span className="ss-db-expand-value font-mono text-slate-200">{ts}</span>
            </div>
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">Duration</span>
              <span className="ss-db-expand-value font-mono font-semibold text-amber-300">
                {typeof row.duration === 'number' ? `${row.duration.toFixed(2)}s` : '—'}
              </span>
            </div>
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">File Size</span>
              <span className="ss-db-expand-value font-mono text-slate-300">
                {formatBytes(row.file_size || 0)}
              </span>
            </div>
            <div className="ss-db-expand-field">
              <span className="ss-db-expand-label">Confidence</span>
              <span className={`ss-db-expand-value font-mono font-semibold ${confidenceTone(row.confidence)}`}>
                {confidence}
              </span>
            </div>
          </div>

          <div className="ss-db-expand-files">
            <div className="flex items-baseline gap-1.5 min-w-0">
              <span className="shrink-0 text-[10px] font-semibold uppercase tracking-[0.06em] text-slate-500">
                File
              </span>
              <span className="break-all font-mono text-[11px] text-slate-300">
                {row.filename || '—'}
              </span>
            </div>
            <div className="flex items-baseline gap-1.5 min-w-0">
              <span className="shrink-0 text-[10px] font-semibold uppercase tracking-[0.06em] text-slate-500">
                Path
              </span>
              <span className="break-all font-mono text-[11px] text-slate-500">
                {row.audio_path || '—'}
              </span>
            </div>
          </div>
          {(row.radio_id ||
            row.radio_alias ||
            row.system_name ||
            row.tgid ||
            row.frequency ||
            (row.extra_metadata && Object.keys(row.extra_metadata).length > 0)) ? (
            <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-[#1c2233] pt-2 text-[11px]">
              <span className="text-[10px] font-semibold uppercase tracking-[0.06em] text-slate-500">
                Radio Metadata
              </span>
              {row.radio_id ? (
                <span className="rounded-sm border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                  RID {row.radio_id}
                </span>
              ) : null}
              {row.radio_alias ? (
                <span className="rounded-sm border border-teal-500/30 bg-teal-500/15 px-1.5 py-0.5 text-[10px] font-medium text-teal-300">
                  {row.radio_alias}
                </span>
              ) : null}
              {row.system_name ? (
                <span className="rounded-sm border border-sky-500/30 bg-sky-500/15 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                  SYS {row.system_name}
                </span>
              ) : null}
              {row.tgid ? (
                <span className="rounded-sm border border-indigo-500/30 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                  TGID {row.tgid}
                </span>
              ) : null}
              {row.frequency ? (
                <span className="rounded-sm border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                  {row.frequency} MHz
                </span>
              ) : null}
              {row.extra_metadata
                ? Object.entries(row.extra_metadata).map(([k, v]) => (
                    <span
                      key={k}
                      className="rounded-sm border border-white/10 bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                    >
                      {k}: {String(v)}
                    </span>
                  ))
                : null}
            </div>
          ) : null}
          {row.classification ? (() => {
            const cls = row.classification
            const seqMeta = getSeqLabelMeta(cls.seq_label)
            const entityEntries = Object.entries(cls.entities || {}).flatMap(([lbl, vals]) =>
              (vals || []).map((v) => ({ label: lbl, value: v })),
            )
            return (
              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-[#1c2233] pt-2 text-[11px]">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-semibold uppercase tracking-[0.06em] text-slate-500">
                    Classification
                  </span>
                  {seqMeta ? (
                    <span
                      className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${seqMeta.badgeClass}`}
                      title={seqMeta.label}
                    >
                      <span>{seqMeta.label}</span>
                      {cls.seq_score != null ? (
                        <span className="opacity-80">{formatScorePct(cls.seq_score)}</span>
                      ) : null}
                    </span>
                  ) : (
                    <span className="font-mono text-[10px] text-slate-500">Legacy NER</span>
                  )}
                  {cls.suppressed_by_noise ? (
                    <span className="rounded-sm border border-slate-600/50 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[9px] uppercase text-slate-400">
                      Suppressed
                    </span>
                  ) : null}
                  {entityEntries.slice(0, 6).map((ent, idx) => (
                    <span
                      key={`${ent.label}-${idx}`}
                      className={`rounded-sm border px-1.5 py-0.5 text-[10px] font-medium ${getEntityLabelClasses(
                        ent.label,
                      )}`}
                    >
                      <span className="font-semibold opacity-75">{ent.label}:</span> {ent.value}
                    </span>
                  ))}
                  {entityEntries.length > 6 ? (
                    <span className="font-mono text-[10px] text-slate-500">
                      +{entityEntries.length - 6}
                    </span>
                  ) : null}
                </div>
                <Link
                  to={`/data/classifications?log_entry_id=${row.id}`}
                  className="shrink-0 font-mono text-[11px] font-medium text-sky-300 hover:underline"
                  onClick={(e) => e.stopPropagation()}
                >
                  Inspect Span #{cls.span_id} →
                </Link>
              </div>
            )
          })() : null}
        </div>

        <div className={hasAudio ? 'ss-db-expand-body' : ''}>
          <div className="ss-db-expand-card">
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="ss-db-expand-label mb-0">Full transcript</span>
                {row.is_reviewed && (
                  <span className="rounded-sm border border-emerald-500/30 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-300">
                    Reviewed
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  className="ss-btn-ghost inline-flex h-6 items-center justify-center px-2.5 py-0 text-[11px] leading-none cursor-pointer"
                  onClick={copyTranscript}
                >
                  {copied ? 'Copied' : 'Copy'}
                </button>
                {isAdmin && onScheduleReprocess && (
                  <button
                    type="button"
                    className="ss-btn-ghost inline-flex h-6 items-center justify-center px-2.5 py-0 text-[11px] leading-none text-amber-300 border-amber-500/30 hover:bg-amber-500/15 hover:text-amber-200 cursor-pointer disabled:opacity-40"
                    onClick={() => onScheduleReprocess(row)}
                    disabled={!hasAudio || reprocessState !== null}
                    title={
                      !hasAudio
                        ? 'No saved audio file on disk'
                        : reprocessState === 'running'
                          ? 'Currently reprocessing'
                          : reprocessState === 'queued'
                            ? 'Queued for reprocessing'
                            : 'Queue this clip for idle-priority Whisper reprocessing'
                    }
                  >
                    {reprocessState === 'running'
                      ? 'Reprocessing…'
                      : reprocessState === 'queued'
                        ? 'Queued'
                        : 'Schedule Reprocess'}
                  </button>
                )}
                <button
                  type="button"
                  className="ss-btn-primary inline-flex h-6 items-center justify-center px-2.5 py-0 text-[11px] leading-none cursor-pointer"
                  onClick={() => reviewMutation.mutate(text)}
                  disabled={reviewMutation.isPending}
                >
                  {reviewMutation.isPending ? 'Saving...' : 'Accept & Save'}
                </button>
                {showUnreview && (
                  <button
                    type="button"
                    className="ss-btn-ghost inline-flex h-6 items-center justify-center px-2.5 py-0 text-[11px] leading-none text-rose-400 hover:bg-rose-500/10 hover:text-rose-300 cursor-pointer"
                    onClick={() => unreviewMutation.mutate()}
                    disabled={unreviewMutation.isPending}
                  >
                    {unreviewMutation.isPending ? 'Removing...' : 'Remove from Dataset'}
                  </button>
                )}
              </div>
            </div>
            <textarea
              rows={3}
              aria-label="Full transcript"
              className="min-h-[68px] w-full resize-y rounded-sm border border-[#242c3d] bg-[#090d16] px-2.5 py-1.5 font-mono text-xs leading-relaxed text-slate-100 focus:border-indigo-500 focus:outline-none"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
          </div>

          {hasAudio && (
            <div className="ss-db-expand-card">
              <span className="ss-db-expand-label mb-1">Audio playback</span>
              <ScAudioPlayer src={audioSrc} />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
