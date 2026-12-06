import { request } from '@/lib/api'
import { ApiError } from '@/types/api'

const BASE = import.meta.env.VITE_API_BASE ?? ''

function getToken(): string | null {
  return localStorage.getItem('access_token')
}

export interface ConfigPayload {
  content: string
}

export interface AudioStorageStats {
  total_files: number
  total_size_bytes: number
  total_size_mb: number
  total_size_gb: number
  file_types: Record<string, { count: number; size: number }>
  directory: string
}

export interface AudioPurgeResult {
  success: boolean
  deleted_files: number
  deleted_size_mb: number
  database_updated: number
  errors: string[]
}

export interface FieldPolicy {
  store: boolean
  show_in_ui: boolean
  export_csv: boolean
  send_to_llm: boolean
}

export type MetadataSourceKind = 'pros' | 'tags' | 'filename'
export type MetadataMatchMode = 'has_pros' | 'filename_regex' | 'always'

export interface MetadataProfile {
  id: string
  name: string
  enabled: boolean
  builtin: boolean
  match_mode: MetadataMatchMode
  match_pattern: string
  sources: MetadataSourceKind[]
  filename_template: string
  tag_mappings: Record<string, string>
  talkgroup_template: string
}

export interface FileMetadataConfig {
  version: number
  profiles: MetadataProfile[]
  fields: Record<string, FieldPolicy>
}

export interface MetadataFieldCatalogItem {
  key: string
  label: string
  description: string
  core: boolean
  pros_key: string | null
  placeholder: string
  proscan_specs: string[]
}

export interface PlaceholderTokenInfo {
  token: string
  field: string
  label: string
  description: string
}

export interface MetadataConfigResponse {
  config: FileMetadataConfig
  field_catalog: MetadataFieldCatalogItem[]
  placeholder_tokens: PlaceholderTokenInfo[]
  proscan_tokens: PlaceholderTokenInfo[]
}

export interface MetadataUiPolicyResponse {
  fields: Record<string, FieldPolicy>
}

export interface MetadataDbPreview {
  talkgroup: string
  radio_id: string | null
  radio_alias: string | null
  system_name: string | null
  tgid: string | null
  frequency: string | null
  extra_metadata: Record<string, unknown>
}

export interface MetadataTestResponse {
  filename: string
  matched_profile_id: string | null
  matched_profile_name: string | null
  raw_sources: Record<string, Record<string, unknown>>
  resolved_fields: Record<string, string>
  db_preview: MetadataDbPreview
}

export const settingsApi = {
  getConfig: () => request<ConfigPayload>('/api/settings/config'),

  saveConfig: (content: string, restart = false) =>
    request<{ message: string; restarting?: boolean }>(
      `/api/settings/config${restart ? '?restart=true' : ''}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content }),
      },
    ),

  restart: () => request<{ message: string }>('/api/settings/restart', { method: 'POST' }),

  audioStorageStats: () => request<AudioStorageStats>('/api/settings/audio-storage/stats'),

  purgeAudio: () =>
    request<AudioPurgeResult>('/api/settings/audio-storage/purge', { method: 'POST' }),

  getMetadataConfig: () => request<MetadataConfigResponse>('/api/settings/metadata'),

  getMetadataUiPolicy: () => request<MetadataUiPolicyResponse>('/api/settings/metadata/ui-policy'),

  saveMetadataConfig: (config: FileMetadataConfig) =>
    request<MetadataConfigResponse>('/api/settings/metadata', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(config),
    }),

  resetMetadataConfig: () =>
    request<MetadataConfigResponse>('/api/settings/metadata/reset', { method: 'POST' }),

  testMetadataConfig: async (args: {
    file?: File | null
    filename?: string
    config?: FileMetadataConfig
  }): Promise<MetadataTestResponse> => {
    const fd = new FormData()
    if (args.filename) fd.append('filename', args.filename)
    if (args.config) fd.append('config_json', JSON.stringify(args.config))
    if (args.file) fd.append('file', args.file)

    const token = getToken()
    const res = await fetch(`${BASE}/api/settings/metadata/test`, {
      method: 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: fd,
    })
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText}`
      try {
        const body: unknown = await res.json()
        if (body && typeof body === 'object' && 'detail' in body) {
          const d = (body as { detail: unknown }).detail
          detail = typeof d === 'string' ? d : JSON.stringify(d)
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
    return (await res.json()) as MetadataTestResponse
  },
}

/** ZIP download — uses fetch so we can read the binary body with Bearer auth. */
export async function downloadAudioZip(): Promise<void> {
  const token = getToken()
  const res = await fetch(`${BASE}/api/settings/audio-storage/download-zip`, {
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
      // ignore
    }
    if (res.status === 401) {
      localStorage.removeItem('access_token')
      localStorage.removeItem('username')
    }
    throw new ApiError(detail, res.status)
  }
  const blob = await res.blob()
  const disposition = res.headers.get('Content-Disposition')
  let filename = 'scanscribe_audio.zip'
  if (disposition?.includes('filename=')) {
    filename = disposition.split('filename=')[1].replace(/"/g, '').trim()
  }
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
