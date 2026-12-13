import { Fragment, type ReactNode, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { eventsApi } from '@/lib/events'
import { logsApi } from '@/lib/logs'
import { DatabaseDateRangePicker } from '@/components/database/DatabaseDateRangePicker'
import { errorMessage } from '@/types/api'
import { useToast } from '@/context/ToastContext'
import type { SpanEntityHighlight, SpanStoreRow } from '@/types/events'
import { ColResizeHandle, useResizableColumns } from '../hooks/useResizableColumns'
import { WorkbenchRefreshControl } from '../components/WorkbenchRefreshControl'
import { HighlightedTranscript } from '../components/HighlightedTranscript'
import { NerCsvExporterModal } from '../components/NerCsvExporterModal'
import {
  CANONICAL_ENTITY_LABELS,
  CANONICAL_SEQ_LABELS,
  confidenceTone,
  formatScorePct,
  getEntityLabelClasses,
  getSeqLabelMeta,
} from '../utils/classificationStyles'

const PAGE_SIZES = [25, 50, 100] as const

const DEFAULT_COL_WIDTHS = {
  id: 70,
  monitor: 130,
  log_entry: 88,
  talkgroup: 165,
  seq_class: 165,
  ner: 225,
  transcript: 270,
  events: 110,
  created: 150,
} as const

type SpansCol = keyof typeof DEFAULT_COL_WIDTHS

export interface SpansTableProps {
  title?: string
  subtitle?: string
  headerSlot?: ReactNode
  onSwitchToEntities?: (spanId: number) => void
}

function formatTime(iso: string | null | undefined) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

function nerChips(row: SpanStoreRow) {
  const pairs: [string, string | null | undefined][] = [
    ['EVT_TYPE', row.evt_type],
    ['UNIT', row.units],
    ['ADDRESS', row.addresses],
    ['LOC', row.locations],
    ['STATUS', row.status],
    ['TIME', row.time_mentions],
  ]
  const chips: { label: string; value: string }[] = []
  for (const [label, raw] of pairs) {
    const v = (raw || '').trim()
    if (!v) continue
    for (const part of v.split(',').map((s) => s.trim()).filter(Boolean)) {
      chips.push({ label, value: part })
    }
  }
  return chips
}

function copyToClipboard(text: string, onSuccess: () => void) {
  void navigator.clipboard.writeText(text).then(onSuccess)
}

export function SpansTable({
  title = 'Span Store',
  subtitle = 'span_store',
  headerSlot,
  onSwitchToEntities,
}: SpansTableProps = {}) {
  const { addToast } = useToast()
  const [searchParams] = useSearchParams()
  const [monitorId, setMonitorId] = useState<string>('')
  const [talkgroup, setTalkgroup] = useState<string>(() => searchParams.get('talkgroup') ?? '')
  const [logEntryId, setLogEntryId] = useState<string>(() => searchParams.get('log_entry_id') ?? '')
  const [seqLabel, setSeqLabel] = useState<string>(() => searchParams.get('seq_label') ?? '')
  const [entityLabel, setEntityLabel] = useState<string>(() => searchParams.get('label') ?? '')
  const [hideNoise, setHideNoise] = useState<boolean>(false)
  const [search, setSearch] = useState<string>('')
  const [debouncedSearch, setDebouncedSearch] = useState<string>('')
  const [dateFrom, setDateFrom] = useState<string>('')
  const [dateTo, setDateTo] = useState<string>('')
  const [sortBy, setSortBy] = useState<string>('id')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')
  const [pageSize, setPageSize] = useState<number>(50)
  const [page, setPage] = useState<number>(1)
  const [expandedId, setExpandedId] = useState<number | null>(null)
  const [jsonViewId, setJsonViewId] = useState<number | null>(null)
  const [highlightNer, setHighlightNer] = useState<boolean>(true)
  const [exporterOpen, setExporterOpen] = useState<boolean>(false)

  const activeDatesQuery = useQuery({
    queryKey: ['database-active-dates'],
    queryFn: () => logsApi.activeDates(),
    staleTime: 5 * 60_000,
  })
  const activeDateList = activeDatesQuery.data?.dates

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(search), 400)
    return () => window.clearTimeout(t)
  }, [search])

  useEffect(() => {
    setPage(1)
  }, [
    monitorId,
    talkgroup,
    logEntryId,
    seqLabel,
    entityLabel,
    hideNoise,
    debouncedSearch,
    dateFrom,
    dateTo,
    sortBy,
    sortOrder,
    pageSize,
  ])

  const monitorsQuery = useQuery({
    queryKey: ['events-monitors'],
    queryFn: () => eventsApi.monitors(),
    staleTime: 60_000,
  })

  const labelsQuery = useQuery({
    queryKey: ['ner-labels'],
    queryFn: () => eventsApi.nerLabels(),
    staleTime: 5 * 60_000,
  })
  const availableEntityLabels = labelsQuery.data?.labels ?? [...CANONICAL_ENTITY_LABELS]
  const availableSeqLabels = labelsQuery.data?.seq_labels ?? [...CANONICAL_SEQ_LABELS]

  const monitorById = useMemo(() => {
    const m = new Map<number, string>()
    for (const row of monitorsQuery.data ?? []) {
      m.set(row.id, row.name)
    }
    return m
  }, [monitorsQuery.data])

  const logEntryFilter = logEntryId.trim() ? Number.parseInt(logEntryId, 10) : undefined
  const logEntryInvalid = logEntryId.trim() !== '' && !Number.isFinite(logEntryFilter)

  const listQuery = useQuery({
    queryKey: [
      'data-explorer-spans',
      page,
      pageSize,
      monitorId,
      talkgroup,
      logEntryFilter,
      seqLabel,
      entityLabel,
      hideNoise,
      debouncedSearch,
      dateFrom,
      dateTo,
      sortBy,
      sortOrder,
    ],
    queryFn: () =>
      eventsApi.spanStore({
        monitorId: monitorId ? Number.parseInt(monitorId, 10) : undefined,
        talkgroup: talkgroup.trim() || undefined,
        logEntryId: logEntryFilter,
        seqLabel: seqLabel || undefined,
        hideNoise,
        entityLabel: entityLabel || undefined,
        q: debouncedSearch.trim() || undefined,
        dateFrom: dateFrom.trim() || undefined,
        dateTo: dateTo.trim() || undefined,
        sortBy,
        sortOrder,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      }),
    enabled: !logEntryInvalid,
    staleTime: 5_000,
  })

  const total = listQuery.data?.total ?? 0
  const rows = listQuery.data?.items ?? []
  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc')
    } else {
      setSortBy(col)
      setSortOrder('desc')
    }
  }

  const renderSortIndicator = (col: string) => {
    if (sortBy !== col) return <span className="ml-1 text-gray-600">↕</span>
    return <span className="ml-1 text-sky-400">{sortOrder === 'asc' ? '▲' : '▼'}</span>
  }

  const hasFilters = Boolean(
    monitorId ||
      talkgroup.trim() ||
      logEntryId.trim() ||
      seqLabel ||
      entityLabel ||
      hideNoise ||
      search.trim() ||
      dateFrom ||
      dateTo,
  )
  const {
    widths: colWidths,
    totalWidth: colTotalWidth,
    isCustomized: hasCustomWidths,
    activeCol: activeResizeCol,
    startResize,
    resetColumn,
    resetAll: resetColWidths,
  } = useResizableColumns<SpansCol>('spans', DEFAULT_COL_WIDTHS)
  const clearFilters = () => {
    setMonitorId('')
    setTalkgroup('')
    setLogEntryId('')
    setSeqLabel('')
    setEntityLabel('')
    setHideNoise(false)
    setSearch('')
    setDebouncedSearch('')
    setDateFrom('')
    setDateTo('')
  }

  return (
    <div className="ss-workbench-pane">
      <div className="ss-workbench-header">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">{title}</h2>
          <span className="font-mono text-[11px] text-slate-500">{subtitle}</span>
          <span className="ss-events-pill-tiny font-mono">
            {total.toLocaleString()} span{total === 1 ? '' : 's'}
          </span>
          {headerSlot}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasCustomWidths && (
            <button
              type="button"
              className="ss-btn-ghost h-8 px-3 text-xs cursor-pointer"
              onClick={resetColWidths}
            >
              Reset Widths
            </button>
          )}
          {hasFilters && (
            <button
              type="button"
              className="ss-btn-ghost h-8 px-3 text-xs cursor-pointer"
              onClick={clearFilters}
            >
              Clear Filters
            </button>
          )}
          <button
            type="button"
            className="ss-btn-primary h-8 px-3 text-xs cursor-pointer"
            onClick={() => setExporterOpen(true)}
          >
            Export NER CSV
          </button>
          <WorkbenchRefreshControl
            total={listQuery.data?.total}
            dataUpdatedAt={listQuery.dataUpdatedAt}
            isFetching={listQuery.isFetching}
            filterKey={JSON.stringify([
              monitorId,
              talkgroup,
              logEntryId,
              seqLabel,
              entityLabel,
              hideNoise,
              debouncedSearch,
              dateFrom,
              dateTo,
            ])}
            onRefresh={async () => {
              const res = await listQuery.refetch()
              return res.data?.total
            }}
          />
        </div>
      </div>

      {/* Filters */}
      <div className="ss-workbench-filters">
        <div>
          <label className="ss-form-label" htmlFor="span-monitor">
            Monitor
          </label>
          <select
            id="span-monitor"
            className="ss-select h-8 min-w-[9rem] text-xs"
            value={monitorId}
            onChange={(e) => setMonitorId(e.target.value)}
          >
            <option value="">All Monitors</option>
            {(monitorsQuery.data ?? []).map((m) => (
              <option key={m.id} value={String(m.id)}>
                {m.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="ss-form-label" htmlFor="span-seq-class">
            Call Class
          </label>
          <select
            id="span-seq-class"
            className="ss-select h-8 min-w-[9.5rem] text-xs"
            value={seqLabel}
            onChange={(e) => setSeqLabel(e.target.value)}
          >
            <option value="">All Classes</option>
            {availableSeqLabels.map((lbl) => (
              <option key={lbl} value={lbl}>
                {lbl}
              </option>
            ))}
            <option value="UNCLASSIFIED">Unclassified (Legacy)</option>
          </select>
        </div>

        <div>
          <label className="ss-form-label" htmlFor="span-entity-label">
            Entity Type
          </label>
          <select
            id="span-entity-label"
            className="ss-select h-8 min-w-[7.5rem] text-xs"
            value={entityLabel}
            onChange={(e) => setEntityLabel(e.target.value)}
          >
            <option value="">All Entities</option>
            {availableEntityLabels.map((lbl) => (
              <option key={lbl} value={lbl}>
                {lbl}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="ss-form-label" htmlFor="span-tg">
            Talkgroup
          </label>
          <input
            id="span-tg"
            type="search"
            className="ss-input h-8 w-32 text-xs"
            placeholder="contains…"
            value={talkgroup}
            onChange={(e) => setTalkgroup(e.target.value)}
          />
        </div>

        <div>
          <label className="ss-form-label" htmlFor="span-log">
            Log ID
          </label>
          <input
            id="span-log"
            type="text"
            inputMode="numeric"
            className="ss-input h-8 w-20 text-xs font-mono"
            placeholder="1234"
            value={logEntryId}
            onChange={(e) => setLogEntryId(e.target.value)}
          />
        </div>

        <div>
          <DatabaseDateRangePicker
            from={dateFrom}
            to={dateTo}
            onChange={(f, t) => {
              setDateFrom(f)
              setDateTo(t)
            }}
            activeDates={activeDateList}
          />
        </div>

        <div className="min-w-[11rem] flex-1">
          <label className="ss-form-label" htmlFor="span-search">
            Transcript
          </label>
          <input
            id="span-search"
            type="search"
            className="ss-input h-8 text-xs"
            placeholder="Search transcript text…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <label className="flex h-8 cursor-pointer items-center gap-1.5 self-end rounded-sm border border-[#273045] bg-[#0f131f] px-2.5 text-xs text-slate-300 hover:border-[#3a4766]">
          <input
            type="checkbox"
            className="h-3.5 w-3.5 accent-sky-500 cursor-pointer"
            checked={hideNoise}
            onChange={(e) => setHideNoise(e.target.checked)}
          />
          <span>Hide Noise</span>
        </label>
      </div>

      <div className="ss-workbench-grid-wrap">
        {logEntryInvalid && (
          <p className="ss-form-error m-4" role="alert">
            Log entry ID must be a valid integer.
          </p>
        )}

        {listQuery.isError && (
          <p className="ss-form-error m-4" role="alert">
            {errorMessage(listQuery.error, 'Failed to load spans table')}
          </p>
        )}

        {listQuery.isLoading && <p className="p-5 text-xs text-gray-500">Loading span store…</p>}

        {listQuery.isSuccess && rows.length === 0 ? (
          <p className="ss-empty m-4 not-italic">No span_store entries match the selected filters.</p>
        ) : !listQuery.isLoading && !listQuery.isError && rows.length > 0 ? (
          <table
            className="ss-workbench-table ss-workbench-table--resizable"
            style={{ width: `${colTotalWidth + 32}px`, minWidth: '100%' }}
          >
            <colgroup>
              <col style={{ width: '32px' }} />
              <col style={{ width: `${colWidths.id}px` }} />
              <col style={{ width: `${colWidths.monitor}px` }} />
              <col style={{ width: `${colWidths.log_entry}px` }} />
              <col style={{ width: `${colWidths.talkgroup}px` }} />
              <col style={{ width: `${colWidths.seq_class}px` }} />
              <col style={{ width: `${colWidths.ner}px` }} />
              <col style={{ width: `${colWidths.transcript}px` }} />
              <col style={{ width: `${colWidths.events}px` }} />
              <col style={{ width: `${colWidths.created}px` }} />
            </colgroup>
            <thead>
              <tr>
                <th className="w-8" />
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('id')}
                  aria-sort={sortBy === 'id' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  ID {renderSortIndicator('id')}
                  <ColResizeHandle
                    col="id"
                    label="ID"
                    isActive={activeResizeCol === 'id'}
                    onMouseDown={(e) => startResize('id', e)}
                    onDoubleClick={() => resetColumn('id')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('monitor')}
                  aria-sort={sortBy === 'monitor' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Monitor {renderSortIndicator('monitor')}
                  <ColResizeHandle
                    col="monitor"
                    label="Monitor"
                    isActive={activeResizeCol === 'monitor'}
                    onMouseDown={(e) => startResize('monitor', e)}
                    onDoubleClick={() => resetColumn('monitor')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('log_entry_id')}
                  aria-sort={sortBy === 'log_entry_id' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Log Entry {renderSortIndicator('log_entry_id')}
                  <ColResizeHandle
                    col="log_entry"
                    label="Log Entry"
                    isActive={activeResizeCol === 'log_entry'}
                    onMouseDown={(e) => startResize('log_entry', e)}
                    onDoubleClick={() => resetColumn('log_entry')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('talkgroup')}
                  aria-sort={sortBy === 'talkgroup' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Talkgroup {renderSortIndicator('talkgroup')}
                  <ColResizeHandle
                    col="talkgroup"
                    label="Talkgroup"
                    isActive={activeResizeCol === 'talkgroup'}
                    onMouseDown={(e) => startResize('talkgroup', e)}
                    onDoubleClick={() => resetColumn('talkgroup')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('seq_score')}
                  aria-sort={sortBy === 'seq_score' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Call Class {renderSortIndicator('seq_score')}
                  <ColResizeHandle
                    col="seq_class"
                    label="Call Class"
                    isActive={activeResizeCol === 'seq_class'}
                    onMouseDown={(e) => startResize('seq_class', e)}
                    onDoubleClick={() => resetColumn('seq_class')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('ner_count')}
                  aria-sort={sortBy === 'ner_count' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Extracted NER {renderSortIndicator('ner_count')}
                  <ColResizeHandle
                    col="ner"
                    label="Extracted NER"
                    isActive={activeResizeCol === 'ner'}
                    onMouseDown={(e) => startResize('ner', e)}
                    onDoubleClick={() => resetColumn('ner')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('transcript')}
                  aria-sort={sortBy === 'transcript' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Transcript {renderSortIndicator('transcript')}
                  <ColResizeHandle
                    col="transcript"
                    label="Transcript"
                    isActive={activeResizeCol === 'transcript'}
                    onMouseDown={(e) => startResize('transcript', e)}
                    onDoubleClick={() => resetColumn('transcript')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('linked_events')}
                  aria-sort={sortBy === 'linked_events' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Linked Incidents {renderSortIndicator('linked_events')}
                  <ColResizeHandle
                    col="events"
                    label="Linked Incidents"
                    isActive={activeResizeCol === 'events'}
                    onMouseDown={(e) => startResize('events', e)}
                    onDoubleClick={() => resetColumn('events')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('created_at')}
                  aria-sort={sortBy === 'created_at' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Created {renderSortIndicator('created_at')}
                  <ColResizeHandle
                    col="created"
                    label="Created"
                    isActive={activeResizeCol === 'created'}
                    onMouseDown={(e) => startResize('created', e)}
                    onDoubleClick={() => resetColumn('created')}
                  />
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const isOpen = expandedId === row.id
                const chips = nerChips(row)
                const highlightObservations: SpanEntityHighlight[] =
                  row.observations && row.observations.length > 0
                    ? row.observations
                    : chips.map((c, i) => ({
                        id: -(i + 1),
                        label: c.label,
                        raw: c.value,
                        canonical: c.value,
                        confidence: null,
                        start_char: null,
                        end_char: null,
                      }))
                return (
                  <Fragment key={row.id}>
                    <tr
                      className="cursor-pointer hover:bg-white/[0.03] transition-colors"
                      onClick={() => setExpandedId(isOpen ? null : row.id)}
                    >
                      <td className="text-gray-500">{isOpen ? '▼' : '▶'}</td>
                      <td className="whitespace-nowrap font-mono font-semibold text-sky-300">#{row.id}</td>
                      <td className="font-medium text-slate-300">
                        {monitorById.get(row.monitor_id) ?? `Monitor #${row.monitor_id}`}
                      </td>
                      <td className="whitespace-nowrap font-mono">
                        {row.log_entry_id != null ? (
                          <Link
                            to="/data/logs"
                            className="font-medium text-emerald-300 hover:underline"
                            onClick={(e) => e.stopPropagation()}
                            title="View log entry in Transmissions"
                          >
                            #{row.log_entry_id}
                          </Link>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="truncate font-semibold text-sky-300" title={row.talkgroup ?? ''}>
                        {row.talkgroup || '—'}
                      </td>
                      <td>
                        {(() => {
                          const seqMeta = getSeqLabelMeta(row.seq_label)
                          if (!seqMeta) {
                            return <span className="font-mono text-[10px] text-slate-600">—</span>
                          }
                          return (
                            <div className="flex flex-wrap items-center gap-1">
                              <span
                                className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${seqMeta.badgeClass}`}
                                title={`${seqMeta.label}${row.seq_score != null ? ` (${formatScorePct(row.seq_score)})` : ''}`}
                              >
                                <span>{seqMeta.shortLabel}</span>
                                {row.seq_score != null ? (
                                  <span className="opacity-80">{formatScorePct(row.seq_score)}</span>
                                ) : null}
                              </span>
                              {row.suppressed_by_noise ? (
                                <span
                                  className="rounded-sm border border-slate-600/50 bg-slate-800/80 px-1 py-0 font-mono text-[9px] uppercase text-slate-400"
                                  title="NER suppressed due to NOISE_OR_GARBLED classification"
                                >
                                  SUPP
                                </span>
                              ) : null}
                            </div>
                          )
                        })()}
                      </td>
                      <td>
                        {chips.length === 0 ? (
                          <span className="text-gray-600">{row.suppressed_by_noise ? 'suppressed' : 'none'}</span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {chips.slice(0, 4).map((c, i) => (
                              <span
                                key={`${c.label}-${i}`}
                                className={`rounded-sm px-1.5 py-0.5 text-[10px] font-medium border ${getEntityLabelClasses(
                                  c.label,
                                )}`}
                                title={`${c.label}: ${c.value}`}
                              >
                                {c.value}
                              </span>
                            ))}
                            {chips.length > 4 ? (
                              <span className="text-gray-500 text-[10px]">+{chips.length - 4}</span>
                            ) : null}
                          </div>
                        )}
                      </td>
                      <td className="truncate font-medium text-slate-100" title={row.transcript || ''}>
                        {row.transcript || '—'}
                      </td>
                      <td>
                        {row.attached_event_ids.length === 0 ? (
                          <span className="text-gray-600">—</span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {row.attached_event_ids.map((eid) => (
                              <Link
                                key={eid}
                                to="/data/events"
                                className="font-mono font-semibold text-indigo-300 hover:underline text-[11px]"
                                onClick={(e) => e.stopPropagation()}
                                title={`Event ID: ${eid}`}
                              >
                                {eid.slice(0, 8)}
                              </Link>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap font-mono text-slate-400">{formatTime(row.created_at)}</td>
                    </tr>

                    {isOpen ? (
                      <tr>
                        <td colSpan={10} className="border-t border-white/10 bg-black/30 p-4">
                          <div className="space-y-4">
                            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-xs text-sky-300">Span #{row.id}</span>
                                {(row.radio_alias || row.radio_id) && (
                                  <span
                                    className="rounded-sm border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300"
                                    title={row.radio_id ? `Radio ID: ${row.radio_id}` : undefined}
                                  >
                                    {row.radio_alias
                                      ? `${row.radio_alias}${row.radio_id ? ` (${row.radio_id})` : ''}`
                                      : `RID ${row.radio_id}`}
                                  </span>
                                )}
                                {row.system_name && (
                                  <span className="rounded-sm border border-slate-700 bg-slate-800/70 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                                    {row.system_name}
                                  </span>
                                )}
                                {(() => {
                                  const seqMeta = getSeqLabelMeta(row.seq_label)
                                  return seqMeta ? (
                                    <span
                                      className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${seqMeta.badgeClass}`}
                                    >
                                      <span>{seqMeta.label}</span>
                                      {row.seq_score != null ? (
                                        <span>{formatScorePct(row.seq_score)}</span>
                                      ) : null}
                                    </span>
                                  ) : null
                                })()}
                                {row.suppressed_by_noise ? (
                                  <span className="rounded-sm border border-slate-600/50 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-400">
                                    NER Suppressed
                                  </span>
                                ) : null}
                                <span className="text-gray-500">·</span>
                                <span className="text-xs text-gray-400">
                                  Monitor: {monitorById.get(row.monitor_id) ?? row.monitor_id}
                                </span>
                                {row.log_entry_id && (
                                  <>
                                    <span className="text-gray-500">·</span>
                                    <span className="text-xs text-gray-400">Log Entry #{row.log_entry_id}</span>
                                  </>
                                )}
                              </div>
                              <div className="flex items-center gap-2">
                                {onSwitchToEntities ? (
                                  <button
                                    type="button"
                                    className="ss-btn-ghost text-xs text-emerald-300"
                                    onClick={() => onSwitchToEntities(row.id)}
                                  >
                                    View Entities
                                  </button>
                                ) : null}
                                <button
                                  type="button"
                                  className="ss-btn-ghost text-xs"
                                  onClick={() => setJsonViewId(jsonViewId === row.id ? null : row.id)}
                                >
                                  {jsonViewId === row.id ? 'Hide Raw JSON' : 'View Raw JSON'}
                                </button>
                                <button
                                  type="button"
                                  className="ss-btn-ghost text-xs"
                                  onClick={() => {
                                    copyToClipboard(JSON.stringify(row, null, 2), () => {
                                      addToast('Span JSON copied to clipboard', 'success')
                                    })
                                  }}
                                >
                                  Copy JSON
                                </button>
                              </div>
                            </div>

                            <div>
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
                                  Full Transcript {highlightNer && highlightObservations.length > 0 ? '(Highlighted NER Spans)' : ''}
                                </span>
                                {highlightObservations.length > 0 && (
                                  <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-sm border border-[#273045] bg-[#0f131f] px-2 py-1 text-[11px] text-slate-300 hover:border-[#3a4766] select-none">
                                    <input
                                      type="checkbox"
                                      className="h-3.5 w-3.5 accent-indigo-500 cursor-pointer"
                                      checked={highlightNer}
                                      onChange={(e) => setHighlightNer(e.target.checked)}
                                    />
                                    <span>Highlight NER labels</span>
                                  </label>
                                )}
                              </div>
                              <HighlightedTranscript
                                text={row.transcript}
                                observations={highlightObservations}
                                highlightEnabled={highlightNer}
                              />
                            </div>

                            {(row.observations && row.observations.length > 0) || chips.length > 0 ? (
                              <div>
                                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
                                  Extracted NER Observations
                                </span>
                                <div className="mt-2 flex flex-wrap gap-1.5">
                                  {row.observations && row.observations.length > 0
                                    ? row.observations.map((obs) => (
                                        <span
                                          key={obs.id}
                                          className={`inline-flex items-center gap-1 rounded-sm px-2 py-1 text-xs border ${getEntityLabelClasses(
                                            obs.label,
                                          )}`}
                                        >
                                          <span className="opacity-75 font-semibold">{obs.label}:</span>
                                          <span>{obs.raw}</span>
                                          {obs.confidence != null ? (
                                            <span className={`font-mono text-[10px] ${confidenceTone(obs.confidence)}`}>
                                              {formatScorePct(obs.confidence)}
                                            </span>
                                          ) : null}
                                        </span>
                                      ))
                                    : chips.map((c, i) => (
                                        <span
                                          key={`${c.label}-${i}-full`}
                                          className={`rounded-sm px-2 py-1 text-xs border ${getEntityLabelClasses(c.label)}`}
                                        >
                                          <span className="opacity-75 font-semibold">{c.label}:</span> {c.value}
                                        </span>
                                      ))}
                                </div>
                              </div>
                            ) : null}

                            {jsonViewId === row.id ? (
                              <div className="mt-3">
                                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">
                                  Raw JSON
                                </span>
                                <pre className="mt-1.5 max-h-60 overflow-auto rounded-sm border border-white/10 bg-black/60 p-3 font-mono text-xs text-sky-300">
                                  {JSON.stringify(row, null, 2)}
                                </pre>
                              </div>
                            ) : null}
                          </div>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        ) : null}
      </div>

      {/* Pagination Controls */}
      <div className="ss-workbench-footer">
        <div className="flex items-center gap-3">
          <span>
            {total > 0
              ? `Showing ${(page - 1) * pageSize + 1}–${Math.min(page * pageSize, total)} of ${total.toLocaleString()}`
              : '0 spans'}
          </span>
          <label className="flex items-center gap-1.5 text-gray-500" htmlFor="span-page-size">
            <span>Rows</span>
            <select
              id="span-page-size"
              className="ss-select h-7 w-[4.25rem] text-xs"
              value={String(pageSize)}
              onChange={(e) => setPageSize(Number(e.target.value))}
            >
              {PAGE_SIZES.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2 text-xs cursor-pointer"
            disabled={page <= 1 || listQuery.isFetching}
            onClick={() => setPage(1)}
            title="First Page"
          >
            ««
          </button>
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2.5 text-xs cursor-pointer"
            disabled={page <= 1 || listQuery.isFetching}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            Previous
          </button>
          <span className="px-2 font-mono text-gray-300">
            {page} / {totalPages}
          </span>
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2.5 text-xs cursor-pointer"
            disabled={total === 0 || page >= totalPages || listQuery.isFetching}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2 text-xs cursor-pointer"
            disabled={total === 0 || page >= totalPages || listQuery.isFetching}
            onClick={() => setPage(totalPages)}
            title="Last Page"
          >
            »»
          </button>
        </div>
      </div>
      <NerCsvExporterModal
        open={exporterOpen}
        onClose={() => setExporterOpen(false)}
        availableLabels={availableEntityLabels}
        selectedIds={new Set<number>()}
        defaultScope="filters"
        activeFilters={{
          monitorId: monitorId ? Number.parseInt(monitorId, 10) : undefined,
          talkgroup: talkgroup.trim() || undefined,
          logEntryId: logEntryFilter,
          seqLabel: seqLabel || undefined,
          hideNoise,
          q: debouncedSearch.trim() || undefined,
          dateFrom: dateFrom.trim() || undefined,
          dateTo: dateTo.trim() || undefined,
          initialLabel: entityLabel || undefined,
        }}
      />
    </div>
  )
}
