export const CANONICAL_SEQ_LABELS = [
  'DISPATCH_ACKNOWLEDGE',
  'DISPATCH_TO_UNIT',
  'INITIAL_DISPATCH',
  'NOISE_OR_GARBLED',
  'UNIT_ACKNOWLEDGE',
  'UNIT_TO_DISPATCH',
  'UNIT_TO_UNIT',
] as const

export const CANONICAL_ENTITY_LABELS = [
  'ADDRESS',
  'EVT_TYPE',
  'LOC',
  'STATUS',
  'TIME',
  'UNIT',
] as const

export interface SeqLabelMeta {
  label: string
  shortLabel: string
  badgeClass: string
}

const SEQ_LABEL_STYLES: Record<string, SeqLabelMeta> = {
  INITIAL_DISPATCH: {
    label: 'INITIAL_DISPATCH',
    shortLabel: 'INIT DISP',
    badgeClass: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  },
  DISPATCH_TO_UNIT: {
    label: 'DISPATCH_TO_UNIT',
    shortLabel: 'DISP → UNIT',
    badgeClass: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  },
  UNIT_TO_DISPATCH: {
    label: 'UNIT_TO_DISPATCH',
    shortLabel: 'UNIT → DISP',
    badgeClass: 'border-sky-500/40 bg-sky-500/15 text-sky-300',
  },
  UNIT_TO_UNIT: {
    label: 'UNIT_TO_UNIT',
    shortLabel: 'UNIT ↔ UNIT',
    badgeClass: 'border-indigo-500/40 bg-indigo-500/15 text-indigo-300',
  },
  UNIT_ACKNOWLEDGE: {
    label: 'UNIT_ACKNOWLEDGE',
    shortLabel: 'UNIT ACK',
    badgeClass: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
  },
  DISPATCH_ACKNOWLEDGE: {
    label: 'DISPATCH_ACKNOWLEDGE',
    shortLabel: 'DISP ACK',
    badgeClass: 'border-teal-500/40 bg-teal-500/15 text-teal-300',
  },
  NOISE_OR_GARBLED: {
    label: 'NOISE_OR_GARBLED',
    shortLabel: 'NOISE',
    badgeClass: 'border-slate-600/50 bg-slate-700/30 text-slate-400',
  },
}

export function getSeqLabelMeta(seqLabel: string | null | undefined): SeqLabelMeta | null {
  if (!seqLabel) return null
  const upper = seqLabel.trim().toUpperCase()
  return (
    SEQ_LABEL_STYLES[upper] ?? {
      label: upper,
      shortLabel: upper,
      badgeClass: 'border-white/15 bg-white/5 text-slate-300',
    }
  )
}

export function getEntityLabelClasses(label: string): string {
  switch (label.toUpperCase()) {
    case 'EVT_TYPE':
      return 'bg-amber-500/15 text-amber-300 border-amber-500/35'
    case 'UNIT':
      return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
    case 'LOC':
    case 'ADDRESS':
      return 'bg-sky-500/15 text-sky-300 border-sky-500/35'
    case 'STATUS':
      return 'bg-purple-500/15 text-purple-300 border-purple-500/35'
    case 'TIME':
      return 'bg-indigo-500/15 text-indigo-300 border-indigo-500/35'
    default:
      return 'bg-slate-500/15 text-slate-300 border-slate-500/35'
  }
}

export function getEntityLabelTextClass(label: string): string {
  switch (label.toUpperCase()) {
    case 'EVT_TYPE':
      return 'text-amber-300'
    case 'UNIT':
      return 'text-emerald-300'
    case 'LOC':
    case 'ADDRESS':
      return 'text-sky-300'
    case 'STATUS':
      return 'text-purple-300'
    case 'TIME':
      return 'text-indigo-300'
    default:
      return 'text-slate-300'
  }
}

export function confidenceTone(score: number | null | undefined): string {
  if (score == null || !Number.isFinite(score)) return 'text-slate-500'
  if (score >= 0.9) return 'text-emerald-400'
  if (score >= 0.7) return 'text-amber-300'
  return 'text-rose-400'
}

export function formatScorePct(score: number | null | undefined): string {
  if (score == null || !Number.isFinite(score)) return '—'
  return `${Math.round(score * 100)}%`
}
