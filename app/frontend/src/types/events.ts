export interface MonitorResponse {
  id: number
  name: string
  enabled: boolean
  talkgroup_ids: string[]
  start_event_labels: string[]
  geo_region?: string | null
  known_units?: string | null
}

export interface MonitorCreate {
  name: string
  talkgroup_ids: string[]
  start_event_labels: string[]
  geo_region?: string | null
  known_units?: string | null
}

export interface MonitorUpdate {
  name?: string
  enabled?: boolean
  talkgroup_ids?: string[]
  start_event_labels?: string[]
  geo_region?: string | null
  known_units?: string | null
}

export interface MonitorDeleteImpactResponse {
  monitor_id: number
  monitor_name: string
  events_count: number
  event_links_count: number
  span_store_count: number
  entity_observations_count: number
  total_dependent_rows: number
}

export interface NerLabelsResponse {
  labels: string[]
  seq_labels?: string[]
}

/** One row from GET /api/events/debug (pipeline NER / LLM debug log). */
export interface PipelineDebugEntry {
  ts?: number
  llm_model?: string
  monitor_id?: number
  log_entry_id?: number
  action?: string
  event_id?: string
  duration_ms?: number
  transcript?: string
  /** Often a JSON string from the pipeline */
  entities?: string
  raw_output?: string
  llm_output?: string
  error?: string
}

export interface EventListItem {
  id: number
  event_id: string
  monitor_id: number
  status: string
  event_type: string | null
  broadcast_type: string | null
  location: string | null
  latitude: number | null
  longitude: number | null
  resolved_address: string | null
  units: string | null
  status_detail: string | null
  original_transcription: string | null
  summary: string | null
  created_at: string | null
  updated_at?: string | null
  incident_at: string | null
  last_span_at?: string | null
  closed_at: string | null
  spans_attached: number
  talkgroup: string
  audio_path?: string | null
}

export interface RateLimitStatus {
  is_rate_limited: boolean
  rate_limiter_enabled?: boolean
  auto_start_events_after_timeout?: boolean
  is_paused_waiting_start?: boolean
  cooldown_until: number | null
  cooldown_until_iso: string | null
  seconds_remaining: number
  reason: string | null
  limit_source: string | null
  model?: string | null
  reset_time_formatted: string | null
}

export interface EventsListResponse {
  items: EventListItem[]
  total: number
  rate_limit?: RateLimitStatus
}

export interface EventDetailHeader {
  event_id: string
  monitor_id: number
  monitor_name: string
  status: string
  event_type: string | null
  broadcast_type: string | null
  location: string | null
  latitude: number | null
  longitude: number | null
  resolved_address: string | null
  units: string | null
  status_detail: string | null
  original_transcription: string | null
  summary: string | null
  created_at: string | null
  updated_at?: string | null
  incident_at: string | null
  last_span_at?: string | null
  closed_at: string | null
}

export interface EventTranscript {
  log_entry_id: number
  timestamp: string | null
  talkgroup: string | null
  transcript: string | null
  entities: Record<string, string[]> | null
  audio_path: string
  has_playback: boolean
  is_trigger: boolean
  llm_reason: string
}

export interface EventDetailResponse {
  event: EventDetailHeader
  transcripts: EventTranscript[]
}

export interface SpanEntityHighlight {
  id: number
  label: string
  raw: string
  canonical: string
  confidence?: number | null
  start_char?: number | null
  end_char?: number | null
}

export interface SpanStoreRow {
  id: number
  monitor_id: number
  talkgroup: string | null
  log_entry_id: number | null
  transcript: string | null
  evt_type: string | null
  units: string | null
  locations: string | null
  addresses: string | null
  status: string | null
  time_mentions: string | null
  seq_label?: string | null
  seq_score?: number | null
  suppressed_by_noise?: boolean
  created_at: string | null
  attached_event_ids: string[]
  observations?: SpanEntityHighlight[]
  radio_id?: string | null
  radio_alias?: string | null
  system_name?: string | null
  tgid?: string | null
}

export interface SpanStoreListResponse {
  items: SpanStoreRow[]
  total: number
}

export interface EntityObservationItem {
  id: number
  span_store_id: number
  monitor_id: number
  talkgroup: string | null
  log_entry_id: number | null
  ts: string | null
  label: string
  canonical: string
  raw: string
  confidence?: number | null
  start_char?: number | null
  end_char?: number | null
  seq_label?: string | null
  seq_score?: number | null
}

export interface EntityObservationListResponse {
  items: EntityObservationItem[]
  total: number
}

export interface EntityCsvExportRequest {
  labels: string[]
  ids?: number[]
  deduplicate: boolean
  include_counts: boolean
  include_context: boolean
  monitor_id?: number
  talkgroup?: string
  log_entry_id?: number
  span_store_id?: number
  seq_label?: string
  hide_noise?: boolean
  max_confidence?: number
  q?: string
  date_from?: string
  date_to?: string
  limit?: number
}
