import { request } from '@/lib/api'
import { streamTrackedDownload, triggerBlobDownload } from '@/lib/exportTracker'
import { ApiError } from '@/types/api'
import type {
  LogsListResponse,
  ReprocessEnqueueResponse,
  ReprocessRequest,
  ReprocessStatusResponse,
} from '@/types/logs'

const BASE = import.meta.env.VITE_API_BASE ?? ''

function getToken(): string | null {
  return localStorage.getItem('access_token')
}

function appendTalkgroupParams(
  sp: URLSearchParams,
  talkgroups?: string[],
  talkgroup?: string
): void {
  const list = talkgroups
    ? talkgroups
    : talkgroup?.trim()
      ? [talkgroup.trim()]
      : []
  for (const tg of list) {
    const trimmed = tg.trim()
    if (trimmed) sp.append('talkgroup', trimmed)
  }
}

function buildListParams(args: {
  page: number
  pageSize: number
  search: string
  talkgroup?: string
  talkgroups?: string[]
  radioId?: string
  systemName?: string
  dateFrom: string
  dateTo: string
  sortBy: string
  sortOrder?: 'asc' | 'desc'
  is_reviewed?: boolean
}): URLSearchParams {
  const sp = new URLSearchParams()
  sp.set('page', String(args.page))
  sp.set('page_size', String(args.pageSize))
  if (args.search.trim()) sp.set('search', args.search.trim())
  appendTalkgroupParams(sp, args.talkgroups, args.talkgroup)
  if (args.radioId?.trim()) sp.set('radio_id', args.radioId.trim())
  if (args.systemName?.trim()) sp.set('system_name', args.systemName.trim())
  if (args.dateFrom) sp.set('date_from', args.dateFrom)
  if (args.dateTo) sp.set('date_to', args.dateTo)
  if (args.is_reviewed !== undefined) sp.set('is_reviewed', String(args.is_reviewed))
  sp.set('sort_by', args.sortBy)
  if (args.sortOrder) sp.set('sort_order', args.sortOrder)
  return sp
}

export const logsApi = {
  list: (sp: URLSearchParams) => request<LogsListResponse>(`/api/logs?${sp.toString()}`),

  /** Distinct talkgroups from log entries; optional date range or `today` scoping. */
  talkgroups: (args?: { today?: boolean; dateFrom?: string; dateTo?: string }) => {
    const sp = new URLSearchParams()
    if (args?.dateFrom) sp.set('date_from', args.dateFrom)
    if (args?.dateTo) sp.set('date_to', args.dateTo)
    if (!args?.dateFrom && !args?.dateTo && args?.today) sp.set('today', 'true')
    const q = sp.toString()
    return request<{ talkgroups: string[] }>(`/api/logs/talkgroups${q ? `?${q}` : ''}`)
  },

  activeDates: () => request<{ dates: string[] }>('/api/logs/active-dates'),

  delete: (id: number) =>
    request<{ success: boolean; message: string }>(`/api/logs/${id}`, { method: 'DELETE' }),

  bulkDelete: (ids: number[]) =>
    request<{ success: boolean; deleted: number }>('/api/logs/bulk-delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids }),
    }),

  unreview: (id: number) => request(`/api/logs/${id}/unreview`, { method: 'PATCH' }),
  clearReviewed: () =>
    request<{ success: boolean; count: number; message: string }>('/api/logs/reviewed', {
      method: 'DELETE',
    }),
  review: (id: number, corrected_transcript: string) =>
    request<{ success: boolean; log_id: number; is_reviewed: boolean; corrected_transcript: string }>(
      `/api/logs/${id}`,
      { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ corrected_transcript }) }
    ),

  reprocess: (payload: ReprocessRequest) =>
    request<ReprocessEnqueueResponse>('/api/logs/reprocess', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  reprocessStatus: () => request<ReprocessStatusResponse>('/api/logs/reprocess/status'),

  cancelReprocess: (logIds?: number[]) =>
    request<{ cancelled: number }>('/api/logs/reprocess/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(logIds && logIds.length > 0 ? { log_ids: logIds } : {}),
    }),
}

/** Stream CSV export with current filter params (no pagination). */
export async function downloadLogsExport(args: {
  search: string
  talkgroup?: string
  talkgroups?: string[]
  radioId?: string
  systemName?: string
  dateFrom: string
  dateTo: string
  is_reviewed?: boolean
}): Promise<void> {
  const sp = new URLSearchParams()
  if (args.search.trim()) sp.set('search', args.search.trim())
  appendTalkgroupParams(sp, args.talkgroups, args.talkgroup)
  if (args.radioId?.trim()) sp.set('radio_id', args.radioId.trim())
  if (args.systemName?.trim()) sp.set('system_name', args.systemName.trim())
  if (args.dateFrom) sp.set('date_from', args.dateFrom)
  if (args.dateTo) sp.set('date_to', args.dateTo)
  if (args.is_reviewed !== undefined) sp.set('is_reviewed', String(args.is_reviewed))
  const token = getToken()
  await streamTrackedDownload({
    url: `${BASE}/api/logs/export?${sp.toString()}`,
    init: {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    },
    label: 'Transmissions CSV',
    format: 'CSV',
    fallbackFilename: 'scanscribe_logs.csv',
    mimeType: 'text/csv; charset=utf-8',
    buildSummary: (res) => {
      const count = Number(res.headers.get('X-Export-Count') ?? '')
      if (Number.isFinite(count) && count >= 0) {
        return `${count.toLocaleString()} row${count === 1 ? '' : 's'}`
      }
      return null
    },
  })
}

/** Download selected log entries as a ZIP containing audio/ files and metadata.csv. */
export async function downloadBulkAudioZip(
  ids: number[],
): Promise<{ exportCount: number; audioCount: number }> {
  const token = getToken()
  const { res } = await streamTrackedDownload({
    url: `${BASE}/api/logs/bulk-download`,
    init: {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ ids }),
    },
    label: `Bulk Audio ZIP (${ids.length})`,
    format: 'ZIP',
    fallbackFilename: `scanscribe_audio_bulk_${new Date().toISOString().slice(0, 10)}.zip`,
    mimeType: 'application/zip',
    initialSummary: `${ids.length.toLocaleString()} selected`,
    buildSummary: (response) => {
      const exp = Number(response.headers.get('X-Export-Count') ?? ids.length) || ids.length
      const aud = Number(response.headers.get('X-Audio-Count') ?? 0) || 0
      return `${exp.toLocaleString()} log${exp === 1 ? '' : 's'}, ${aud.toLocaleString()} audio`
    },
  })
  const exportCount = Number(res.headers.get('X-Export-Count') ?? ids.length) || ids.length
  const audioCount = Number(res.headers.get('X-Audio-Count') ?? 0) || 0
  return { exportCount, audioCount }
}

export async function downloadDatasetExport(): Promise<void> {
  const token = getToken()
  await streamTrackedDownload({
    url: `${BASE}/api/logs/export-dataset`,
    init: {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    },
    label: 'Whisper Dataset ZIP',
    format: 'ZIP',
    fallbackFilename: `whisper_dataset_${new Date().toISOString().split('T')[0]}.zip`,
    mimeType: 'application/zip',
    buildSummary: (res) => {
      const count = Number(res.headers.get('X-Export-Count') ?? '')
      if (Number.isFinite(count) && count >= 0) {
        return `${count.toLocaleString()} clip${count === 1 ? '' : 's'}`
      }
      return null
    },
  })
}

export async function downloadAudioFile(audioPath: string, filename?: string): Promise<void> {
  const token = getToken()
  const url = `/${audioPath}`
  const res = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!res.ok) {
    throw new ApiError(`Failed to download audio file (${res.status})`, res.status)
  }
  const blob = await res.blob()
  const finalFilename = filename || audioPath.split('/').pop() || 'audio.mp3'
  triggerBlobDownload(blob, finalFilename)
}

export { buildListParams }
