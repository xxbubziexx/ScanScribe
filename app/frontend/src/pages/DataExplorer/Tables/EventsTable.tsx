import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { downloadEventsExportHeaders, eventsApi } from '@/lib/events'
import { isExportCancelledError } from '@/lib/exportTracker'
import { Spinner } from '@/components/ui/Spinner'
import { logsApi } from '@/lib/logs'
import { DatabaseDateRangePicker } from '@/components/database/DatabaseDateRangePicker'
import { errorMessage } from '@/types/api'
import { useToast } from '@/context/ToastContext'
import type { EventDetailResponse, EventListItem } from '@/types/events'
import { ColResizeHandle, useResizableColumns } from '../hooks/useResizableColumns'
import { WorkbenchRefreshControl } from '../components/WorkbenchRefreshControl'

const PAGE_SIZES = [25, 50, 100] as const

const DEFAULT_COL_WIDTHS = {
  event_id: 120,
  status: 90,
  monitor: 135,
  type: 165,
  location: 220,
  units: 165,
  spans: 80,
  created: 155,
} as const

type EventsCol = keyof typeof DEFAULT_COL_WIDTHS

function formatTime(iso: string | null | undefined) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

function copyToClipboard(text: string, onSuccess: () => void) {
  void navigator.clipboard.writeText(text).then(onSuccess)
}

function EventDetailSection({ eventId, event }: { eventId: string; event: EventListItem }) {
  const { addToast } = useToast()
  const [activeTab, setActiveTab] = useState<'overview' | 'transcripts' | 'json'>('overview')

  const detailQuery = useQuery<EventDetailResponse>({
    queryKey: ['event-detail', eventId],
    queryFn: () => eventsApi.detail(eventId),
    staleTime: 10_000,
  })

  const detail = detailQuery.data
  const rawPayload = detail ? detail : event

  return (
    <div className="border-t border-white/10 bg-black/30 p-4">
      {/* Sub tabs inside drawer */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-white/10 pb-3">
        <div className="flex gap-2">
          <button
            type="button"
            className={`rounded-sm px-3 py-1 text-xs font-medium transition ${
              activeTab === 'overview'
                ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-500/30'
                : 'text-gray-400 hover:text-gray-200'
            }`}
            onClick={() => setActiveTab('overview')}
          >
            Overview & Summary
          </button>
          <button
            type="button"
            className={`rounded-sm px-3 py-1 text-xs font-medium transition ${
              activeTab === 'transcripts'
                ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-500/30'
                : 'text-gray-400 hover:text-gray-200'
            }`}
            onClick={() => setActiveTab('transcripts')}
          >
            Linked Transcripts ({detail?.transcripts.length ?? event.spans_attached})
          </button>
          <button
            type="button"
            className={`rounded-sm px-3 py-1 text-xs font-medium transition ${
              activeTab === 'json'
                ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-500/30'
                : 'text-gray-400 hover:text-gray-200'
            }`}
            onClick={() => setActiveTab('json')}
          >
            Raw JSON Payload
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            className="ss-btn-ghost text-xs"
            onClick={() => {
              copyToClipboard(JSON.stringify(rawPayload, null, 2), () => {
                addToast('Event JSON copied to clipboard', 'success')
              })
            }}
          >
            Copy JSON
          </button>
          <Link
            to="/events"
            className="ss-btn-ghost text-xs text-sky-300 hover:text-sky-200"
          >
            View in Incidents →
          </Link>
        </div>
      </div>

      {activeTab === 'overview' && (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-3">
            <div>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">Summary</span>
              <p className="mt-1 rounded-sm border border-white/5 bg-white/[0.02] p-3 text-xs leading-relaxed text-gray-200">
                {event.summary || 'No summary generated yet.'}
              </p>
            </div>

            <div>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">Trigger Transcript</span>
              <p className="mt-1 rounded-sm border border-white/5 bg-white/[0.02] p-3 font-mono text-xs text-gray-300">
                {event.original_transcription || '—'}
              </p>
            </div>
          </div>

          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="rounded-sm border border-white/5 bg-white/[0.02] p-2.5">
                <span className="block text-[10px] uppercase text-gray-500">Status Detail</span>
                <span className="mt-0.5 block font-medium text-gray-200">{event.status_detail || '—'}</span>
              </div>
              <div className="rounded-sm border border-white/5 bg-white/[0.02] p-2.5">
                <span className="block text-[10px] uppercase text-gray-500">Broadcast Type</span>
                <span className="mt-0.5 block font-medium text-gray-200">{event.broadcast_type || '—'}</span>
              </div>
              <div className="rounded-sm border border-white/5 bg-white/[0.02] p-2.5">
                <span className="block text-[10px] uppercase text-gray-500">Resolved Address</span>
                <span className="mt-0.5 block font-medium text-gray-200">{event.resolved_address || '—'}</span>
              </div>
              <div className="rounded-sm border border-white/5 bg-white/[0.02] p-2.5">
                <span className="block text-[10px] uppercase text-gray-500">Coordinates</span>
                <span className="mt-0.5 block font-mono text-gray-200">
                  {event.latitude != null && event.longitude != null
                    ? `${event.latitude.toFixed(5)}, ${event.longitude.toFixed(5)}`
                    : '—'}
                </span>
              </div>
            </div>

            {event.units ? (
              <div>
                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-500">Units Mentioned</span>
                <div className="mt-1 flex flex-wrap gap-1">
                  {event.units.split(',').map((u, i) => (
                    <span
                      key={i}
                      className="rounded-sm bg-emerald-500/10 px-2 py-0.5 font-mono text-xs text-emerald-300 border border-emerald-500/20"
                    >
                      {u.trim()}
                    </span>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}

      {activeTab === 'transcripts' && (
        <div className="space-y-3">
          {detailQuery.isLoading ? (
            <p className="text-xs text-gray-500">Loading linked audio transcripts…</p>
          ) : detail?.transcripts.length === 0 ? (
            <p className="text-xs text-gray-500">No transcripts linked to this event.</p>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto pr-1">
              {detail?.transcripts.map((t, i) => (
                <div key={i} className="rounded-sm border border-white/10 bg-white/[0.02] p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/5 pb-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-gray-400">Log #{t.log_entry_id}</span>
                      <span className="rounded-sm bg-indigo-500/10 px-1.5 py-0.5 text-[10px] text-indigo-300">
                        {t.talkgroup}
                      </span>
                      {t.is_trigger ? (
                        <span className="rounded-sm bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                          Trigger
                        </span>
                      ) : null}
                    </div>
                    <span className="text-gray-500">{formatTime(t.timestamp)}</span>
                  </div>

                  <p className="mt-2 text-gray-200 whitespace-pre-wrap">{t.transcript}</p>

                  {t.llm_reason ? (
                    <div className="mt-2 text-[11px] text-gray-400 italic">
                      <span className="text-gray-500">LLM Reasoning:</span> {t.llm_reason}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {activeTab === 'json' && (
        <pre className="max-h-[32rem] overflow-auto rounded-sm border border-white/10 bg-black/60 p-4 font-mono text-xs leading-relaxed text-emerald-300">
          {JSON.stringify(rawPayload, null, 2)}
        </pre>
      )}
    </div>
  )
}

export function EventsTable() {
  const { addToast } = useToast()
  const [monitorId, setMonitorId] = useState<string>('')
  const [status, setStatus] = useState<string>('')
  const [search, setSearch] = useState<string>('')
  const [debouncedSearch, setDebouncedSearch] = useState<string>('')
  const [dateFrom, setDateFrom] = useState<string>('')
  const [dateTo, setDateTo] = useState<string>('')
  const [sortBy, setSortBy] = useState<string>('created_at')
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc')
  const [pageSize, setPageSize] = useState<number>(50)
  const [page, setPage] = useState<number>(1)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [isExporting, setIsExporting] = useState<boolean>(false)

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
  }, [monitorId, status, debouncedSearch, dateFrom, dateTo, sortBy, sortOrder, pageSize])

  const monitorsQuery = useQuery({
    queryKey: ['events-monitors'],
    queryFn: () => eventsApi.monitors(),
    staleTime: 60_000,
  })

  const monitorById = useMemo(() => {
    const m = new Map<number, string>()
    for (const row of monitorsQuery.data ?? []) {
      m.set(row.id, row.name)
    }
    return m
  }, [monitorsQuery.data])

  const eventsQuery = useQuery({
    queryKey: [
      'data-explorer-events',
      page,
      pageSize,
      monitorId,
      status,
      debouncedSearch,
      dateFrom,
      dateTo,
      sortBy,
      sortOrder,
    ],
    queryFn: () =>
      eventsApi.list({
        monitorId: monitorId ? Number.parseInt(monitorId, 10) : undefined,
        status: status || undefined,
        q: debouncedSearch.trim() || undefined,
        dateFrom: dateFrom.trim() || undefined,
        dateTo: dateTo.trim() || undefined,
        sortBy,
        sortOrder,
        limit: pageSize,
        offset: (page - 1) * pageSize,
      }),
    staleTime: 5_000,
  })

  const total = eventsQuery.data?.total ?? 0
  const rows = eventsQuery.data?.items ?? []
  const totalPages = Math.max(1, Math.ceil(total / pageSize))

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc')
    } else {
      setSortBy(col)
      setSortOrder('desc')
    }
  }

  const handleExport = async () => {
    setIsExporting(true)
    try {
      await downloadEventsExportHeaders({
        monitorId: monitorId ? Number.parseInt(monitorId, 10) : undefined,
        status: status || undefined,
        dateFrom: dateFrom.trim() || undefined,
        dateTo: dateTo.trim() || undefined,
      })
    } catch (e) {
      if (!isExportCancelledError(e)) {
        addToast(errorMessage(e, 'Failed to export events'), 'error')
      }
    } finally {
      setIsExporting(false)
    }
  }

  const renderSortIndicator = (col: string) => {
    if (sortBy !== col) return <span className="ml-1 text-gray-600">↕</span>
    return <span className="ml-1 text-indigo-400">{sortOrder === 'asc' ? '▲' : '▼'}</span>
  }

  const hasFilters = Boolean(monitorId || status || search.trim() || dateFrom || dateTo)
  const {
    widths: colWidths,
    totalWidth: colTotalWidth,
    isCustomized: hasCustomWidths,
    activeCol: activeResizeCol,
    startResize,
    resetColumn,
    resetAll: resetColWidths,
  } = useResizableColumns<EventsCol>('events', DEFAULT_COL_WIDTHS)
  const clearFilters = () => {
    setMonitorId('')
    setStatus('')
    setSearch('')
    setDebouncedSearch('')
    setDateFrom('')
    setDateTo('')
  }

  return (
    <div className="ss-workbench-pane">
      <div className="ss-workbench-header">
        <div className="flex items-center gap-2.5">
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">Events</h2>
          <span className="font-mono text-[11px] text-slate-500">events</span>
          <span className="ss-events-pill-tiny font-mono">
            {total.toLocaleString()} event{total === 1 ? '' : 's'}
          </span>
        </div>

        <div className="flex items-center gap-2">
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
          <WorkbenchRefreshControl
            total={eventsQuery.data?.total}
            dataUpdatedAt={eventsQuery.dataUpdatedAt}
            isFetching={eventsQuery.isFetching}
            filterKey={JSON.stringify([monitorId, status, debouncedSearch, dateFrom, dateTo])}
            onRefresh={async () => {
              const res = await eventsQuery.refetch()
              return res.data?.total
            }}
          />
          <button
            type="button"
            className="ss-btn-ghost inline-flex h-8 items-center gap-1.5 px-3 text-xs cursor-pointer disabled:opacity-50"
            disabled={isExporting}
            onClick={() => void handleExport()}
          >
            {isExporting && <Spinner />}
            <span>{isExporting ? 'Exporting…' : 'Export CSV'}</span>
          </button>
        </div>
      </div>

      {/* Filter Controls */}
      <div className="ss-workbench-filters">
        <div>
          <label className="ss-form-label" htmlFor="event-monitor">
            Monitor
          </label>
          <select
            id="event-monitor"
            className="ss-select h-8 min-w-[9.5rem] text-xs"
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
          <label className="ss-form-label" htmlFor="event-status">
            Status
          </label>
          <select
            id="event-status"
            className="ss-select h-8 w-28 text-xs"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="open">Open</option>
            <option value="closed">Closed</option>
          </select>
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

        <div className="min-w-[12rem] flex-1">
          <label className="ss-form-label" htmlFor="event-search">
            Search
          </label>
          <input
            id="event-search"
            type="search"
            className="ss-input h-8 text-xs"
            placeholder="Type, location, units, summary…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>

      <div className="ss-workbench-grid-wrap">
        {eventsQuery.isError && (
          <p className="ss-form-error m-4" role="alert">
            {errorMessage(eventsQuery.error, 'Failed to load events table')}
          </p>
        )}

        {eventsQuery.isLoading && <p className="p-5 text-xs text-gray-500">Loading events…</p>}

        {eventsQuery.isSuccess && rows.length === 0 ? (
          <p className="ss-empty m-4 not-italic">No events match the selected filters.</p>
        ) : !eventsQuery.isLoading && !eventsQuery.isError && rows.length > 0 ? (
          <table
            className="ss-workbench-table ss-workbench-table--resizable"
            style={{ width: `${colTotalWidth + 32}px`, minWidth: '100%' }}
          >
            <colgroup>
              <col style={{ width: '32px' }} />
              <col style={{ width: `${colWidths.event_id}px` }} />
              <col style={{ width: `${colWidths.status}px` }} />
              <col style={{ width: `${colWidths.monitor}px` }} />
              <col style={{ width: `${colWidths.type}px` }} />
              <col style={{ width: `${colWidths.location}px` }} />
              <col style={{ width: `${colWidths.units}px` }} />
              <col style={{ width: `${colWidths.spans}px` }} />
              <col style={{ width: `${colWidths.created}px` }} />
            </colgroup>
            <thead>
              <tr>
                <th className="w-8" />
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('event_id')}
                  aria-sort={sortBy === 'event_id' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Event ID {renderSortIndicator('event_id')}
                  <ColResizeHandle
                    col="event_id"
                    label="Event ID"
                    isActive={activeResizeCol === 'event_id'}
                    onMouseDown={(e) => startResize('event_id', e)}
                    onDoubleClick={() => resetColumn('event_id')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('status')}
                  aria-sort={sortBy === 'status' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Status {renderSortIndicator('status')}
                  <ColResizeHandle
                    col="status"
                    label="Status"
                    isActive={activeResizeCol === 'status'}
                    onMouseDown={(e) => startResize('status', e)}
                    onDoubleClick={() => resetColumn('status')}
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
                  onClick={() => toggleSort('event_type')}
                  aria-sort={sortBy === 'event_type' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Type {renderSortIndicator('event_type')}
                  <ColResizeHandle
                    col="type"
                    label="Type"
                    isActive={activeResizeCol === 'type'}
                    onMouseDown={(e) => startResize('type', e)}
                    onDoubleClick={() => resetColumn('type')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('location')}
                  aria-sort={sortBy === 'location' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Location {renderSortIndicator('location')}
                  <ColResizeHandle
                    col="location"
                    label="Location"
                    isActive={activeResizeCol === 'location'}
                    onMouseDown={(e) => startResize('location', e)}
                    onDoubleClick={() => resetColumn('location')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('units')}
                  aria-sort={sortBy === 'units' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Units {renderSortIndicator('units')}
                  <ColResizeHandle
                    col="units"
                    label="Units"
                    isActive={activeResizeCol === 'units'}
                    onMouseDown={(e) => startResize('units', e)}
                    onDoubleClick={() => resetColumn('units')}
                  />
                </th>
                <th
                  className="cursor-pointer select-none"
                  onClick={() => toggleSort('spans_attached')}
                  aria-sort={sortBy === 'spans_attached' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  Spans {renderSortIndicator('spans_attached')}
                  <ColResizeHandle
                    col="spans"
                    label="Spans"
                    isActive={activeResizeCol === 'spans'}
                    onMouseDown={(e) => startResize('spans', e)}
                    onDoubleClick={() => resetColumn('spans')}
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
                const isOpen = expandedId === row.event_id
                return (
                  <Fragment key={row.event_id}>
                    <tr
                      className="cursor-pointer hover:bg-white/[0.03] transition-colors"
                      onClick={() => setExpandedId(isOpen ? null : row.event_id)}
                    >
                      <td className="text-gray-500">{isOpen ? '▼' : '▶'}</td>
                      <td className="whitespace-nowrap font-mono font-semibold text-indigo-300">
                        {row.event_id.length > 12 ? row.event_id.slice(0, 12) + '…' : row.event_id}
                      </td>
                      <td>
                        <span
                          className={`rounded-sm px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                            row.status === 'open'
                              ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/20'
                              : 'bg-gray-500/15 text-gray-400 border border-gray-500/20'
                          }`}
                        >
                          {row.status}
                        </span>
                      </td>
                      <td className="font-medium text-slate-300">
                        {monitorById.get(row.monitor_id) ?? `Monitor #${row.monitor_id}`}
                      </td>
                      <td>
                        <div className="flex flex-col">
                          <span className="font-semibold text-slate-100">{row.event_type || '—'}</span>
                          {row.broadcast_type ? (
                            <span className="text-[10px] font-medium text-amber-300/90">{row.broadcast_type}</span>
                          ) : null}
                        </div>
                      </td>
                      <td className="truncate font-medium text-sky-200" title={row.location || ''}>
                        {row.location || '—'}
                      </td>
                      <td className="truncate font-mono text-emerald-300/90" title={row.units || ''}>
                        {row.units || '—'}
                      </td>
                      <td>
                        <span className="rounded-sm bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300 border border-amber-500/20">
                          {row.spans_attached}
                        </span>
                      </td>
                      <td className="whitespace-nowrap font-mono text-slate-400">{formatTime(row.created_at)}</td>
                    </tr>

                    {isOpen ? (
                      <tr>
                        <td colSpan={9} className="p-0">
                          <EventDetailSection eventId={row.event_id} event={row} />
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
              : '0 events'}
          </span>
          <label className="flex items-center gap-1.5 text-gray-500" htmlFor="event-page-size">
            <span>Rows</span>
            <select
              id="event-page-size"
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
            disabled={page <= 1 || eventsQuery.isFetching}
            onClick={() => setPage(1)}
            title="First Page"
          >
            ««
          </button>
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2.5 text-xs cursor-pointer"
            disabled={page <= 1 || eventsQuery.isFetching}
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
            disabled={total === 0 || page >= totalPages || eventsQuery.isFetching}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
          <button
            type="button"
            className="ss-btn-ghost h-7 px-2 text-xs cursor-pointer"
            disabled={total === 0 || page >= totalPages || eventsQuery.isFetching}
            onClick={() => setPage(totalPages)}
            title="Last Page"
          >
            »»
          </button>
        </div>
      </div>
    </div>
  )
}
