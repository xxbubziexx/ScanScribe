import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '@/context/ToastContext'
import { StorageSettingsPanel } from '@/pages/Settings/StorageSettingsPanel'
import { maintenanceApi } from '@/lib/maintenance'
import { settingsApi } from '@/lib/settings'

vi.mock('@/lib/settings', () => ({
  settingsApi: {
    audioStorageStats: vi.fn(),
    purgeAudio: vi.fn(),
  },
  downloadAudioZip: vi.fn(),
}))

vi.mock('@/lib/maintenance', () => ({
  maintenanceApi: {
    retentionConfig: vi.fn(),
    updateRetentionConfig: vi.fn(),
    stats: vi.fn(),
    overview: vi.fn(),
    optimizeDatabase: vi.fn(),
    purgeOldData: vi.fn(),
  },
}))

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>{ui}</ToastProvider>
    </QueryClientProvider>,
  )
}

describe('StorageSettingsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.removeItem('scanscribe.storage.advancedMode')

    vi.mocked(settingsApi.audioStorageStats).mockResolvedValue({
      total_files: 1200,
      total_size_bytes: 512 * 1024 * 1024,
      total_size_mb: 512,
      total_size_gb: 0.5,
      file_types: { '.wav': { count: 1200, size: 512 * 1024 * 1024 } },
      directory: 'audio_storage',
    })

    vi.mocked(maintenanceApi.retentionConfig).mockResolvedValue({
      retention_days: 30,
      cleanup_hour: 3,
      save_audio_for_playback: true,
      sanitize_audio_filenames: true,
    })

    vi.mocked(maintenanceApi.stats).mockResolvedValue({
      total_entries: 1500,
      oldest_date: '2026-09-12',
      newest_date: '2026-12-12',
      days_of_data: 92,
    })

    vi.mocked(maintenanceApi.overview).mockResolvedValue({
      generated_at: '2026-12-12T21:00:00Z',
      storage: {
        db_bytes: 261 * 1024 * 1024,
        wal_bytes: 18 * 1024 * 1024,
        shm_bytes: 32 * 1024,
        total_sqlite_bytes: 279 * 1024 * 1024,
        journal_mode: 'wal',
        page_size: 4096,
        page_count: 66816,
        freelist_count: 10240,
        reclaimable_bytes: 40 * 1024 * 1024,
        audio_files_count: 1200,
        audio_bytes: 512 * 1024 * 1024,
        audio_layout: 'sharded',
        retention_days: 30,
      },
      tables: [],
      ner: {
        pipeline_enabled: true,
        ner_only: false,
        ner_loaded: true,
        ner_model_path: './models/ner',
        covered_logs: 1000,
        total_logs: 1500,
        coverage_pct: 66.7,
        total_spans: 1000,
        total_observations: 2000,
        labels: [],
      },
      daily_volume: [],
      top_talkgroups_24h: [],
      logs_last_24h: 120,
      total_audio_duration_seconds: 5400,
    })
  })

  it('defaults to Simple mode and switches cleanly to Advanced mode', async () => {
    wrap(<StorageSettingsPanel isAdmin />)

    expect(await screen.findByText('Storage Overview')).toBeInTheDocument()
    expect(screen.getByText('Automatic Cleanup')).toBeInTheDocument()
    expect(screen.getByText('Clean Up Old Data Now')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Optimize Database' })).toBeInTheDocument()
    expect(screen.queryByText('SQLite database & WAL health')).not.toBeInTheDocument()

    fireEvent.click(screen.getByLabelText(/advanced mode/i))

    expect(await screen.findByText('SQLite database & WAL health')).toBeInTheDocument()
    expect(screen.getByText('Audio storage management')).toBeInTheDocument()
    expect(screen.getByText('Scheduled retention & audio policy')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /checkpoint wal/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /compact db/i })).toBeInTheDocument()
  })

  it('runs Preview Cleanup (dry_run=true) before Delete Permanently (dry_run=false, vacuum=true)', async () => {
    vi.mocked(maintenanceApi.purgeOldData)
      .mockResolvedValueOnce({
        message: 'Would purge 400 transmissions',
        deleted_count: 420,
        audio_files_deleted: 350,
        cutoff_date: '2026-11-12',
        dry_run: true,
        log_entries: 400,
        span_store: 380,
        entity_observations: 710,
        event_links: 200,
        events: 45,
        events_skipped_open: 2,
        hour_summaries: 120,
        pipeline_debug_logs: 90,
        audio_bytes_freed: 120 * 1024 * 1024,
        audio_files_failed: 0,
        orphan_files_deleted: 5,
        empty_dirs_removed: 8,
        vacuumed: false,
      })
      .mockResolvedValueOnce({
        message: 'Purged 400 transmissions',
        deleted_count: 420,
        audio_files_deleted: 350,
        cutoff_date: '2026-11-12',
        dry_run: false,
        log_entries: 400,
        vacuumed: true,
      })

    wrap(<StorageSettingsPanel isAdmin />)

    const previewBtn = await screen.findByRole('button', { name: 'Preview Cleanup' })
    fireEvent.click(previewBtn)

    await waitFor(() => {
      expect(maintenanceApi.purgeOldData).toHaveBeenCalledWith(30, {
        dryRun: true,
        vacuum: true,
      })
    })

    expect(await screen.findByText(/nothing deleted yet/i)).toBeInTheDocument()
    expect(screen.getByText(/2 open preserved/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Delete Permanently' }))

    await waitFor(() => {
      expect(maintenanceApi.purgeOldData).toHaveBeenLastCalledWith(30, {
        dryRun: false,
        vacuum: true,
      })
    })
  })

  it('triggers Optimize Database and saves retention policy via PUT', async () => {
    vi.mocked(maintenanceApi.optimizeDatabase).mockResolvedValue({
      mode: 'optimize',
      message: 'Database optimized — reclaimed 58.0 MB',
      db_bytes_before: 261 * 1024 * 1024,
      db_bytes_after: 221 * 1024 * 1024,
      wal_bytes_before: 18 * 1024 * 1024,
      wal_bytes_after: 0,
      bytes_reclaimed: 58 * 1024 * 1024,
      checkpointed: true,
      vacuumed: true,
    })

    vi.mocked(maintenanceApi.updateRetentionConfig).mockResolvedValue({
      save_audio_for_playback: false,
      sanitize_audio_filenames: false,
      retention_days: 14,
      cleanup_hour: 5,
    })

    wrap(<StorageSettingsPanel isAdmin />)

    const optBtn = await screen.findByRole('button', { name: 'Optimize Database' })
    await waitFor(() => expect(optBtn).not.toBeDisabled())
    fireEvent.click(optBtn)

    await waitFor(() => {
      expect(maintenanceApi.optimizeDatabase).toHaveBeenCalledWith('optimize')
    })

    fireEvent.click(screen.getByLabelText(/save audio recordings/i))
    fireEvent.click(screen.getByLabelText(/sanitize audio filenames/i))
    fireEvent.change(screen.getByLabelText(/keep data for \(days\)/i), {
      target: { value: '14' },
    })
    fireEvent.change(screen.getByLabelText(/daily cleanup time/i), {
      target: { value: '5' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Policy' }))

    await waitFor(() => {
      expect(maintenanceApi.updateRetentionConfig).toHaveBeenCalledWith({
        save_audio_for_playback: false,
        sanitize_audio_filenames: false,
        retention_days: 14,
        cleanup_hour: 5,
      })
    })
  })

  it('opens informational tooltips in both Simple and Advanced modes', async () => {
    wrap(<StorageSettingsPanel isAdmin />)

    const dbTipBtn = await screen.findByRole('button', { name: 'Info: Database Optimization' })
    fireEvent.click(dbTipBtn)
    const simpleTooltip = await screen.findByRole('tooltip')
    expect(simpleTooltip).toHaveTextContent(/SQLite Storage & Optimization/i)

    fireEvent.click(screen.getByLabelText(/advanced mode/i))

    expect(screen.getByLabelText(/sanitize_audio_filenames/i)).toBeInTheDocument()
    const walTipBtn = await screen.findByRole('button', { name: 'Info: WAL buffer' })
    fireEvent.click(walTipBtn)
    const advTooltip = await screen.findByRole('tooltip')
    expect(advTooltip).toHaveTextContent(/WAL Buffer \(scanscribe\.db-wal\)/i)
  })
})
