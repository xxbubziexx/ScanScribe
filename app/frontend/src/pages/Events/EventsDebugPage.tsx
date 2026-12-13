import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { errorMessage } from '@/types/api'
import { eventsApi } from '@/lib/events'
import { useToast } from '@/context/ToastContext'
import { Icon } from '@/components/ui/Icon'
import type { PipelineDebugEntry } from '@/types/events'

type OutcomeGroup = 'incident' | 'skipped' | 'error' | 'other'
type OutcomeFilter = 'all' | OutcomeGroup

interface Outcome {
  label: string
  group: OutcomeGroup
}

const OUTCOMES: Record<string, Outcome> = {
  router_create: { label: 'Incident created', group: 'incident' },
  router_broadcast: { label: 'Broadcast created', group: 'incident' },
  router_attach: { label: 'Attached to incident', group: 'incident' },
  router_close: { label: 'Incident closed', group: 'incident' },
  cleanup_auto_close: { label: 'Auto-closed (stale)', group: 'incident' },
  router_attach_invalid: { label: 'Invalid attach target', group: 'error' },
  router_close_invalid: { label: 'Invalid close target', group: 'error' },
  router_skip: { label: 'Router: no action', group: 'skipped' },
  local_skip_noise: { label: 'Skipped: noise', group: 'skipped' },
  local_skip_chatter: { label: 'Skipped: chatter', group: 'skipped' },
  ner_empty: { label: 'No entities found', group: 'skipped' },
  idle_no_evt_type: { label: 'Idle: no event type', group: 'skipped' },
}

const GROUP_STYLE: Record<OutcomeGroup, { badge: string; bar: string; text: string }> = {
  incident: {
    badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    bar: 'bg-emerald-500',
    text: 'text-emerald-300',
  },
  skipped: {
    badge: 'bg-white/5 text-gray-400 border-white/10',
    bar: 'bg-gray-600',
    text: 'text-gray-400',
  },
  error: {
    badge: 'bg-red-500/15 text-red-300 border-red-500/30',
    bar: 'bg-red-500',
    text: 'text-red-300',
  },
  other: {
    badge: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
    bar: 'bg-indigo-500',
    text: 'text-indigo-300',
  },
}

function fmtTs(ts?: number): string {
  if (ts == null || Number.isNaN(ts)) return '--'
  return new Date(ts * 1000).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function fmtDuration(ms?: number): string {
  if (ms == null) return '--'
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`
}

function isFailure(e: PipelineDebugEntry): boolean {
  const a = (e.action || '').toLowerCase()
  return (
    a.includes('error') || a.includes('fail') || Boolean(e.error && e.error.trim().length > 0)
  )
}

function classify(e: PipelineDebugEntry): Outcome {
  const action = e.action || ''
  if (isFailure(e)) {
    return { label: OUTCOMES[action]?.label ?? (action || 'Error'), group: 'error' }
  }
  return OUTCOMES[action] ?? { label: action || 'Unknown', group: 'other' }
}

function prettyJson(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
}

function entryKey(e: PipelineDebugEntry, i: number): string {
  return `${e.ts ?? 0}-${e.log_entry_id ?? 0}-${e.action ?? ''}-${i}`
}

const FILTERS: { key: OutcomeFilter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'incident', label: 'Incident actions' },
  { key: 'skipped', label: 'Skipped' },
  { key: 'error', label: 'Errors' },
]

export function EventsDebugPage() {
  const queryClient = useQueryClient()
  const { addToast } = useToast()
  const [limit, setLimit] = useState(80)
  const [live, setLive] = useState(true)
  const [filter, setFilter] = useState<OutcomeFilter>('all')
  const [search, setSearch] = useState('')
  const [monitor, setMonitor] = useState('all')
  const [expanded, setExpanded] = useState<string | null>(null)

  const debugQuery = useQuery({
    queryKey: ['events-debug', limit],
    queryFn: () => eventsApi.debugRecent(limit),
    refetchInterval: live ? 3000 : false,
  })

  const clearMutation = useMutation({
    mutationFn: () => eventsApi.clearDebug(),
    onSuccess: (data) => {
      addToast(`Cleared ${data.removed} debug entr${data.removed === 1 ? 'y' : 'ies'}`, 'success')
      void queryClient.invalidateQueries({ queryKey: ['events-debug'] })
    },
    onError: (e: unknown) => addToast(errorMessage(e, 'Failed to clear debug log'), 'error'),
  })

  const entries = useMemo(() => debugQuery.data ?? [], [debugQuery.data])

  const counts = useMemo(() => {
    const c: Record<OutcomeGroup, number> = { incident: 0, skipped: 0, error: 0, other: 0 }
    let totalMs = 0
    let timed = 0
    for (const e of entries) {
      c[classify(e).group] += 1
      if (typeof e.duration_ms === 'number') {
        totalMs += e.duration_ms
        timed += 1
      }
    }
    return { ...c, avgMs: timed ? totalMs / timed : null }
  }, [entries])

  const monitors = useMemo(() => {
    const ids = new Set<number>()
    for (const e of entries) if (e.monitor_id != null) ids.add(e.monitor_id)
    return [...ids].sort((a, b) => a - b)
  }, [entries])

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    return entries.filter((e) => {
      if (filter !== 'all' && classify(e).group !== filter) return false
      if (monitor !== 'all' && String(e.monitor_id) !== monitor) return false
      if (!q) return true
      return [e.transcript, e.action, e.event_id, e.error, e.llm_output, String(e.log_entry_id ?? '')]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q))
    })
  }, [entries, filter, monitor, search])

  const copyVisible = () => {
    const text = visible
      .map((e) => {
        const o = classify(e)
        const head = `[${fmtTs(e.ts)}] ${o.label} | monitor ${e.monitor_id ?? '--'} | log #${e.log_entry_id ?? '--'} | ${fmtDuration(e.duration_ms)}`
        const parts = [head, `  "${e.transcript ?? ''}"`]
        if (e.error) parts.push(`  ERROR: ${e.error}`)
        if (e.llm_output) parts.push(`  LLM: ${e.llm_output}`)
        return parts.join('\n')
      })
      .join('\n\n')
    void navigator.clipboard.writeText(text)
    addToast(`Copied ${visible.length} entries`, 'success')
  }

  const tiles: { key: OutcomeFilter; label: string; value: string | number; tone: string }[] = [
    { key: 'all', label: 'Processed', value: entries.length, tone: 'text-gray-100' },
    { key: 'incident', label: 'Incident actions', value: counts.incident, tone: 'text-emerald-300' },
    { key: 'skipped', label: 'Skipped', value: counts.skipped, tone: 'text-gray-300' },
    {
      key: 'error',
      label: 'Errors',
      value: counts.error,
      tone: counts.error > 0 ? 'text-red-300' : 'text-gray-500',
    },
  ]

  return (
    <div className="ss-events-page p-4 sm:p-6 max-w-7xl mx-auto flex flex-col gap-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-gray-100 flex items-center gap-2.5">
            Pipeline Debug
            <span className="relative flex h-2 w-2" title={live ? 'Live (3 s poll)' : 'Paused'}>
              {live && (
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
              )}
              <span
                className={`relative inline-flex h-2 w-2 rounded-full ${live ? 'bg-emerald-500' : 'bg-gray-600'}`}
              />
            </span>
          </h1>
          <p className="text-xs text-gray-400 mt-1">
            What the pipeline decided for each transmission: NER, routing, and LLM response.
            Newest first.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="ss-btn-ghost text-xs inline-flex items-center gap-1.5"
            onClick={() => setLive((v) => !v)}
            aria-pressed={live}
          >
            {live ? 'Pause' : 'Resume'}
          </button>
          <button
            type="button"
            className="ss-btn-ghost text-xs inline-flex items-center gap-1.5"
            disabled={debugQuery.isFetching}
            onClick={() => void debugQuery.refetch()}
          >
            <Icon name="refresh" className={debugQuery.isFetching ? 'animate-spin' : ''} />
            Refresh
          </button>
          <button
            type="button"
            className="ss-btn-danger-soft text-xs"
            disabled={clearMutation.isPending || entries.length === 0}
            onClick={() => {
              if (!window.confirm('Clear all pipeline debug entries from the database?')) return
              clearMutation.mutate()
            }}
          >
            Clear Log
          </button>
        </div>
      </div>

      {/* Summary tiles double as outcome filters */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {tiles.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setFilter(t.key)}
            className={`flex flex-col items-start rounded border px-3 py-2 text-left transition cursor-pointer ${
              filter === t.key
                ? 'border-indigo-500/60 bg-indigo-500/10'
                : 'border-white/10 bg-white/[0.02] hover:bg-white/[0.05]'
            }`}
          >
            <span className="text-[11px] uppercase tracking-wide text-gray-500">{t.label}</span>
            <span className={`text-2xl font-semibold tabular-nums ${t.tone}`}>{t.value}</span>
          </button>
        ))}
        <div className="flex flex-col items-start rounded border border-white/10 bg-white/[0.02] px-3 py-2">
          <span className="text-[11px] uppercase tracking-wide text-gray-500">Avg duration</span>
          <span className="text-2xl font-semibold tabular-nums text-gray-100">
            {counts.avgMs == null ? '--' : fmtDuration(counts.avgMs)}
          </span>
        </div>
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex w-full overflow-x-auto rounded border border-white/10 bg-black/30 p-0.5 text-xs sm:w-auto">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              onClick={() => setFilter(f.key)}
              className={`px-2.5 py-1.5 rounded-sm whitespace-nowrap flex-1 sm:flex-none transition cursor-pointer ${
                filter === f.key
                  ? 'bg-indigo-600 text-white font-medium'
                  : 'text-gray-400 hover:text-white'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div className="relative min-w-0 w-full flex-1 sm:min-w-[180px] sm:w-auto">
          <Icon
            name="search"
            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-500"
            size={14}
          />
          <input
            type="text"
            className="ss-input-search !pl-8 w-full"
            placeholder="Search transcript, action, event ID, log #..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        {monitors.length > 1 && (
          <select
            className="ss-select text-xs"
            value={monitor}
            onChange={(e) => setMonitor(e.target.value)}
            aria-label="Filter by monitor"
          >
            <option value="all">All monitors</option>
            {monitors.map((m) => (
              <option key={m} value={String(m)}>
                Monitor {m}
              </option>
            ))}
          </select>
        )}
        <select
          className="ss-select text-xs"
          value={String(limit)}
          onChange={(e) => setLimit(Number(e.target.value))}
          aria-label="Rows to load"
        >
          {[40, 80, 120, 160, 200].map((n) => (
            <option key={n} value={n}>
              Last {n}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="ss-btn-ghost text-xs"
          onClick={copyVisible}
          disabled={visible.length === 0}
        >
          Copy visible
        </button>
      </div>

      {/* Feed */}
      <section className="rounded border border-white/10 bg-[#0b0f19] overflow-hidden">
        <div className="hidden sm:grid grid-cols-[4.5rem_11rem_5.5rem_1fr_5rem_1.5rem] gap-3 px-3 py-2 border-b border-white/10 bg-black/40 text-[11px] uppercase tracking-wide text-gray-500">
          <span>Time</span>
          <span>Outcome</span>
          <span>Log</span>
          <span>Transcript</span>
          <span className="text-right">Took</span>
          <span />
        </div>

        {visible.length === 0 ? (
          <p className="px-4 py-10 text-center text-sm text-gray-500">
            {entries.length === 0
              ? 'No pipeline activity recorded yet. Entries appear here as transmissions are processed.'
              : 'No entries match the current filters.'}
          </p>
        ) : (
          <ul className="divide-y divide-white/[0.05]">
            {visible.map((row, i) => {
              const key = entryKey(row, i)
              return (
                <DebugRow
                  key={key}
                  entry={row}
                  open={expanded === key}
                  onToggle={() => setExpanded((cur) => (cur === key ? null : key))}
                />
              )
            })}
          </ul>
        )}
      </section>

      <p className="text-[11px] text-gray-600">
        Showing {visible.length} of {entries.length} loaded entries.
      </p>
    </div>
  )
}

function DebugRow({
  entry,
  open,
  onToggle,
}: {
  entry: PipelineDebugEntry
  open: boolean
  onToggle: () => void
}) {
  const outcome = classify(entry)
  const style = GROUP_STYLE[outcome.group]
  const err = (entry.error || '').trim()

  return (
    <li className="relative">
      <span className={`absolute left-0 top-0 bottom-0 w-0.5 ${style.bar}`} aria-hidden="true" />
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="grid w-full grid-cols-[auto_1fr] sm:grid-cols-[4.5rem_11rem_5.5rem_1fr_5rem_1.5rem] items-center gap-x-3 gap-y-1 px-3 py-2 text-left hover:bg-white/[0.03] transition cursor-pointer"
      >
        <span className="font-mono text-xs text-gray-500">{fmtTs(entry.ts)}</span>
        <span
          className={`justify-self-end sm:justify-self-start rounded border px-1.5 py-0.5 text-[11px] font-medium ${style.badge}`}
        >
          {outcome.label}
        </span>
        <span className="hidden sm:block font-mono text-xs text-indigo-300">
          #{entry.log_entry_id ?? '--'}
        </span>
        <span className="col-span-2 sm:col-span-1 min-w-0 line-clamp-2 sm:line-clamp-none sm:truncate text-sm text-gray-200">
          {entry.transcript || <span className="italic text-gray-600">No transcript text</span>}
        </span>
        <span className="hidden sm:block text-right font-mono text-xs text-gray-500 tabular-nums">
          {fmtDuration(entry.duration_ms)}
        </span>
        <Icon
          name="close"
          size={12}
          className={`hidden sm:block text-gray-600 transition-transform ${open ? '' : 'rotate-45'}`}
        />
      </button>

      {open && (
        <div className="px-4 pb-4 pt-1 sm:pl-[5.5rem] flex flex-col gap-3 bg-black/20">
          <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-gray-500 font-mono">
            <div>
              Monitor <span className="text-gray-300">{entry.monitor_id ?? '--'}</span>
            </div>
            <div>
              Log <span className="text-gray-300">#{entry.log_entry_id ?? '--'}</span>
            </div>
            <div>
              Action <span className="text-gray-300">{entry.action ?? '--'}</span>
            </div>
            {entry.event_id && (
              <div>
                Event <span className="text-amber-300">{entry.event_id}</span>
              </div>
            )}
            {entry.llm_model && (
              <div>
                Model <span className="text-gray-300">{entry.llm_model}</span>
              </div>
            )}
            <div>
              Took <span className="text-gray-300">{fmtDuration(entry.duration_ms)}</span>
            </div>
          </dl>

          <p className="text-sm text-gray-100 leading-relaxed">
            &ldquo;{entry.transcript || 'No transcript text'}&rdquo;
          </p>

          {err && <DetailBlock title="Error" tone="red" body={err} />}
          {entry.entities && (
            <DetailBlock title="Extracted entities (NER)" tone="emerald" body={prettyJson(entry.entities)} />
          )}
          {entry.llm_output && (
            <DetailBlock title="LLM response" tone="indigo" body={prettyJson(entry.llm_output)} />
          )}
          {entry.raw_output && (
            <DetailBlock title="Raw token output" tone="gray" body={prettyJson(entry.raw_output)} />
          )}
        </div>
      )}
    </li>
  )
}

const TONES = {
  red: 'border-red-500/30 bg-red-950/30 text-red-200',
  emerald: 'border-emerald-500/20 bg-black/50 text-emerald-100',
  indigo: 'border-indigo-500/20 bg-black/50 text-indigo-100',
  gray: 'border-white/10 bg-black/40 text-gray-300',
} as const

function DetailBlock({
  title,
  tone,
  body,
}: {
  title: string
  tone: keyof typeof TONES
  body: string
}) {
  return (
    <div>
      <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-gray-500">{title}</p>
      <pre
        className={`max-h-64 overflow-auto whitespace-pre-wrap break-words rounded border p-3 text-xs font-mono ${TONES[tone]}`}
      >
        {body}
      </pre>
    </div>
  )
}
