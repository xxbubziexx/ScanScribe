import { request } from './api'
import { ApiError } from '../types/api'
import type {
  EntityCsvExportRequest,
  EntityObservationListResponse,
  EventDetailResponse,
  EventsListResponse,
  MonitorCreate,
  MonitorDeleteImpactResponse,
  MonitorResponse,
  MonitorUpdate,
  NerLabelsResponse,
  PipelineDebugEntry,
  RateLimitStatus,
  SpanStoreListResponse,
} from '../types/events'

const BASE = import.meta.env.VITE_API_BASE ?? ''
/** Events pipeline API prefix — always root-absolute so fetch never resolves under /app/events/… */
const EVENTS_API = '/api/events'

function getToken(): string | null {
  return localStorage.getItem('access_token')
}

const jsonHeaders = { 'Content-Type': 'application/json' }

export const eventsApi = {
  getGlobalRules: () => request<{ global_rules: string }>(`${EVENTS_API}/global-rules`),

  saveGlobalRules: (rules: string) =>
    request<{ ok: boolean; global_rules: string }>(`${EVENTS_API}/global-rules`, {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify({ global_rules: rules }),
    }),

  todayUnits: () => request<{units: string[]}>(`${EVENTS_API}/units/today`),
  monitors: () => request<MonitorResponse[]>(`${EVENTS_API}/monitors`),

  nerLabels: () => request<NerLabelsResponse>(`${EVENTS_API}/ner-labels`),

  createMonitor: (body: MonitorCreate) =>
    request<MonitorResponse>(`${EVENTS_API}/monitors`, {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),

  updateMonitor: (monitorId: number, body: MonitorUpdate) =>
    request<MonitorResponse>(`${EVENTS_API}/monitors/${monitorId}`, {
      method: 'PATCH',
      headers: jsonHeaders,
      body: JSON.stringify(body),
    }),

  deleteMonitor: (monitorId: number) =>
    request<{ ok: boolean }>(`${EVENTS_API}/monitors/${monitorId}`, {
      method: 'DELETE',
    }),

  monitorDeleteImpact: (monitorId: number) =>
    request<MonitorDeleteImpactResponse>(`${EVENTS_API}/monitors/${monitorId}/delete-impact`),

  debugRecent: (limit = 80) =>
    request<PipelineDebugEntry[]>(`${EVENTS_API}/debug?limit=${encodeURIComponent(String(limit))}`),

  clearDebug: () =>
    request<{ ok: boolean; removed: number }>(`${EVENTS_API}/debug`, {
      method: 'DELETE',
    }),

  list: (args: {
    monitorId?: number
    status?: string
    q?: string
    dateFrom?: string
    dateTo?: string
    sortBy?: string
    sortOrder?: 'asc' | 'desc'
    limit?: number
    offset?: number
  }) => {
    const sp = new URLSearchParams()
    if (typeof args.monitorId === 'number') sp.set('monitor_id', String(args.monitorId))
    if (args.status) sp.set('status', args.status)
    if (args.q) sp.set('q', args.q)
    if (args.dateFrom) sp.set('date_from', args.dateFrom)
    if (args.dateTo) sp.set('date_to', args.dateTo)
    if (args.sortBy) sp.set('sort_by', args.sortBy)
    if (args.sortOrder) sp.set('sort_order', args.sortOrder)
    sp.set('limit', String(args.limit ?? 50))
    sp.set('offset', String(args.offset ?? 0))
    return request<EventsListResponse>(`${EVENTS_API}/events?${sp.toString()}`)
  },

  rateLimitStatus: () =>
    request<RateLimitStatus>(`${EVENTS_API}/rate-limit-status`),

  resetRateLimit: () =>
    request<{ ok: boolean; message: string }>(`${EVENTS_API}/rate-limit-status/reset`, {
      method: 'POST',
    }),

  detail: (eventId: string) =>
    request<EventDetailResponse>(`${EVENTS_API}/events/${encodeURIComponent(eventId)}`),

  close: (eventId: string) =>
    request<{ ok: boolean; status: string }>(`${EVENTS_API}/events/${encodeURIComponent(eventId)}/close`, {
      method: 'POST',
    }),

  remove: (eventId: string) =>
    request<{ ok: boolean }>(`${EVENTS_API}/events/${encodeURIComponent(eventId)}`, {
      method: 'DELETE',
    }),

  removeGeocode: (eventId: string) =>
    request<{ ok: boolean; message?: string }>(
      `${EVENTS_API}/events/${encodeURIComponent(eventId)}/remove-geocode`,
      { method: 'POST' },
    ),
  geocode: (eventId: string) =>
    request<{ ok: boolean; latitude?: number; longitude?: number; resolved_address?: string; message?: string }>(
      `${EVENTS_API}/events/${encodeURIComponent(eventId)}/geocode`,
      { method: 'POST' },
    ),

  summarize: (eventId: string) =>
    request<{ ok: boolean; event_id: string; summary: string | null }>(
      `${EVENTS_API}/events/${encodeURIComponent(eventId)}/summarize`,
      { method: 'POST' },
    ),

  setCoordinates: (
    eventId: string,
    body: { latitude: number; longitude: number; resolved_address?: string; reverse_lookup?: boolean },
  ) =>
    request<{ ok: boolean; latitude: number; longitude: number; resolved_address?: string }>(
      `${EVENTS_API}/events/${encodeURIComponent(eventId)}/set-coordinates`,
      {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(body),
      },
    ),

  autocomplete: (query: string, monitorId?: number, limit = 5) => {
    const sp = new URLSearchParams()
    sp.set('query', query)
    if (typeof monitorId === 'number') sp.set('monitor_id', String(monitorId))
    sp.set('limit', String(limit))
    return request<{
      candidates: Array<{
        latitude: number
        longitude: number
        label: string
        display_name: string
        road?: string
        city?: string
        county?: string
      }>
    }>(`${EVENTS_API}/geocoder/autocomplete?${sp.toString()}`)
  },

  reverseGeocode: (latitude: number, longitude: number) =>
    request<{ resolved_address?: string }>(`${EVENTS_API}/geocoder/reverse`, {
      method: 'POST',
      headers: jsonHeaders,
      body: JSON.stringify({ latitude, longitude }),
    }),

  spanStore: (args: {
    monitorId?: number
    talkgroup?: string
    logEntryId?: number
    seqLabel?: string
    hideNoise?: boolean
    entityLabel?: string
    q?: string
    dateFrom?: string
    dateTo?: string
    sortBy?: string
    sortOrder?: 'asc' | 'desc'
    limit?: number
    offset?: number
  }) => {
    const sp = new URLSearchParams()
    if (typeof args.monitorId === 'number') sp.set('monitor_id', String(args.monitorId))
    if (args.talkgroup) sp.set('talkgroup', args.talkgroup)
    if (typeof args.logEntryId === 'number') sp.set('log_entry_id', String(args.logEntryId))
    if (args.seqLabel) sp.set('seq_label', args.seqLabel)
    if (args.hideNoise) sp.set('hide_noise', 'true')
    if (args.entityLabel) sp.set('entity_label', args.entityLabel)
    if (args.q) sp.set('q', args.q)
    if (args.dateFrom) sp.set('date_from', args.dateFrom)
    if (args.dateTo) sp.set('date_to', args.dateTo)
    if (args.sortBy) sp.set('sort_by', args.sortBy)
    if (args.sortOrder) sp.set('sort_order', args.sortOrder)
    sp.set('limit', String(args.limit ?? 50))
    sp.set('offset', String(args.offset ?? 0))
    return request<SpanStoreListResponse>(`${EVENTS_API}/span-store?${sp.toString()}`)
  },

  entities: (args: {
    monitorId?: number
    label?: string
    talkgroup?: string
    logEntryId?: number
    spanStoreId?: number
    seqLabel?: string
    hideNoise?: boolean
    maxConfidence?: number
    q?: string
    dateFrom?: string
    dateTo?: string
    sortBy?: string
    sortOrder?: 'asc' | 'desc'
    limit?: number
    offset?: number
  }) => {
    const sp = new URLSearchParams()
    if (typeof args.monitorId === 'number') sp.set('monitor_id', String(args.monitorId))
    if (args.label) sp.set('label', args.label)
    if (args.talkgroup) sp.set('talkgroup', args.talkgroup)
    if (typeof args.logEntryId === 'number') sp.set('log_entry_id', String(args.logEntryId))
    if (typeof args.spanStoreId === 'number') sp.set('span_store_id', String(args.spanStoreId))
    if (args.seqLabel) sp.set('seq_label', args.seqLabel)
    if (args.hideNoise) sp.set('hide_noise', 'true')
    if (typeof args.maxConfidence === 'number') sp.set('max_confidence', String(args.maxConfidence))
    if (args.q) sp.set('q', args.q)
    if (args.dateFrom) sp.set('date_from', args.dateFrom)
    if (args.dateTo) sp.set('date_to', args.dateTo)
    if (args.sortBy) sp.set('sort_by', args.sortBy)
    if (args.sortOrder) sp.set('sort_order', args.sortOrder)
    sp.set('limit', String(args.limit ?? 50))
    sp.set('offset', String(args.offset ?? 0))
    return request<EntityObservationListResponse>(`${EVENTS_API}/entities?${sp.toString()}`)
  },
}

export async function downloadEventsExportHeaders(args: {
  monitorId?: number
  status?: string
  dateFrom?: string
  dateTo?: string
  limit?: number
}): Promise<void> {
  const sp = new URLSearchParams()
  if (typeof args.monitorId === 'number') sp.set('monitor_id', String(args.monitorId))
  if (args.status) sp.set('status', args.status)
  if (args.dateFrom) sp.set('date_from', args.dateFrom)
  if (args.dateTo) sp.set('date_to', args.dateTo)
  sp.set('limit', String(args.limit ?? 10000))
  const token = getToken()
  const res = await fetch(`${BASE}${EVENTS_API}/events/export-headers?${sp.toString()}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body: unknown = await res.json()
      if (body && typeof body === 'object' && 'detail' in body) {
        const d = (body as { detail: unknown }).detail
        detail = typeof d === 'string' ? d : String(d)
      }
    } catch {
      // ignore parse errors
    }
    if (res.status === 401) {
      localStorage.removeItem('access_token')
      localStorage.removeItem('username')
    }
    throw new ApiError(detail, res.status)
  }

  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `scanscribe_events_headers_${new Date().toISOString().slice(0, 10)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

export async function downloadEntitiesCsv(
  payload: EntityCsvExportRequest,
): Promise<{ rowCount: number }> {
  const token = getToken()
  const res = await fetch(`${BASE}${EVENTS_API}/entities/export-csv`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(payload),
  })
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body: unknown = await res.json()
      if (body && typeof body === 'object' && 'detail' in body) {
        const d = (body as { detail: unknown }).detail
        detail = typeof d === 'string' ? d : String(d)
      }
    } catch {
      // ignore parse errors
    }
    if (res.status === 401) {
      localStorage.removeItem('access_token')
      localStorage.removeItem('username')
    }
    throw new ApiError(detail, res.status)
  }

  const rowCount = Number(res.headers.get('X-Row-Count') ?? 0) || 0
  const disp = res.headers.get('Content-Disposition') ?? ''
  const match = /filename=([^;]+)/i.exec(disp)
  const filename = match
    ? match[1].replace(/["']/g, '').trim()
    : `scanscribe_ner_${new Date().toISOString().slice(0, 10)}.csv`

  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
  return { rowCount }
}
