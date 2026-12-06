import { useState, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import type { TacticalNerSummary } from '@/types/insights'
import {
  confidenceTone,
  formatScorePct,
  getEntityLabelClasses,
  getSeqLabelMeta,
} from '@/pages/DataExplorer/utils/classificationStyles'
import { WidgetInfoTooltip } from './WidgetInfoTooltip'

interface TacticalNerWidgetProps {
  data?: TacticalNerSummary
  dateFrom?: string
  dateTo?: string
}

type TabCategory = 'all' | 'units' | 'call_types' | 'locations' | 'status' | 'time_mentions'

const SEQ_BAR_COLORS: Record<string, string> = {
  INITIAL_DISPATCH: 'bg-rose-500/80',
  DISPATCH_TO_UNIT: 'bg-amber-500/80',
  UNIT_TO_DISPATCH: 'bg-sky-500/80',
  UNIT_TO_UNIT: 'bg-indigo-500/80',
  UNIT_ACKNOWLEDGE: 'bg-emerald-500/80',
  DISPATCH_ACKNOWLEDGE: 'bg-teal-500/80',
  NOISE_OR_GARBLED: 'bg-slate-600/80',
}

function getEntityBarColor(label: string): string {
  switch (label.toUpperCase()) {
    case 'UNIT':
      return 'bg-emerald-500/50'
    case 'EVT_TYPE':
      return 'bg-amber-500/50'
    case 'LOC':
    case 'ADDRESS':
      return 'bg-sky-500/50'
    case 'STATUS':
      return 'bg-purple-500/50'
    case 'TIME':
      return 'bg-indigo-500/50'
    default:
      return 'bg-slate-500/50'
  }
}

function getReadableLabel(label: string): string {
  switch (label.toUpperCase()) {
    case 'EVT_TYPE':
      return 'CALL TYPE'
    case 'LOC':
    case 'ADDRESS':
      return 'LOCATION'
    default:
      return label.toUpperCase()
  }
}

function extractBareRadioId(display: string): string {
  const match = display.match(/\(([^)]+)\)\s*$/)
  return match ? match[1].trim() : display.trim()
}

function TagIcon({ className = '' }: { className?: string }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" className={`h-4 w-4 shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <path d="M1.5 8.5L7 3h6.5v6.5L8 15l-6.5-6.5z" strokeLinejoin="round" />
      <circle cx="10.5" cy="5.5" r="1" fill="currentColor" />
    </svg>
  )
}

function SearchIcon({ className = '' }: { className?: string }) {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" className={`h-3.5 w-3.5 shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <circle cx="7" cy="7" r="4.5" />
      <path d="M10.5 10.5L14 14" strokeLinecap="round" />
    </svg>
  )
}

function ExternalJumpIcon({ className = '' }: { className?: string }) {
  return (
    <svg width="12" height="12" viewBox="0 0 16 16" className={`h-3 w-3 shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <path d="M6 3h7v7M13 3L6 10" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function TacticalNerWidget({ data, dateFrom, dateTo }: TacticalNerWidgetProps) {
  const navigate = useNavigate()
  const [activeTab, setActiveTab] = useState<TabCategory>('all')
  const [searchQuery, setSearchQuery] = useState('')

  const all = data?.all ?? []
  const units = data?.units ?? []
  const call_types = data?.call_types ?? []
  const locations = data?.locations ?? []
  const status = data?.status ?? []
  const time_mentions = data?.time_mentions ?? []
  const seq_breakdown = data?.seq_breakdown ?? []
  const total_entities_detected = data?.total_entities_detected ?? 0
  const mean_entity_confidence = data?.mean_entity_confidence ?? null
  const total_classified_spans = data?.total_classified_spans ?? 0
  const suppressed_noise_count = data?.suppressed_noise_count ?? 0
  const model_label = data?.model_label || 'ModernBERT Multi-Task'
  const insufficient_data = data?.insufficient_data ?? false

  const currentList = useMemo(() => {
    switch (activeTab) {
      case 'units':
        return units
      case 'call_types':
        return call_types
      case 'locations':
        return locations
      case 'status':
        return status
      case 'time_mentions':
        return time_mentions
      case 'all':
      default:
        return all
    }
  }, [activeTab, all, units, call_types, locations, status, time_mentions])

  const filteredItems = useMemo(() => {
    if (!searchQuery.trim()) return currentList
    const q = searchQuery.toLowerCase().trim()
    return currentList.filter(
      (item) => item.canonical.toLowerCase().includes(q) || item.label.toLowerCase().includes(q)
    )
  }, [currentList, searchQuery])

  const maxFreq = useMemo(() => {
    return Math.max(1, ...currentList.map((i) => i.freq))
  }, [currentList])

  if (!data) {
    return (
      <div className="ss-glass-panel relative flex min-h-[300px] items-center justify-center p-8 text-sm text-gray-500">
        Loading tactical NER intelligence...
      </div>
    )
  }

  if (insufficient_data) {
    return (
      <div className="ss-glass-panel relative flex min-h-[200px] flex-col items-center justify-center p-8 text-center">
        <p className="text-sm font-medium text-gray-300">NER Entity &amp; Tactical Semantics</p>
        <p className="mt-1 text-xs text-gray-500">No extracted entities in the selected range.</p>
      </div>
    )
  }

  const handleEntityClick = (canonical: string) => {
    const params = new URLSearchParams()
    if (dateFrom) params.set('date_from', dateFrom)
    if (dateTo) params.set('date_to', dateTo)
    params.set('keyword', canonical)
    navigate(`/search?${params.toString()}`)
  }

  const handleRadioIdClick = (display: string) => {
    const params = new URLSearchParams()
    if (dateFrom) params.set('date_from', dateFrom)
    if (dateTo) params.set('date_to', dateTo)
    params.set('radio_id', extractBareRadioId(display))
    navigate(`/search?${params.toString()}`)
  }

  return (
    <div className="ss-glass-panel relative z-10 flex flex-col justify-between">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-3">
        <div className="flex items-center gap-2">
          <TagIcon className="h-4 w-4 text-sky-400" />
          <h3 className="text-sm font-semibold tracking-wide text-gray-200">
            NER Entity &amp; Tactical Semantics
          </h3>
          <WidgetInfoTooltip
            title="ModernBERT NER & Tactical Semantics"
            description="Multi-Task ModernBERT jointly classifies each transmission into 7 tactical structure classes and extracts 6 named entity categories with calibrated confidence scores."
            bullets={[
              'Noise Gating: NOISE_OR_GARBLED and suppressed spans are excluded from entity rankings.',
              'Entity Confidence: Average calibrated model confidence is tracked per entity and period.',
              'Hardware Radio IDs: Extracted entities are cross-linked with SDR/ProScan RIDs for one-click tracing.',
            ]}
          />
        </div>

        <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-gray-400">
          {mean_entity_confidence != null ? (
            <span
              className={`rounded-sm border border-white/10 bg-black/30 px-1.5 py-0.5 text-[11px] font-semibold ${confidenceTone(mean_entity_confidence)}`}
              title="Mean NER confidence across non-noise observations"
            >
              {formatScorePct(mean_entity_confidence)} avg conf
            </span>
          ) : null}
          {suppressed_noise_count > 0 ? (
            <span
              className="rounded-sm border border-slate-600/40 bg-slate-800/60 px-1.5 py-0.5 text-[11px] text-slate-400"
              title="NOISE_OR_GARBLED or suppressed transmissions excluded from entities"
            >
              {suppressed_noise_count} noise filtered
            </span>
          ) : null}
          <span>
            <span className="font-bold text-white">{total_entities_detected}</span> observations
          </span>
        </div>
      </div>

      {/* ModernBERT Sequence Classification Distribution */}
      {seq_breakdown.length > 0 ? (
        <div className="mt-3 rounded-lg border border-white/5 bg-black/25 px-3 py-2.5">
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <div className="flex items-center gap-2">
              <span className="font-semibold uppercase tracking-wider text-slate-300">
                ModernBERT Sequence Classes
              </span>
              <span className="font-mono text-gray-400">{total_classified_spans} classified</span>
            </div>
            <button
              type="button"
              onClick={() => navigate('/data/classifications')}
              className="font-mono text-[11px] text-sky-400 hover:text-sky-300 cursor-pointer"
            >
              Open Workbench →
            </button>
          </div>

          <div className="mb-2 flex h-2 w-full overflow-hidden rounded-full bg-white/5">
            {seq_breakdown.map((cls) => (
              <div
                key={cls.seq_label}
                style={{ width: `${Math.max(2, cls.percentage)}%` }}
                className={SEQ_BAR_COLORS[cls.seq_label] ?? 'bg-slate-500/80'}
                title={`${cls.seq_label}: ${cls.count} (${cls.percentage.toFixed(1)}%)`}
              />
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {seq_breakdown.map((cls) => {
              const meta = getSeqLabelMeta(cls.seq_label)
              return (
                <button
                  key={cls.seq_label}
                  type="button"
                  onClick={() => navigate(`/data/classifications?seq_label=${encodeURIComponent(cls.seq_label)}`)}
                  title={`${cls.seq_label}: ${cls.count} transmissions (${cls.percentage.toFixed(1)}%)${
                    cls.avg_score != null ? ` · avg score ${formatScorePct(cls.avg_score)}` : ''
                  }`}
                  className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-[10px] font-medium transition hover:brightness-125 cursor-pointer ${
                    meta?.badgeClass ?? 'border-white/15 bg-white/5 text-slate-300'
                  }`}
                >
                  <span>{meta?.shortLabel ?? cls.seq_label}</span>
                  <span className="font-semibold text-white/90">{cls.count}</span>
                  <span className="opacity-75">({cls.percentage.toFixed(0)}%)</span>
                </button>
              )
            })}
          </div>
        </div>
      ) : null}

      {/* Tabs & Search Controls */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1 rounded-lg border border-white/5 bg-black/30 p-1 text-xs">
          {(
            [
              { id: 'all', label: 'All', count: all.length },
              { id: 'units', label: 'Units', count: units.length },
              { id: 'call_types', label: 'Call Types', count: call_types.length },
              { id: 'locations', label: 'Locations', count: locations.length },
              { id: 'status', label: 'Status', count: status.length },
              { id: 'time_mentions', label: 'Time', count: time_mentions.length },
            ] as const
          ).map((tab) => {
            const isActive = activeTab === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                  isActive
                    ? 'bg-white/10 text-white shadow-xs'
                    : 'text-gray-400 hover:text-gray-200'
                }`}
              >
                <span>{tab.label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.2 text-[10px] font-mono ${
                    isActive ? 'bg-sky-500/20 text-sky-300' : 'bg-white/5 text-gray-500'
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            )
          })}
        </div>

        {/* Search input */}
        <div className="relative min-w-[140px] flex-1 sm:max-w-[200px]">
          <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-gray-500" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter entities..."
            className="w-full rounded-md border border-white/10 bg-black/40 py-1 pr-2.5 pl-8 text-xs text-gray-200 placeholder:text-gray-500 focus:border-sky-500/50 focus:outline-hidden"
          />
        </div>
      </div>

      {/* Entity Cards / List */}
      <div className="mt-3 max-h-[260px] min-h-[220px] space-y-1.5 overflow-y-auto pr-1">
        {filteredItems.length === 0 ? (
          <div className="flex h-36 items-center justify-center text-xs text-gray-500">
            No entities found matching your search.
          </div>
        ) : (
          filteredItems.map((item, idx) => {
            const badgeClasses = getEntityLabelClasses(item.label)
            const readableLabel = getReadableLabel(item.label)
            const barColor = getEntityBarColor(item.label)
            const widthPct = Math.max(6, (item.freq / maxFreq) * 100)
            const radioIds = item.radio_ids ?? []

            return (
              <div
                key={`${item.label}-${item.canonical}-${idx}`}
                onClick={() => handleEntityClick(item.canonical)}
                className="group flex cursor-pointer items-center justify-between gap-3 rounded-lg border border-white/5 bg-black/20 px-3 py-2 transition-all hover:border-sky-500/30 hover:bg-white/[0.04]"
                title={`Filter transcriptions mentioning ${item.canonical}`}
              >
                {/* Left: Badge + Name + Correlated Hardware Radio IDs */}
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span
                    className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold tracking-wider uppercase ${badgeClasses}`}
                  >
                    {readableLabel}
                  </span>
                  <span className="truncate text-xs font-medium text-gray-200 group-hover:text-white">
                    {item.canonical}
                  </span>
                  {radioIds.map((rid) => (
                    <button
                      key={rid}
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleRadioIdClick(rid)
                      }}
                      title={`Search transmissions for Radio ID ${rid}`}
                      className="shrink-0 rounded-sm border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0 font-mono text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/20 cursor-pointer"
                    >
                      RID {rid}
                    </button>
                  ))}
                </div>

                {/* Right: Confidence + Frequency & Jump Icon */}
                <div className="flex shrink-0 items-center gap-2.5">
                  {item.avg_confidence != null ? (
                    <span
                      className={`font-mono text-[11px] font-semibold ${confidenceTone(item.avg_confidence)}`}
                      title="Average NER extraction confidence"
                    >
                      {formatScorePct(item.avg_confidence)}
                    </span>
                  ) : null}
                  <div className="flex w-24 items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/5">
                      <div
                        style={{ width: `${widthPct}%` }}
                        className={`h-full rounded-full transition-all ${barColor}`}
                      />
                    </div>
                    <span className="font-mono text-xs font-semibold text-gray-300">
                      {item.freq}
                    </span>
                  </div>

                  <span className="text-gray-600 transition-colors group-hover:text-sky-400">
                    <ExternalJumpIcon className="h-3.5 w-3.5" />
                  </span>
                </div>
              </div>
            )
          })
        )}
      </div>

      {/* Footer hint */}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-white/5 pt-2 text-[11px] text-gray-500">
        <span>Click an entity to search transcripts or a class pill to inspect classifications</span>
        <span className="font-mono text-[10px] text-gray-400">{model_label}</span>
      </div>
    </div>
  )
}
