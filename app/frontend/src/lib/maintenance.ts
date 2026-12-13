import { request } from '@/lib/api'

export interface RetentionConfig {
  retention_days: number
  cleanup_hour: number | null
  save_audio_for_playback?: boolean
  sanitize_audio_filenames?: boolean
}

export interface StoragePolicyUpdate {
  save_audio_for_playback: boolean
  sanitize_audio_filenames: boolean
  retention_days: number
  cleanup_hour: number
}

export interface DatabaseStatsResponse {
  total_entries: number | null
  oldest_date: string | null
  newest_date: string | null
  days_of_data: number
}

export interface PurgeOldDataResult {
  message: string
  deleted_count: number
  audio_files_deleted: number
  cutoff_date?: string | null
  dry_run?: boolean
  log_entries?: number
  span_store?: number
  entity_observations?: number
  event_links?: number
  events?: number
  events_skipped_open?: number
  hour_summaries?: number
  pipeline_debug_logs?: number
  audio_bytes_freed?: number
  audio_files_missing?: number
  audio_files_failed?: number
  orphan_files_deleted?: number
  orphan_bytes_freed?: number
  empty_dirs_removed?: number
  vacuumed?: boolean
}

export type DatabaseOptimizeMode = 'optimize' | 'checkpoint' | 'vacuum'

export interface DatabaseOptimizeResult {
  mode: DatabaseOptimizeMode
  message: string
  db_bytes_before: number
  db_bytes_after: number
  wal_bytes_before: number
  wal_bytes_after: number
  bytes_reclaimed: number
  checkpointed: boolean
  vacuumed: boolean
}

export interface StorageHealthStats {
  db_bytes: number
  wal_bytes: number
  shm_bytes: number
  total_sqlite_bytes: number
  journal_mode: string
  page_size: number
  page_count: number
  freelist_count: number
  reclaimable_bytes: number
  audio_files_count: number
  audio_bytes: number
  audio_layout: string
  retention_days: number
}

export interface TableInventoryItem {
  key: string
  label: string
  route: string
  row_count: number
  secondary_label: string | null
  secondary_value: string | null
  oldest: string | null
  newest: string | null
}

export interface EntityLabelStat {
  label: string
  total_count: number
  unique_raw_count: number
  pct_of_total: number
}

export interface NerOverviewStats {
  pipeline_enabled: boolean
  ner_only: boolean
  ner_loaded: boolean
  ner_model_path: string
  ner_model_type?: string
  ner_is_multitask?: boolean
  ner_device?: string
  covered_logs: number
  total_logs: number
  coverage_pct: number
  total_spans: number
  total_observations: number
  labels: EntityLabelStat[]
}

export interface DailyVolumePoint {
  date: string
  count: number
}

export interface TalkgroupVolumeItem {
  talkgroup: string
  count: number
  duration_seconds: number
}

export interface DatabaseOverviewResponse {
  generated_at: string
  storage: StorageHealthStats
  tables: TableInventoryItem[]
  ner: NerOverviewStats
  daily_volume: DailyVolumePoint[]
  top_talkgroups_24h: TalkgroupVolumeItem[]
  logs_last_24h: number
  total_audio_duration_seconds: number
}

export const maintenanceApi = {
  retentionConfig: () => request<RetentionConfig>('/api/maintenance/retention-config'),

  updateRetentionConfig: (payload: StoragePolicyUpdate) =>
    request<RetentionConfig>('/api/maintenance/retention-config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  stats: () => request<DatabaseStatsResponse>('/api/maintenance/stats'),

  overview: () => request<DatabaseOverviewResponse>('/api/maintenance/overview'),

  optimizeDatabase: (mode: DatabaseOptimizeMode = 'optimize') =>
    request<DatabaseOptimizeResult>('/api/maintenance/optimize-db', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    }),

  purgeOldData: (
    retentionDays: number,
    options?: { dryRun?: boolean; vacuum?: boolean },
  ) =>
    request<PurgeOldDataResult>('/api/maintenance/purge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        retention_days: retentionDays,
        dry_run: options?.dryRun ?? false,
        vacuum: options?.vacuum ?? false,
      }),
    }),
}
