export interface LogClassificationSummary {
  span_id: number
  seq_label: string | null
  seq_score: number | null
  suppressed_by_noise: boolean
  entities: Record<string, string[]>
}

/** Transcription log row from GET /api/logs (see app/routes/logs.py). */
export interface LogListEntry {
  id: number
  timestamp: string
  filename: string
  talkgroup: string
  transcript: string
  duration: number
  file_size: number
  confidence: number
  audio_path: string
  log_date: string | null
  created_at: string | null
  is_reviewed: boolean
  corrected_transcript: string | null
  classification?: LogClassificationSummary | null
  radio_id?: string | null
  radio_alias?: string | null
  system_name?: string | null
  tgid?: string | null
  frequency?: string | null
  extra_metadata?: Record<string, unknown>
}

export interface LogsListResponse {
  logs: LogListEntry[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export type LogsSortOrder = 'asc' | 'desc'

export type LogsSortBy =
  | 'timestamp'
  | 'talkgroup'
  | 'filename'
  | 'transcript'
  | 'reviewed_transcript'
  | 'duration'
  | 'file_size'
  | 'confidence'
  | 'timestamp_desc'
  | 'timestamp_asc'

export interface ReprocessRequest {
  ids: number[]
  refresh_ner: boolean
  skip_reviewed: boolean
}

export interface ReprocessEnqueueResponse {
  queued: number
  queued_ids: number[]
  already_queued: number
  skipped_no_audio: number
  skipped_reviewed: number
  skipped_missing: number
}

export interface ReprocessJobSummary {
  id: number
  log_entry_id: number
  filename: string | null
  talkgroup: string | null
  status: string
  refresh_ner: boolean
  error: string | null
  created_at: string | null
  started_at: string | null
  completed_at: string | null
}

export interface ReprocessStatusResponse {
  queued: number
  running: number
  completed_recent: number
  failed_recent: number
  live_queue_count: number
  processor_running: boolean
  processor_paused: boolean
  active_job: ReprocessJobSummary | null
  queued_log_ids: number[]
  recent_failures: ReprocessJobSummary[]
}
