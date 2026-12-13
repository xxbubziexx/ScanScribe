import { Fragment, useMemo } from 'react'
import type { SpanEntityHighlight } from '@/types/events'
import { formatScorePct, getEntityLabelClasses } from '../utils/classificationStyles'

export type ResolvedSpan = SpanEntityHighlight & {
  start_char: number
  end_char: number
}

interface HighlightedTranscriptProps {
  text: string | null | undefined
  observations?: SpanEntityHighlight[]
  highlightEnabled?: boolean
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function buildEntityRegex(needle: string): RegExp | null {
  if (!needle) return null
  const tokens = needle.split(/\s+/).filter(Boolean).map(escapeRegExp)
  if (tokens.length === 0) return null
  const body = tokens.join('[\\s,]+')
  const startBoundary = /^[A-Za-z0-9]/.test(needle) ? '(?<![A-Za-z0-9])' : ''
  const endBoundary = /[A-Za-z0-9]$/.test(needle) ? '(?![A-Za-z0-9])' : ''
  return new RegExp(`${startBoundary}${body}${endBoundary}`, 'gi')
}

/**
 * Resolve entity intervals against `text` in two passes:
 * 1) Persisted non-overlapping numeric [start_char, end_char) offsets.
 * 2) Longest-first, boundary-guarded text matching for legacy rows lacking offsets.
 */
export function resolveEntitySpans(
  text: string,
  observations: SpanEntityHighlight[],
): ResolvedSpan[] | null {
  if (!text || observations.length === 0) return null

  const withOffsets: ResolvedSpan[] = []
  const missingOffsets: SpanEntityHighlight[] = []

  for (const obs of observations) {
    if (
      typeof obs.start_char === 'number' &&
      typeof obs.end_char === 'number' &&
      obs.start_char >= 0 &&
      obs.end_char > obs.start_char &&
      obs.end_char <= text.length
    ) {
      withOffsets.push(obs as ResolvedSpan)
    } else if (obs.raw && obs.raw.trim().length > 0) {
      missingOffsets.push(obs)
    }
  }

  // Pass 1: exact persisted offsets
  withOffsets.sort((a, b) => a.start_char - b.start_char || b.end_char - a.end_char)
  const claimed: ResolvedSpan[] = []
  let cursor = 0
  for (const obs of withOffsets) {
    if (obs.start_char < cursor) continue
    claimed.push(obs)
    cursor = obs.end_char
  }

  // Pass 2: text-anchored matching (longest first) for observations missing offsets
  missingOffsets.sort((a, b) => b.raw.trim().length - a.raw.trim().length)
  for (const obs of missingOffsets) {
    const needle = obs.raw.trim()
    const regex = buildEntityRegex(needle)
    if (!regex) continue

    let match: RegExpExecArray | null
    while ((match = regex.exec(text)) !== null) {
      if (match[0].length === 0) {
        regex.lastIndex += 1
        continue
      }
      const matchStart = match.index
      const matchEnd = matchStart + match[0].length
      const overlaps = claimed.some(
        (existing) => matchStart < existing.end_char && matchEnd > existing.start_char,
      )
      if (!overlaps) {
        claimed.push({
          ...obs,
          start_char: matchStart,
          end_char: matchEnd,
        })
        break
      }
    }
  }

  if (claimed.length === 0) return null
  claimed.sort((a, b) => a.start_char - b.start_char)
  return claimed
}

export function HighlightedTranscript({
  text,
  observations,
  highlightEnabled = true,
}: HighlightedTranscriptProps) {
  const value = text?.trim() ?? ''

  const segments = useMemo(() => {
    if (!highlightEnabled || !text || !observations || observations.length === 0) return null
    return resolveEntitySpans(text, observations)
  }, [highlightEnabled, text, observations])

  if (!value) {
    return (
      <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 font-transcript text-[14.5px] leading-[1.85] text-slate-500 antialiased">
        —
      </p>
    )
  }

  if (!segments || !text) {
    return (
      <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 font-transcript text-[14.5px] leading-[1.85] text-slate-100 antialiased">
        {value}
      </p>
    )
  }

  const pieces: { key: string; plain?: string; span?: ResolvedSpan }[] = []
  let pos = 0
  for (const span of segments) {
    if (span.start_char > pos) {
      pieces.push({ key: `t-${pos}`, plain: text.slice(pos, span.start_char) })
    }
    pieces.push({ key: `s-${span.id}-${span.start_char}`, span })
    pos = span.end_char
  }
  if (pos < text.length) {
    pieces.push({ key: `t-${pos}`, plain: text.slice(pos) })
  }

  return (
    <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 font-transcript text-[14.5px] leading-[1.85] text-slate-100 antialiased">
      {pieces.map((p) => {
        if (!p.span) {
          return <Fragment key={p.key}>{p.plain}</Fragment>
        }
        const obs = p.span
        const slice = text.slice(obs.start_char, obs.end_char)
        const confText = obs.confidence != null ? ` · ${formatScorePct(obs.confidence)}` : ''
        return (
          <mark
            key={p.key}
            className={`mx-0.5 inline-flex items-baseline gap-1 rounded-sm border px-1.5 py-0 font-medium ${getEntityLabelClasses(
              obs.label,
            )}`}
            title={`${obs.label}: ${obs.raw}${confText}`}
          >
            <span>{slice}</span>
            <span className="font-mono text-[9px] uppercase tracking-wider opacity-80">
              {obs.label}
              {obs.confidence != null ? ` ${formatScorePct(obs.confidence)}` : ''}
            </span>
          </mark>
        )
      })}
    </p>
  )
}
