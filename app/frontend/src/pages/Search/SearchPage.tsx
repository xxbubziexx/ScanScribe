import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { insights } from '@/lib/insights'
import type { LogEntry, SearchFilters, TalkgroupEntry } from '@/types/insights'
import { DatabaseDateRangePicker } from '@/components/database/DatabaseDateRangePicker'
import { Icon } from '@/components/ui/Icon'
import { RadioLoader } from '@/components/ui/RadioLoader'
import { SearchHistoryInput } from '@/components/ui/SearchHistoryInput'
import { exportTracker, triggerBlobDownload } from '@/lib/exportTracker'
import { useAdminCapability } from '@/hooks/useAdminCapability'
import { TRANSMISSIONS_SEARCH_HISTORY_KEY, useSearchHistory } from '@/hooks/useSearchHistory'
import { getInitialDateRange, isPageReload, todayIso } from '@/lib/dateSelection'
import { formatBytes } from '@/pages/Database/utils/formatBytes'

function confidenceBadgeTone(confidence: number): string {
  if (confidence >= 0.85) return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
  if (confidence >= 0.65) return 'border-amber-500/30 bg-amber-500/10 text-amber-300'
  return 'border-rose-500/30 bg-rose-500/10 text-rose-300'
}

function confidenceTextTone(confidence: number): string {
  if (confidence >= 0.85) return 'text-emerald-400'
  if (confidence >= 0.65) return 'text-amber-300'
  return 'text-rose-400'
}

function formatTime(ts: string) {
  return new Date(ts).toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function formatDateShort(ts: string) {
  return new Date(ts).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

function hourLabel(h: number) {
  const h12 = h === 0 ? 12 : h > 12 ? h - 12 : h
  return `${h12}:00 ${h < 12 ? 'AM' : 'PM'}`
}

function highlight(text: string, kw: string) {
  if (!kw || !text) return text
  const parts = text.split(new RegExp(`(${kw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi'))
  return parts.map((p, i) =>
    p.toLowerCase() === kw.toLowerCase() ? (
      <mark key={i} className="ss-highlight">
        {p}
      </mark>
    ) : (
      p
    ),
  )
}

function SearchIcon({ className = 'h-4 w-4' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <circle cx="7" cy="7" r="4.5" />
      <path d="M10.5 10.5L14 14" strokeLinecap="round" />
    </svg>
  )
}

function PlayIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="currentColor" aria-hidden="true">
      <path d="M4 3.5v9l8-4.5-8-4.5z" />
    </svg>
  )
}

function StopIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="currentColor" aria-hidden="true">
      <rect x="3.5" y="3.5" width="9" height="9" rx="1" />
    </svg>
  )
}

function DownloadIcon({ className = 'h-4 w-4' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <path d="M8 2.5v8m0 0l-3-3m3 3l3-3M3 13.5h10" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function FilterResetIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <path d="M2.5 8a5.5 5.5 0 1 0 1.2-3.4M2.5 3.5v2.8h2.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function ChevronDownIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M4 6l4 4 4-4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function CopyIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true">
      <rect x="5" y="5" width="8" height="8" rx="1.5" />
      <path d="M3 11V3.5A1.5 1.5 0 0 1 4.5 2H11" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function CheckIcon({ className = 'h-3.5 w-3.5' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <path d="M3.5 8.5l3 3 6-6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const { canAdmin } = useAdminCapability()
  const viewOnly = !canAdmin

  const initialRange = useMemo(() => getInitialDateRange(searchParams), [])
  const [dateFrom, setDateFrom] = useState(initialRange.from)
  const [dateTo, setDateTo] = useState(initialRange.to)

  // On page mount/refresh, strip any multi-day or reload date params to enforce current day only
  useEffect(() => {
    const pFrom = searchParams.get('date_from') || searchParams.get('date')
    const pTo = searchParams.get('date_to') || searchParams.get('date')
    const isMultiDay = Boolean(pFrom && pTo && pFrom !== pTo)
    if (isPageReload() || isMultiDay) {
      const clean = new URLSearchParams(searchParams)
      clean.delete('date_from')
      clean.delete('date_to')
      clean.delete('date')
      setSearchParams(clean, { replace: true })
      const today = todayIso()
      setDateFrom(today)
      setDateTo(today)
    }
  }, [searchParams, setSearchParams])

  const [filters, setFilters] = useState<SearchFilters>({
    keyword: searchParams.get('keyword') || '',
    talkgroups: Array.from(new Set([
      ...searchParams.getAll('talkgroup'),
      ...searchParams.getAll('talkgroups'),
      ...(searchParams.get('talkgroups') ? searchParams.get('talkgroups')!.split(',') : []),
    ])).filter(Boolean),
    hour: searchParams.get('hour') || '',
    radioId: searchParams.get('radio_id') || '',
    sort: (searchParams.get('sort') as SearchFilters['sort']) || 'newest',
    limit: Number(searchParams.get('limit')) || 50,
  })

  const [results, setResults] = useState<LogEntry[]>([])
  const [total, setTotal] = useState(0)
  const {
    history: searchHistory,
    recordSearch,
    removeEntry: removeSearchEntry,
    clearHistory: clearSearchHistory,
  } = useSearchHistory(TRANSMISSIONS_SEARCH_HISTORY_KEY)
  const [loading, setLoading] = useState(false)
  const [tgSearch, setTgSearch] = useState('')
  const [tgOpen, setTgOpen] = useState(false)
  const [mobileFiltersOpen, setMobileFiltersOpen] = useState(false)
  const tgDropRef = useRef<HTMLDivElement>(null)
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [playingId, setPlayingId] = useState<number | null>(null)
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())
  const [copiedId, setCopiedId] = useState<number | null>(null)

  const toggleExpand = (id: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const expandAll = () => {
    setExpandedIds(new Set(results.map((r) => r.id)))
  }

  const collapseAll = () => {
    setExpandedIds(new Set())
  }

  const copyTranscript = (id: number, text: string) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedId(id)
      setTimeout(() => setCopiedId(null), 2000)
    })
  }

  // Active dates for the calendar dots
  const { data: datesData } = useQuery({
    queryKey: ['active-dates'],
    queryFn: () => insights.activeDates(),
    staleTime: 5 * 60 * 1000,
  })
  const activeDates = datesData?.dates ?? []

  // Talkgroups for the dropdown (scoped strictly to the active date/range)
  const isSingleDay = !dateTo || dateFrom === dateTo
  const { data: statsData } = useQuery({
    queryKey: ['insights-stats', dateFrom, dateTo, isSingleDay],
    queryFn: () => insights.stats(dateFrom, isSingleDay ? 'hourly' : 'daily', dateTo),
    staleTime: 60_000,
  })
  const allTalkgroups: TalkgroupEntry[] = statsData?.talkgroups_all ?? []

  useEffect(() => {
    if (!statsData?.talkgroups_all) return
    const allowed = new Set(
      statsData.talkgroups_all.map((t) => (t.talkgroup ?? '').trim()).filter(Boolean),
    )
    setFilters((prev) => {
      if (prev.talkgroups.length === 0) return prev
      const next = prev.talkgroups.filter((tg) => allowed.has(tg))
      return next.length === prev.talkgroups.length ? prev : { ...prev, talkgroups: next }
    })
  }, [statsData?.talkgroups_all])

  const doSearch = useCallback(
    async (f: SearchFilters, from: string, to: string) => {
      setLoading(true)
      try {
        const params = new URLSearchParams({
          date: from,
          keyword: f.keyword,
          hour: f.hour,
          sort: f.sort,
          limit: String(f.limit ?? 50),
        })
        if (from && to && from !== to) {
          params.set('date_from', from)
          params.set('date_to', to)
        }
        if (f.radioId?.trim()) params.set('radio_id', f.radioId.trim())
        f.talkgroups.forEach((tg) => params.append('talkgroup', tg))
        const data = await insights.search(params)
        setResults(data.results ?? [])
        setTotal(data.total ?? 0)
      } catch {
        setResults([])
        setTotal(0)
      } finally {
        setLoading(false)
      }
    },
    [],
  )

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current)
    debounceRef.current = setTimeout(() => {
      doSearch(filters, dateFrom, dateTo)
    }, 250)
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current)
    }
  }, [filters, dateFrom, dateTo, doSearch])

  // Sync with searchParams
  useEffect(() => {
    const params = new URLSearchParams()
    const today = todayIso()
    if (dateFrom && dateTo && dateFrom === dateTo && dateFrom !== today) {
      params.set('date', dateFrom)
    }
    if (filters.keyword) params.set('keyword', filters.keyword)
    if (filters.radioId?.trim()) params.set('radio_id', filters.radioId.trim())
    if (filters.hour) params.set('hour', filters.hour)
    if (filters.sort && filters.sort !== 'newest') params.set('sort', filters.sort)
    if (filters.limit && filters.limit !== 50) params.set('limit', String(filters.limit))
    filters.talkgroups.forEach((tg) => params.append('talkgroup', tg))
    setSearchParams(params, { replace: true })
  }, [dateFrom, dateTo, filters, setSearchParams])

  // Stop playing audio when leaving SearchPage
  useEffect(() => {
    return () => {
      if (audioRef.current) {
        audioRef.current.pause()
        audioRef.current = null
      }
    }
  }, [])

  // Close TG dropdown on outside click
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (tgDropRef.current && !tgDropRef.current.contains(e.target as Node)) {
        setTgOpen(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  function toggleTg(tg: string) {
    const has = filters.talkgroups.includes(tg)
    setFilters((prev) => ({
      ...prev,
      talkgroups: has ? prev.talkgroups.filter((t) => t !== tg) : [...prev.talkgroups, tg],
    }))
  }

  function clearFilters() {
    setFilters({
      keyword: '',
      talkgroups: [],
      radioId: '',
      hour: '',
      sort: 'newest',
      limit: 50,
    })
  }

  function toggleAudio(id: number, path: string) {
    if (!path || path === 'file not saved') return
    const url = '/' + path.replace(/^\/+/, '')
    if (playingId === id && audioRef.current) {
      audioRef.current.pause()
      audioRef.current.currentTime = 0
      audioRef.current = null
      setPlayingId(null)
      return
    }
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current = null
    }
    const a = new Audio(url)
    a.play()
      .then(() => {
        audioRef.current = a
        setPlayingId(id)
        a.onended = () => {
          setPlayingId(null)
          audioRef.current = null
        }
      })
      .catch(() => {
        setPlayingId(null)
        audioRef.current = null
      })
  }

  function exportCsv() {
    if (results.length === 0) return
    const id = exportTracker.startJob({
      label: 'Search Results CSV',
      format: 'CSV',
    })
    const rows = [
      ['ID', 'Timestamp', 'Talkgroup', 'Duration (s)', 'Transcript'],
      ...results.map((r) => [
        String(r.id),
        r.timestamp ? new Date(r.timestamp).toISOString() : '',
        r.talkgroup ?? '',
        String(r.duration ?? ''),
        `"${(r.transcript ?? '').replace(/"/g, '""')}"`,
      ]),
    ]
    const csv = rows.map((r) => r.join(',')).join('\n')
    const blob = new Blob([csv], { type: 'text/csv; charset=utf-8' })
    const filename = `scanscribe_search_${dateFrom}_${dateTo}.csv`
    triggerBlobDownload(blob, filename)
    exportTracker.completeJob(id, {
      filename,
      bytes: blob.size,
      summary: `${results.length.toLocaleString()} row${results.length === 1 ? '' : 's'}`,
    })
  }

  const filteredTgList = allTalkgroups.filter((tg) =>
    (tg.talkgroup ?? '').toLowerCase().includes(tgSearch.toLowerCase()),
  )

  const secondaryFilterCount =
    filters.talkgroups.length +
    (filters.radioId?.trim() ? 1 : 0) +
    (filters.hour ? 1 : 0) +
    (filters.sort !== 'newest' ? 1 : 0) +
    (filters.limit !== 50 ? 1 : 0)

  const activeFilterCount = (filters.keyword ? 1 : 0) + secondaryFilterCount

  return (
    <div className="w-full space-y-4">
      {/* Search Header & Toolbar */}
      <div className="ss-glass-panel relative z-30 flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 pb-4">
          <div className="flex items-center gap-2">
            <SearchIcon className="h-5 w-5 text-indigo-400" />
            <h1 className="text-base font-semibold text-gray-100">Transcriptions Search & Investigation</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <DatabaseDateRangePicker
              from={dateFrom}
              to={dateTo}
              activeDates={activeDates}
              onChange={(f, t) => {
                setDateFrom(f)
                setDateTo(t)
              }}
            />
            {!viewOnly && (
              <button
                type="button"
                onClick={exportCsv}
                disabled={results.length === 0}
                className="ss-btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium disabled:opacity-40"
                title="Export results to CSV"
              >
                <DownloadIcon className="h-3.5 w-3.5" />
                Export CSV
              </button>
            )}
          </div>
        </div>

        {/* Filter Controls Row */}
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-5">
          {/* Keyword Search + Mobile Filters Toggle */}
          <div className="flex items-center gap-2 sm:block">
            <SearchHistoryInput
              variant="glass"
              wrapperClassName="flex-1"
              type="text"
              ariaLabel="Search transcript text"
              placeholder="Search transcript text…"
              value={filters.keyword}
              onChange={(next) => setFilters((prev) => ({ ...prev, keyword: next }))}
              leadingIcon={<SearchIcon className="h-3.5 w-3.5" />}
              showClearButton
              inputClassName="w-full min-h-[44px] sm:min-h-0 rounded-lg border border-white/10 bg-black/40 py-2 pl-9 pr-9 text-sm sm:text-xs text-gray-200 placeholder-gray-500 transition-colors focus:border-indigo-500 focus:outline-none"
              history={searchHistory}
              onRecordHistory={recordSearch}
              onRemoveHistory={removeSearchEntry}
              onClearHistory={clearSearchHistory}
            />
            <button
              type="button"
              aria-expanded={mobileFiltersOpen}
              onClick={() => setMobileFiltersOpen((v) => !v)}
              className={`sm:hidden inline-flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors cursor-pointer ${
                mobileFiltersOpen || secondaryFilterCount > 0
                  ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-200'
                  : 'border-white/10 bg-black/40 text-gray-300 hover:border-white/20'
              }`}
            >
              <Icon name="settings" size={14} />
              <span>Filters</span>
              {secondaryFilterCount > 0 && (
                <span className="rounded bg-indigo-500 px-1.5 py-0.5 text-[10px] font-bold leading-none text-white">
                  {secondaryFilterCount}
                </span>
              )}
            </button>
          </div>

          {/* Radio ID Filter */}
          <div className={`relative ${mobileFiltersOpen ? 'block' : 'hidden'} sm:block`}>
            <input
              type="text"
              aria-label="Filter Radio ID"
              placeholder="Filter Radio ID…"
              value={filters.radioId ?? ''}
              onChange={(e) => setFilters((prev) => ({ ...prev, radioId: e.target.value }))}
              className="w-full min-h-[42px] sm:min-h-0 rounded-lg border border-white/10 bg-black/40 px-3 py-2 pr-9 font-mono text-sm sm:text-xs text-gray-200 placeholder-gray-500 transition-colors focus:border-emerald-500 focus:outline-none"
            />
            {filters.radioId && (
              <button
                type="button"
                aria-label="Clear Radio ID filter"
                onClick={() => setFilters((prev) => ({ ...prev, radioId: '' }))}
                className="absolute inset-y-0 right-0 flex min-w-[36px] items-center justify-center text-gray-500 hover:text-gray-300 cursor-pointer"
              >
                <Icon name="close" size={14} />
              </button>
            )}
          </div>

          {/* Talkgroup Filter Dropdown */}
          <div
            className={`relative ${mobileFiltersOpen ? 'block' : 'hidden'} sm:block`}
            ref={tgDropRef}
          >
            <button
              type="button"
              onClick={() => setTgOpen((v) => !v)}
              className="flex min-h-[42px] sm:min-h-0 w-full items-center justify-between rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm sm:text-xs text-gray-200 hover:border-white/20 cursor-pointer"
            >
              <span className="truncate">
                {filters.talkgroups.length === 0
                  ? 'All Talkgroups'
                  : `${filters.talkgroups.length} Talkgroup${filters.talkgroups.length > 1 ? 's' : ''}`}
              </span>
              <span className="ml-2 text-gray-500">▾</span>
            </button>

            {tgOpen && (
              <div className="absolute left-0 top-full z-40 mt-1 max-h-64 w-full sm:w-72 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-lg border border-white/10 bg-gray-950 p-2 shadow-2xl">
                <div className="mb-2 flex items-center gap-1.5">
                  <input
                    type="text"
                    placeholder="Filter talkgroups…"
                    value={tgSearch}
                    onChange={(e) => setTgSearch(e.target.value)}
                    className="min-w-0 flex-1 rounded border border-white/10 bg-black/50 px-2.5 py-1.5 sm:py-1 text-xs text-gray-200 placeholder-gray-500 focus:outline-none"
                  />
                  {filters.talkgroups.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setFilters((prev) => ({ ...prev, talkgroups: [] }))}
                      className="shrink-0 rounded border border-white/10 px-2 py-1.5 sm:py-1 text-[11px] text-gray-400 hover:text-white cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>
                <div className="space-y-0.5">
                  {filteredTgList.length === 0 ? (
                    <p className="py-2 text-center text-xs text-gray-500">No talkgroups found</p>
                  ) : (
                    filteredTgList.map((tg) => {
                      const name = tg.talkgroup ?? 'N/A'
                      const checked = filters.talkgroups.includes(name)
                      return (
                        <label
                          key={name}
                          className="flex min-h-[40px] sm:min-h-0 cursor-pointer items-center justify-between rounded px-2 py-2 sm:py-1 text-xs text-gray-300 hover:bg-white/5"
                        >
                          <div className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleTg(name)}
                              className="rounded border-white/20 bg-black/40 text-indigo-500"
                            />
                            <span className="font-mono">{name}</span>
                          </div>
                          <span className="text-[10px] text-gray-500">{tg.count}</span>
                        </label>
                      )
                    })
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Hour Filter */}
          <div className={`${mobileFiltersOpen ? 'block' : 'hidden'} sm:block`}>
            <select
              aria-label="Filter by hour"
              value={filters.hour}
              onChange={(e) => setFilters((prev) => ({ ...prev, hour: e.target.value }))}
              className="w-full min-h-[42px] sm:min-h-0 rounded-lg border border-white/10 bg-black/40 px-3 py-2 text-sm sm:text-xs text-gray-200 transition-colors focus:border-indigo-500 focus:outline-none"
            >
              <option value="">All Hours</option>
              {Array.from({ length: 24 }, (_, i) => (
                <option key={i} value={String(i)}>
                  {hourLabel(i)}
                </option>
              ))}
            </select>
          </div>

          {/* Sort & Limit */}
          <div className={`${mobileFiltersOpen ? 'flex' : 'hidden'} sm:flex items-center gap-2`}>
            <select
              aria-label="Sort results"
              value={filters.sort}
              onChange={(e) =>
                setFilters((prev) => ({ ...prev, sort: e.target.value as SearchFilters['sort'] }))
              }
              className="w-1/2 min-h-[42px] sm:min-h-0 rounded-lg border border-white/10 bg-black/40 px-2.5 py-2 text-sm sm:text-xs text-gray-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="newest">Newest first</option>
              <option value="oldest">Oldest first</option>
              <option value="longest">Longest duration</option>
              <option value="shortest">Shortest duration</option>
            </select>
            <select
              aria-label="Results limit"
              value={filters.limit}
              onChange={(e) => setFilters((prev) => ({ ...prev, limit: Number(e.target.value) }))}
              className="w-1/2 min-h-[42px] sm:min-h-0 rounded-lg border border-white/10 bg-black/40 px-2.5 py-2 text-sm sm:text-xs text-gray-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="25">25 items</option>
              <option value="50">50 items</option>
              <option value="100">100 items</option>
              <option value="200">200 items</option>
            </select>
          </div>
        </div>

        {/* Active Filters Badges & Count */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/5 pt-2 text-xs">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-gray-400">
              Showing <strong className="text-gray-200">{results.length}</strong> of{' '}
              <strong className="text-gray-200">{total}</strong> transmissions
            </span>

            {filters.talkgroups.map((tg) => (
              <span
                key={tg}
                className="inline-flex items-center gap-1 rounded bg-indigo-500/20 py-1 px-2.5 sm:py-0.5 sm:px-2 text-[11px] font-medium text-indigo-300"
              >
                TG: {tg}
                <button
                  type="button"
                  onClick={() => toggleTg(tg)}
                  className="flex min-w-[24px] min-h-[24px] sm:min-w-0 sm:min-h-0 items-center justify-center hover:text-white cursor-pointer"
                  title="Remove talkgroup filter"
                  aria-label={`Remove talkgroup ${tg}`}
                >
                  <Icon name="close" size={12} />
                </button>
              </span>
            ))}

            {filters.radioId?.trim() && (
              <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 py-1 px-2.5 sm:py-0.5 sm:px-2 font-mono text-[11px] font-medium text-emerald-300">
                RID: {filters.radioId}
                <button
                  type="button"
                  onClick={() => setFilters((prev) => ({ ...prev, radioId: '' }))}
                  className="flex min-w-[24px] min-h-[24px] sm:min-w-0 sm:min-h-0 items-center justify-center hover:text-white cursor-pointer"
                  title="Remove Radio ID filter"
                  aria-label="Remove Radio ID filter"
                >
                  <Icon name="close" size={12} />
                </button>
              </span>
            )}

            {filters.hour && (
              <span className="inline-flex items-center gap-1 rounded bg-indigo-500/20 py-1 px-2.5 sm:py-0.5 sm:px-2 text-[11px] font-medium text-indigo-300">
                {hourLabel(Number(filters.hour))}
                <button
                  type="button"
                  onClick={() => setFilters((prev) => ({ ...prev, hour: '' }))}
                  className="flex min-w-[24px] min-h-[24px] sm:min-w-0 sm:min-h-0 items-center justify-center hover:text-white cursor-pointer"
                  aria-label="Remove hour filter"
                >
                  <Icon name="close" size={12} />
                </button>
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            {results.length > 0 && (
              <button
                type="button"
                onClick={expandedIds.size === results.length ? collapseAll : expandAll}
                className="inline-flex items-center gap-1 text-[11px] text-gray-400 hover:text-gray-200 transition-colors"
                title={expandedIds.size === results.length ? 'Collapse all rows' : 'Expand all rows'}
              >
                <span>{expandedIds.size === results.length ? 'Collapse all' : 'Expand all'}</span>
              </button>
            )}

            {activeFilterCount > 0 && (
              <button
                type="button"
                onClick={clearFilters}
                className="inline-flex items-center gap-1 text-[11px] text-gray-400 hover:text-gray-200"
              >
                <FilterResetIcon className="h-3 w-3" />
                Reset filters
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Results Feed */}
      <div className="space-y-2">
        {loading ? (
          <div className="ss-glass-panel py-10 flex justify-center">
            <RadioLoader label="Searching transmissions" size={84} />
          </div>
        ) : results.length === 0 ? (
          <div className="ss-glass-panel py-12 text-center text-xs text-gray-500">
            No transmissions match your search criteria.
          </div>
        ) : (
          results.map((entry) => {
            const hasAudio = entry.audio_path && entry.audio_path !== 'file not saved'
            const isPlaying = playingId === entry.id
            const isExpanded = expandedIds.has(entry.id)
            const attached = entry.attached_events ?? []
            const entities = entry.entities ?? { units: [], locations: [], call_types: [], status: [] }
            const hasAnyEntities =
              (entities.units && entities.units.length > 0) ||
              (entities.locations && entities.locations.length > 0) ||
              (entities.call_types && entities.call_types.length > 0) ||
              (entities.status && entities.status.length > 0)
            const isVadRejected = (entry.transcript ?? '').trim().toUpperCase() === 'VAD_REJECTED'

            return (
              <div
                key={entry.id}
                onClick={() => toggleExpand(entry.id)}
                className={`group rounded-sm border transition-all cursor-pointer px-3.5 py-2.5 sm:px-4 sm:py-3 ${
                  isExpanded
                    ? 'border-indigo-500/50 border-l-2 border-l-indigo-400 bg-[#121726] shadow-lg shadow-black/40'
                    : 'border-[#1f2738] bg-[#0e131e] hover:border-[#2e3a54] hover:bg-[#121826]'
                }`}
              >
                {/* Header Metadata Strip */}
                <div className="flex items-center justify-between gap-2 pb-1">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5 sm:gap-2">
                    {/* Talkgroup */}
                    <span className="max-w-[175px] truncate rounded-sm border border-sky-500/25 bg-sky-500/10 px-2 py-0.5 text-xs font-bold text-sky-300 sm:max-w-none">
                      {entry.talkgroup ?? 'N/A'}
                    </span>

                    {/* Timestamp */}
                    <span className="font-mono text-xs text-slate-400 tabular-nums">
                      {entry.timestamp ? (
                        <>
                          <span className={dateFrom !== dateTo ? 'inline' : 'hidden sm:inline'}>
                            {formatDateShort(entry.timestamp)}{' '}
                          </span>
                          <span className="font-semibold text-slate-100">
                            {formatTime(entry.timestamp)}
                          </span>
                        </>
                      ) : (
                        ''
                      )}
                    </span>

                    {/* Duration */}
                    {entry.duration !== undefined && entry.duration !== null && (
                      <span className="rounded-sm border border-amber-500/25 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-amber-300">
                        {entry.duration.toFixed(1)}s
                      </span>
                    )}
                  </div>

                  {/* Actions on right */}
                  <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
                    {hasAudio && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          toggleAudio(entry.id, entry.audio_path)
                        }}
                        className={`inline-flex min-h-[38px] sm:min-h-0 items-center gap-1 rounded-sm border px-3 py-1.5 sm:px-2.5 sm:py-1 text-xs font-semibold transition-colors cursor-pointer ${
                          isPlaying
                            ? 'border-amber-500/40 bg-amber-600 text-white'
                            : 'border-indigo-500/35 bg-indigo-500/15 text-indigo-200 hover:bg-indigo-500/30'
                        }`}
                        title={isPlaying ? 'Stop audio' : 'Play transmission audio'}
                      >
                        {isPlaying ? <StopIcon className="h-3 w-3" /> : <PlayIcon className="h-3 w-3" />}
                        <span>{isPlaying ? 'Stop' : 'Play'}</span>
                      </button>
                    )}

                    <span
                      className="p-1 text-slate-400 hover:text-slate-200 transition-colors"
                      title={isExpanded ? 'Click to collapse details' : 'Click to expand full details'}
                    >
                      <ChevronDownIcon
                        className={`h-4 w-4 transition-transform duration-200 ${
                          isExpanded ? 'rotate-180 text-indigo-400' : ''
                        }`}
                      />
                    </span>
                  </div>
                </div>

                {/* Hero Transcript Preview (hidden when expanded so transcript isn't duplicated) */}
                {!isExpanded && (
                  <p
                    className={
                      isVadRejected
                        ? 'mt-2 font-mono text-xs italic text-zinc-500'
                        : 'font-transcript mt-2.5 text-[15.5px] sm:text-[15px] leading-[1.6] tracking-[0.005em] font-normal text-white antialiased line-clamp-3 sm:line-clamp-2'
                    }
                  >
                    {highlight(entry.transcript, filters.keyword)}
                  </p>
                )}

                {/* Secondary Metadata & NER Tag Strip */}
                {(entry.radio_alias ||
                  entry.radio_id ||
                  entry.system_name ||
                  (entry.confidence !== undefined && entry.confidence !== null) ||
                  attached.length > 0 ||
                  hasAnyEntities) && (
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 sm:gap-2">
                    {/* Radio ID / Alias & System */}
                    {(entry.radio_alias || entry.radio_id) && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          if (entry.radio_id) {
                            setFilters((prev) => ({ ...prev, radioId: entry.radio_id ?? '' }))
                          }
                        }}
                        className="rounded-sm border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/20 transition-colors cursor-pointer"
                        title={entry.radio_id ? `Filter by Radio ID ${entry.radio_id}` : undefined}
                      >
                        {entry.radio_alias
                          ? `${entry.radio_alias}${entry.radio_id ? ` (${entry.radio_id})` : ''}`
                          : `RID ${entry.radio_id}`}
                      </button>
                    )}
                    {entry.system_name && (
                      <span className="rounded-sm border border-white/10 bg-white/5 px-2 py-0.5 font-mono text-[11px] text-gray-300">
                        {entry.system_name}
                      </span>
                    )}

                    {/* Whisper ASR Confidence */}
                    {entry.confidence !== undefined && entry.confidence !== null && (
                      <span
                        className={`rounded-sm border px-1.5 py-0.5 font-mono text-[11px] font-bold ${confidenceBadgeTone(entry.confidence)}`}
                        title={`ASR Confidence: ${(entry.confidence * 100).toFixed(1)}%`}
                      >
                        {Math.round(entry.confidence * 100)}%
                      </span>
                    )}

                    {/* Attached Events */}
                    {attached.map((ev) => (
                      <Link
                        key={ev.id}
                        to={`/events?incident=${ev.id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="rounded-sm border border-indigo-500/35 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-semibold text-indigo-300 hover:bg-indigo-500/25"
                        title={`Attached Event: ${ev.event_id}`}
                      >
                        Incident #{ev.event_id}
                      </Link>
                    ))}

                    {/* Dynamic NER Badges (display IF present) */}
                    {entities.units && entities.units.length > 0 && (
                      <span
                        className="inline-flex items-center gap-1 rounded-sm border border-sky-500/30 bg-sky-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-sky-300"
                        title={`Units: ${entities.units.join(', ')}`}
                      >
                        <span className="text-sky-400/80 font-sans text-[9.5px] font-bold uppercase tracking-wider">UNITS</span>
                        <span>
                          {entities.units.slice(0, 2).join(', ')}
                          {entities.units.length > 2 ? ` +${entities.units.length - 2}` : ''}
                        </span>
                      </span>
                    )}

                    {entities.locations && entities.locations.length > 0 && (
                      <span
                        className="inline-flex items-center gap-1 rounded-sm border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-emerald-300 max-w-[200px]"
                        title={`Location: ${entities.locations.join(', ')}`}
                      >
                        <span className="text-emerald-400/80 font-sans text-[9.5px] font-bold uppercase tracking-wider shrink-0">LOC</span>
                        <span className="truncate">
                          {entities.locations[0]}
                          {entities.locations.length > 1 ? ` +${entities.locations.length - 1}` : ''}
                        </span>
                      </span>
                    )}

                    {entities.call_types && entities.call_types.length > 0 && (
                      <span
                        className="inline-flex items-center gap-1 rounded-sm border border-amber-500/30 bg-amber-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-300"
                        title={`Call Type: ${entities.call_types.join(', ')}`}
                      >
                        <span className="text-amber-400/80 font-sans text-[9.5px] font-bold uppercase tracking-wider">TYPE</span>
                        <span>{entities.call_types.join(', ')}</span>
                      </span>
                    )}

                    {entities.status && entities.status.length > 0 && (
                      <span
                        className="inline-flex items-center gap-1 rounded-sm border border-purple-500/30 bg-purple-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-purple-300"
                        title={`Status: ${entities.status.join(', ')}`}
                      >
                        <span className="text-purple-400/80 font-sans text-[9.5px] font-bold uppercase tracking-wider">STATUS</span>
                        <span>{entities.status.join(', ')}</span>
                      </span>
                    )}
                  </div>
                )}

                {/* Expanded Accordion Details */}
                {isExpanded && (
                  <div
                    className="mt-3 space-y-2.5 border-t border-[#1e2638] pt-3 text-xs"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {/* Full Transcription Container */}
                    <div className="rounded-sm border border-[#1e2638] border-l-2 border-l-indigo-400/70 bg-[#090d16] p-3.5">
                      <div className="mb-1.5 flex items-center justify-between text-[11px]">
                        <span className="text-[10.5px] font-bold uppercase tracking-[0.06em] text-slate-400">
                          Full Transcription
                        </span>
                        <button
                          type="button"
                          onClick={() => copyTranscript(entry.id, entry.transcript)}
                          className="inline-flex min-h-[36px] sm:min-h-0 items-center gap-1 px-2.5 py-1.5 sm:px-1.5 sm:py-0.5 text-[11px] font-semibold text-slate-400 hover:text-slate-200 transition-colors cursor-pointer"
                          title="Copy transcript text"
                        >
                          {copiedId === entry.id ? (
                            <>
                              <CheckIcon className="h-3.5 w-3.5 text-emerald-400" />
                              <span className="text-emerald-400 font-semibold">Copied</span>
                            </>
                          ) : (
                            <>
                              <CopyIcon className="h-3.5 w-3.5" />
                              <span>Copy transcript</span>
                            </>
                          )}
                        </button>
                      </div>
                      <div
                        className={
                          isVadRejected
                            ? 'font-mono text-xs italic text-zinc-500 whitespace-pre-wrap select-text'
                            : 'font-transcript text-[16px] sm:text-[15.5px] leading-[1.65] tracking-[0.005em] text-white antialiased whitespace-pre-wrap select-text'
                        }
                      >
                        {highlight(entry.transcript, filters.keyword)}
                      </div>
                    </div>

                    {/* Detailed NER Matrix (if any entities present) */}
                    {hasAnyEntities && (
                      <div className="rounded-sm border border-[#1e2638] bg-[#0c101b] p-3 space-y-2">
                        <div className="text-[10.5px] font-bold uppercase tracking-[0.06em] text-slate-400">
                          Extracted Named Entities (NER)
                        </div>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                          {/* Units */}
                          <div className="rounded-sm border border-sky-500/25 bg-sky-950/25 p-2">
                            <div className="text-[10px] font-bold text-sky-400 uppercase tracking-wider mb-1">
                              Units Mentioned ({entities.units?.length ?? 0})
                            </div>
                            {entities.units && entities.units.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {entities.units.map((u, i) => (
                                  <button
                                    key={i}
                                    type="button"
                                    onClick={() => setFilters((prev) => ({ ...prev, keyword: u }))}
                                    className="rounded-sm bg-sky-500/20 px-2 py-1 sm:px-1.5 sm:py-0.5 font-mono text-[11px] font-semibold text-sky-200 hover:bg-sky-500/40 transition-colors cursor-pointer"
                                    title={`Click to search for "${u}"`}
                                  >
                                    {u}
                                  </button>
                                ))}
                              </div>
                            ) : (
                              <span className="text-[11px] text-slate-500 italic">None detected</span>
                            )}
                          </div>

                          {/* Locations */}
                          <div className="rounded-sm border border-emerald-500/25 bg-emerald-950/25 p-2">
                            <div className="text-[10px] font-bold text-emerald-400 uppercase tracking-wider mb-1">
                              Locations &amp; Addresses ({entities.locations?.length ?? 0})
                            </div>
                            {entities.locations && entities.locations.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {entities.locations.map((loc, i) => (
                                  <button
                                    key={i}
                                    type="button"
                                    onClick={() => setFilters((prev) => ({ ...prev, keyword: loc }))}
                                    className="rounded-sm bg-emerald-500/20 px-2 py-1 sm:px-1.5 sm:py-0.5 font-mono text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/40 transition-colors cursor-pointer"
                                    title={`Click to search for "${loc}"`}
                                  >
                                    {loc}
                                  </button>
                                ))}
                              </div>
                            ) : (
                              <span className="text-[11px] text-slate-500 italic">None detected</span>
                            )}
                          </div>

                          {/* Call Types */}
                          <div className="rounded-sm border border-amber-500/25 bg-amber-950/25 p-2">
                            <div className="text-[10px] font-bold text-amber-400 uppercase tracking-wider mb-1">
                              Incident / Call Types ({entities.call_types?.length ?? 0})
                            </div>
                            {entities.call_types && entities.call_types.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {entities.call_types.map((ct, i) => (
                                  <button
                                    key={i}
                                    type="button"
                                    onClick={() => setFilters((prev) => ({ ...prev, keyword: ct }))}
                                    className="rounded-sm bg-amber-500/20 px-2 py-1 sm:px-1.5 sm:py-0.5 font-mono text-[11px] font-semibold text-amber-200 hover:bg-amber-500/40 transition-colors cursor-pointer"
                                    title={`Click to search for "${ct}"`}
                                  >
                                    {ct}
                                  </button>
                                ))}
                              </div>
                            ) : (
                              <span className="text-[11px] text-slate-500 italic">None detected</span>
                            )}
                          </div>

                          {/* Status */}
                          <div className="rounded-sm border border-purple-500/25 bg-purple-950/25 p-2">
                            <div className="text-[10px] font-bold text-purple-400 uppercase tracking-wider mb-1">
                              Operational Status ({entities.status?.length ?? 0})
                            </div>
                            {entities.status && entities.status.length > 0 ? (
                              <div className="flex flex-wrap gap-1">
                                {entities.status.map((st, i) => (
                                  <span
                                    key={i}
                                    className="rounded-sm bg-purple-500/20 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-purple-200"
                                  >
                                    {st}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="text-[11px] text-slate-500 italic">None detected</span>
                            )}
                          </div>
                        </div>
                      </div>
                    )}

                    {/* Technical Telemetry Strip */}
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-[#1e2638] bg-[#090d16] px-3 py-2 text-[11px] text-slate-400">
                      <div className="flex flex-wrap items-center gap-3">
                        <span>
                          TX ID: <strong className="font-mono font-bold text-slate-100">#{entry.id}</strong>
                        </span>
                        {entry.confidence !== undefined && entry.confidence !== null && (
                          <span>
                            Whisper ASR Confidence:{' '}
                            <strong className={`font-mono font-bold ${confidenceTextTone(entry.confidence)}`}>
                              {(entry.confidence * 100).toFixed(1)}%
                            </strong>
                          </span>
                        )}
                        {entry.file_size ? (
                          <span>
                            File Size:{' '}
                            <strong className="font-mono font-semibold text-slate-200">
                              {formatBytes(entry.file_size)}
                            </strong>
                          </span>
                        ) : null}
                        {entry.audio_path && (
                          <span className="truncate max-w-[220px]" title={entry.audio_path}>
                            Audio File:{' '}
                            <span className="font-mono font-medium text-sky-300/90">
                              {entry.audio_path.split('/').pop()}
                            </span>
                          </span>
                        )}
                      </div>

                      <div className="font-mono text-[11px] text-slate-400">
                        {entry.timestamp ? new Date(entry.timestamp).toISOString() : ''}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}
