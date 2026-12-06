import { Fragment, useMemo } from 'react'
import type { SpanEntityHighlight } from '@/types/events'
import { formatScorePct, getEntityLabelClasses } from '../utils/classificationStyles'

interface HighlightedTranscriptProps {
  text: string | null | undefined
  observations?: SpanEntityHighlight[]
}

export function HighlightedTranscript({ text, observations }: HighlightedTranscriptProps) {
  const value = text?.trim() ?? ''

  const segments = useMemo(() => {
    if (!text || !observations || observations.length === 0) return null
    const valid = observations
      .filter(
        (obs): obs is SpanEntityHighlight & { start_char: number; end_char: number } =>
          typeof obs.start_char === 'number' &&
          typeof obs.end_char === 'number' &&
          obs.start_char >= 0 &&
          obs.end_char > obs.start_char &&
          obs.end_char <= text.length,
      )
      .sort((a, b) => a.start_char - b.start_char || b.end_char - a.end_char)

    if (valid.length === 0) return null

    const nonOverlapping: (SpanEntityHighlight & { start_char: number; end_char: number })[] = []
    let cursor = 0
    for (const obs of valid) {
      if (obs.start_char < cursor) continue
      nonOverlapping.push(obs)
      cursor = obs.end_char
    }
    return nonOverlapping
  }, [text, observations])

  if (!value) {
    return (
      <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 text-xs leading-relaxed text-slate-500">
        —
      </p>
    )
  }

  if (!segments || !text) {
    return (
      <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 text-xs leading-relaxed text-gray-200">
        {value}
      </p>
    )
  }

  const pieces: { key: string; plain?: string; span?: SpanEntityHighlight & { start_char: number; end_char: number } }[] = []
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
    <p className="mt-1.5 whitespace-pre-wrap rounded-sm border border-white/10 bg-white/[0.02] p-3 text-xs leading-loose text-gray-200">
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
