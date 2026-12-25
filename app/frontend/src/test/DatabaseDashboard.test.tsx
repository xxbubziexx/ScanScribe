import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '@/context/ToastContext'
import { DataExplorerLayout } from '@/pages/DataExplorer/DataExplorerLayout'
import { EntityClassificationPage } from '@/pages/DataExplorer/EntityClassificationPage'
import { DatabasePage } from '@/pages/Database/DatabasePage'
import { EntitiesTable } from '@/pages/DataExplorer/Tables/EntitiesTable'
import { EventsTable } from '@/pages/DataExplorer/Tables/EventsTable'
import { DatasetPage } from '@/pages/DataExplorer/DatasetPage'
import { maintenanceApi } from '@/lib/maintenance'
import { buildListParams, downloadBulkAudioZip, logsApi } from '@/lib/logs'
import { downloadEntitiesCsv, eventsApi } from '@/lib/events'

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 1, username: 'admin', email: 'admin@localhost', is_admin: true, is_active: true },
    loading: false,
  }),
}))

vi.mock('@/lib/maintenance', () => ({
  maintenanceApi: {
    overview: vi.fn(),
  },
}))

vi.mock('@/lib/logs', () => ({
  buildListParams: vi.fn(() => new URLSearchParams('page=1&page_size=50')),
  logsApi: {
    list: vi.fn(),
    talkgroups: vi.fn(),
    activeDates: vi.fn(),
    delete: vi.fn(),
    bulkDelete: vi.fn(),
    unreview: vi.fn(),
    clearReviewed: vi.fn(),
    reprocess: vi.fn(),
    reprocessStatus: vi.fn(),
    cancelReprocess: vi.fn(),
  },
  downloadLogsExport: vi.fn(),
  downloadBulkAudioZip: vi.fn(),
  downloadAudioFile: vi.fn(),
  downloadDatasetExport: vi.fn(),
}))

vi.mock('@/lib/events', () => ({
  eventsApi: {
    monitors: vi.fn(),
    nerLabels: vi.fn(),
    entities: vi.fn(),
    spanStore: vi.fn(),
    list: vi.fn(),
  },
  downloadEntitiesCsv: vi.fn(),
  downloadEventsExportHeaders: vi.fn(),
}))

function wrap(ui: React.ReactElement, initialEntries = ['/data/logs']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <QueryClientProvider client={qc}>
        <ToastProvider>{ui}</ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

describe('Database Workbench Suite', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(logsApi.reprocessStatus).mockResolvedValue({
      queued: 0,
      running: 0,
      completed_recent: 0,
      failed_recent: 0,
      live_queue_count: 0,
      processor_running: true,
      processor_paused: false,
      active_job: null,
      queued_log_ids: [],
      recent_failures: [],
    })
  })

  it('renders DataExplorerLayout sidebar with all 5 tables, live counts, and telemetry without Overview tab', async () => {
    vi.mocked(maintenanceApi.overview).mockResolvedValue({
      generated_at: '2026-11-24T19:00:00Z',
      logs_last_24h: 42,
      total_audio_duration_seconds: 7200,
      storage: {
        db_bytes: 1024 * 1024,
        wal_bytes: 65536,
        shm_bytes: 32768,
        total_sqlite_bytes: 1122304,
        journal_mode: 'wal',
        page_size: 4096,
        page_count: 256,
        freelist_count: 4,
        reclaimable_bytes: 16384,
        audio_files_count: 100,
        audio_bytes: 5 * 1024 * 1024,
        audio_layout: 'sharded',
        retention_days: 30,
      },
      tables: [
        { key: 'logs', label: 'Transmissions', route: '/data/logs', row_count: 150, secondary_label: null, secondary_value: null, oldest: null, newest: null },
        { key: 'spans', label: 'Span Store', route: '/data/spans', row_count: 120, secondary_label: null, secondary_value: null, oldest: null, newest: null },
        { key: 'entities', label: 'NER Entities', route: '/data/entities', row_count: 310, secondary_label: null, secondary_value: null, oldest: null, newest: null },
        { key: 'events', label: 'Events', route: '/data/events', row_count: 18, secondary_label: null, secondary_value: null, oldest: null, newest: null },
        { key: 'dataset', label: 'Fine-Tuning Dataset', route: '/data/dataset', row_count: 12, secondary_label: null, secondary_value: null, oldest: null, newest: null },
        { key: 'monitors', label: 'Monitors', route: '/events/monitors', row_count: 3, secondary_label: null, secondary_value: null, oldest: null, newest: null },
      ],
      ner: {
        pipeline_enabled: true,
        ner_only: true,
        ner_loaded: true,
        ner_model_path: './models/incident_modernbert_multitask',
        ner_model_type: 'modernbert',
        ner_is_multitask: true,
        ner_device: 'cuda',
        covered_logs: 120,
        total_logs: 150,
        coverage_pct: 80.0,
        total_spans: 120,
        total_observations: 310,
        labels: [],
      },
      daily_volume: [],
      top_talkgroups_24h: [],
    })

    wrap(<DataExplorerLayout />)

    expect(screen.queryByRole('link', { name: /overview/i })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Transmissions/i })).toHaveAttribute('href', '/data/logs')
    expect(screen.getByRole('link', { name: /Entity Classification/i })).toHaveAttribute('href', '/data/classifications')
    expect(screen.queryByRole('link', { name: /Span Store/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /NER Entities/i })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Events/i })).toHaveAttribute('href', '/data/events')
    expect(screen.getByRole('link', { name: /Fine-Tuning Dataset/i })).toHaveAttribute('href', '/data/dataset')

    expect(await screen.findByText('NER-Only')).toBeInTheDocument()
    expect(screen.getByText('ModernBERT MT')).toBeInTheDocument()
    expect(screen.getByText('cuda')).toBeInTheDocument()
    expect(screen.getByText('80.0%')).toBeInTheDocument()
    expect(screen.getByText('42 clips')).toBeInTheDocument()
    expect(screen.getByText('150')).toBeInTheDocument()
  })

  it('supports cross-page row selection and bulk audio ZIP download in DatabasePage', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['FIRE-DISP', 'EMS-TAC'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 2,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 101,
          timestamp: '2026-11-24T12:00:00',
          filename: 'clip_101.wav',
          talkgroup: 'FIRE-DISP',
          transcript: 'Engine 1 responding',
          duration: 6.2,
          file_size: 4096,
          confidence: 0.92,
          audio_path: 'audio_storage/2026/11/24/clip_101.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
        {
          id: 102,
          timestamp: '2026-11-24T12:05:00',
          filename: 'clip_102.wav',
          talkgroup: 'EMS-TAC',
          transcript: 'Medic 2 clear',
          duration: 4.1,
          file_size: 2048,
          confidence: 0.89,
          audio_path: 'audio_storage/2026/11/24/clip_102.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:05:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })
    vi.mocked(downloadBulkAudioZip).mockResolvedValue({ exportCount: 2, audioCount: 2 })

    wrap(<DatabasePage />, ['/data/logs'])

    const selectAll = await screen.findByLabelText('Select all entries on this page')
    fireEvent.click(selectAll)

    const zipBtn = await screen.findByRole('button', { name: /Download ZIP \(2\)/i })
    fireEvent.click(zipBtn)

    await waitFor(() => {
      expect(downloadBulkAudioZip).toHaveBeenCalledWith([101, 102])
    })
  })

  it('opens NER CSV Exporter modal in EntitiesTable and exports selected labels', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(eventsApi.monitors).mockResolvedValue([
      { id: 1, name: 'Fire Dept', enabled: true, talkgroup_ids: ['FIRE-DISP'], start_event_labels: ['EVT_TYPE'] },
    ])
    vi.mocked(eventsApi.nerLabels).mockResolvedValue({
      labels: ['ADDRESS', 'EVT_TYPE', 'LOC', 'STATUS', 'TIME', 'UNIT'],
    })
    vi.mocked(eventsApi.entities).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 501,
          span_store_id: 12,
          monitor_id: 1,
          talkgroup: 'FIRE-DISP',
          log_entry_id: 101,
          ts: '2026-11-24T12:00:00Z',
          label: 'UNIT',
          canonical: 'Engine 1',
          raw: 'Engine 1',
        },
      ],
    })
    vi.mocked(downloadEntitiesCsv).mockResolvedValue({ rowCount: 15 })

    wrap(<EntitiesTable />, ['/data/entities'])

    const openBtn = await screen.findByRole('button', { name: 'Export NER CSV' })
    fireEvent.click(openBtn)

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    const downloadBtn = screen.getByRole('button', { name: 'Download CSV' })
    fireEvent.click(downloadBtn)

    await waitFor(() => {
      expect(downloadEntitiesCsv).toHaveBeenCalledWith(
        expect.objectContaining({
          labels: ['ADDRESS', 'EVT_TYPE', 'LOC', 'STATUS', 'TIME', 'UNIT'],
          deduplicate: true,
          include_counts: true,
          include_context: false,
        }),
      )
    })
  })

  it('resizes Transmissions columns via drag, persists to localStorage, and resets cleanly', async () => {
    window.localStorage.removeItem('scanscribe_col_widths_transmissions')
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 201,
          filename: 'dispatch_101.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 4.5,
          file_size: 2048,
          confidence: 0.94,
          transcript: 'Engine 101 responding to structure fire',
          audio_path: 'audio_storage/2026/11/24/dispatch_101.mp3',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    const { container } = wrap(<DatabasePage />, ['/data/logs'])

    const handle = await screen.findByRole('separator', { name: 'Resize Talkgroup column' })
    expect(screen.queryByRole('button', { name: 'Reset Widths' })).not.toBeInTheDocument()

    // Drag Talkgroup handle +80px wider (default 195 -> 275)
    fireEvent.mouseDown(handle, { clientX: 200 })
    fireEvent.mouseMove(window, { clientX: 280 })
    fireEvent.mouseUp(window, { clientX: 280 })

    const cols = container.querySelectorAll('table colgroup col')
    expect((cols[2] as HTMLElement).style.width).toBe('275px')
    expect(JSON.parse(window.localStorage.getItem('scanscribe_col_widths_transmissions') || '{}')).toMatchObject({
      talkgroup: 275,
    })

    await screen.findByRole('button', { name: 'Reset Widths' })

    // Double-click Talkgroup handle resets just that column back to default (195px)
    fireEvent.doubleClick(handle)
    expect((container.querySelectorAll('table colgroup col')[2] as HTMLElement).style.width).toBe('195px')
    expect(screen.queryByRole('button', { name: 'Reset Widths' })).not.toBeInTheDocument()

    // Drag again and reset all via the header Reset Widths button
    fireEvent.mouseDown(handle, { clientX: 200 })
    fireEvent.mouseMove(window, { clientX: 300 })
    fireEvent.mouseUp(window, { clientX: 300 })
    expect((container.querySelectorAll('table colgroup col')[2] as HTMLElement).style.width).toBe('295px')
    expect(screen.getByRole('button', { name: 'Reset Widths' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Reset Widths' }))
    expect((container.querySelectorAll('table colgroup col')[2] as HTMLElement).style.width).toBe('195px')
    expect(window.localStorage.getItem('scanscribe_col_widths_transmissions')).toBeNull()
  })

  it('supports multi-select talkgroups with checkboxes, keeps menu open, and clears cleanly', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({
      talkgroups: ['Fire Dispatch', 'EMS Tac', 'Law Main'],
    })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 301,
          filename: 'tg_test.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 3.2,
          file_size: 1024,
          confidence: 0.91,
          transcript: 'Unit 1 responding',
          audio_path: 'audio_storage/2026/11/24/tg_test.mp3',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    const trigger = await screen.findByRole('button', { name: /Talkgroup/i })
    expect(trigger).toHaveTextContent('All Talkgroups')

    fireEvent.click(trigger)
    const fireCheckbox = await screen.findByLabelText('Fire Dispatch')
    const emsCheckbox = screen.getByLabelText('EMS Tac')

    fireEvent.click(fireCheckbox)
    fireEvent.click(emsCheckbox)

    // Popover stays open after toggling checkboxes and trigger reflects count
    expect(screen.getByRole('listbox')).toBeInTheDocument()
    expect(trigger).toHaveTextContent('2 Talkgroups')

    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({
          talkgroups: ['Fire Dispatch', 'EMS Tac'],
        }),
      )
    })

    // Clear resets selection to All Talkgroups
    fireEvent.click(screen.getByRole('button', { name: 'Clear' }))
    expect(trigger).toHaveTextContent('All Talkgroups')
    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({
          talkgroups: [],
        }),
      )
    })
  })

  it('scopes talkgroup options to the selected date range and prunes out-of-range selections', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-20', '2026-12-24'] })
    vi.mocked(logsApi.talkgroups).mockImplementation(async (args) => {
      if (args?.dateFrom === '2026-12-24' && args?.dateTo === '2026-12-24') {
        return { talkgroups: ['TODAY-TG'] }
      }
      return { talkgroups: ['OLD-TG', 'TODAY-TG'] }
    })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    const tgTrigger = await screen.findByRole('button', { name: /Talkgroup/i })
    fireEvent.click(tgTrigger)
    fireEvent.click(await screen.findByLabelText('OLD-TG'))
    fireEvent.click(screen.getByLabelText('TODAY-TG'))
    expect(tgTrigger).toHaveTextContent('2 Talkgroups')
    fireEvent.click(tgTrigger) // close popover before opening Date range

    // Apply absolute date range 2026-12-24 -> 2026-12-24 via Date range popover
    fireEvent.click(screen.getByRole('button', { name: /Date range/i }))
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-24' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-24' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => {
      expect(logsApi.talkgroups).toHaveBeenCalledWith({
        dateFrom: '2026-12-24',
        dateTo: '2026-12-24',
      })
    })

    // OLD-TG is pruned because it does not appear in 2026-12-24
    await waitFor(() => {
      expect(tgTrigger).toHaveTextContent('TODAY-TG')
    })

    fireEvent.click(tgTrigger)
    expect(await screen.findByLabelText('TODAY-TG')).toBeInTheDocument()
    expect(screen.queryByLabelText('OLD-TG')).not.toBeInTheDocument()
  })

  it('expands a Transmissions row to show the compact inspector drawer', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 404,
          filename: 'inspect_404.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 3.67,
          file_size: 55194,
          confidence: 0.61,
          transcript: 'Two-five.',
          audio_path: 'audio_storage/2026/11/24/inspect_404.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: true,
          corrected_transcript: 'Two-five.',
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    const cells = await screen.findAllByText('Two-five.')
    fireEvent.click(cells[0])

    expect((await screen.findAllByText('#404')).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('3.67s').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Reviewed').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByRole('button', { name: 'Accept & Save' }).length).toBeGreaterThanOrEqual(1)
    const transcriptBox = screen.getAllByRole('textbox', { name: 'Full transcript' })[0]
    expect(transcriptBox).toHaveValue('Two-five.')
    expect(transcriptBox).toHaveClass('resize-y')
    expect(transcriptBox).not.toHaveClass('flex-1')
  })

  it('tracks relative last refreshed time and +N new entries delta on Refresh', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 100,
      page: 1,
      page_size: 50,
      total_pages: 2,
      logs: [
        {
          id: 501,
          filename: 'refresh_1.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 3.1,
          file_size: 1024,
          confidence: 0.9,
          transcript: 'Initial clip',
          audio_path: 'audio_storage/2026/11/24/refresh_1.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    expect(await screen.findByText('100 rows')).toBeInTheDocument()
    expect(screen.getByText(/Last refreshed:/)).toBeInTheDocument()
    expect(screen.getByText('just now')).toBeInTheDocument()
    expect(screen.queryByText('+16')).not.toBeInTheDocument()

    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 116,
      page: 1,
      page_size: 50,
      total_pages: 3,
      logs: [
        {
          id: 517,
          filename: 'refresh_17.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:05:00',
          duration: 4.0,
          file_size: 2048,
          confidence: 0.93,
          transcript: 'Newer clip',
          audio_path: 'audio_storage/2026/11/24/refresh_17.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:05:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))

    expect(await screen.findByText('+16')).toBeInTheDocument()
    expect(screen.getByText('116 rows')).toBeInTheDocument()

    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 116,
      page: 1,
      page_size: 50,
      total_pages: 3,
      logs: [],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('+0')).toBeInTheDocument()
  })

  it('expands a Transmissions row to show the compact inspector drawer', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 404,
          filename: 'inspect_404.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 3.67,
          file_size: 55194,
          confidence: 0.61,
          transcript: 'Two-five.',
          audio_path: 'audio_storage/2026/11/24/inspect_404.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: true,
          corrected_transcript: 'Two-five.',
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    const cells = await screen.findAllByText('Two-five.')
    fireEvent.click(cells[0])

    expect((await screen.findAllByText('#404')).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('3.67s').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Reviewed').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByRole('button', { name: 'Accept & Save' }).length).toBeGreaterThanOrEqual(1)
    const transcriptBox = screen.getAllByRole('textbox', { name: 'Full transcript' })[0]
    expect(transcriptBox).toHaveValue('Two-five.')
    expect(transcriptBox).toHaveClass('resize-y')
    expect(transcriptBox).not.toHaveClass('flex-1')
  })

  it('tracks relative last refreshed time and +N new entries delta on Refresh', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-11-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 100,
      page: 1,
      page_size: 50,
      total_pages: 2,
      logs: [
        {
          id: 501,
          filename: 'refresh_1.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:00:00',
          duration: 3.1,
          file_size: 1024,
          confidence: 0.9,
          transcript: 'Initial clip',
          audio_path: 'audio_storage/2026/11/24/refresh_1.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    expect(await screen.findByText('100 rows')).toBeInTheDocument()
    expect(screen.getByText(/Last refreshed:/)).toBeInTheDocument()
    expect(screen.getByText('just now')).toBeInTheDocument()
    expect(screen.queryByText('+16')).not.toBeInTheDocument()

    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 116,
      page: 1,
      page_size: 50,
      total_pages: 3,
      logs: [
        {
          id: 517,
          filename: 'refresh_17.mp3',
          talkgroup: 'Fire Dispatch',
          timestamp: '2026-11-24T12:05:00',
          duration: 4.0,
          file_size: 2048,
          confidence: 0.93,
          transcript: 'Newer clip',
          audio_path: 'audio_storage/2026/11/24/refresh_17.wav',
          log_date: '2026-11-24',
          created_at: '2026-11-24T12:05:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))

    expect(await screen.findByText('+16')).toBeInTheDocument()
    expect(screen.getByText('116 rows')).toBeInTheDocument()

    vi.mocked(logsApi.list).mockResolvedValueOnce({
      total: 116,
      page: 1,
      page_size: 50,
      total_pages: 3,
      logs: [],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('+0')).toBeInTheDocument()
  })

  it('renders unified Entity Classification workbench with By Transmission highlights and By Entity toggle', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-05'] })
    vi.mocked(eventsApi.monitors).mockResolvedValue([
      { id: 1, name: 'County Fire', enabled: true, talkgroup_ids: ['FIRE-DISP'], start_event_labels: ['EVT_TYPE'] },
    ])
    vi.mocked(eventsApi.nerLabels).mockResolvedValue({
      labels: ['ADDRESS', 'EVT_TYPE', 'LOC', 'STATUS', 'TIME', 'UNIT'],
      seq_labels: ['DISPATCH_ACKNOWLEDGE', 'DISPATCH_TO_UNIT', 'INITIAL_DISPATCH', 'NOISE_OR_GARBLED', 'UNIT_ACKNOWLEDGE', 'UNIT_TO_DISPATCH', 'UNIT_TO_UNIT'],
    })
    vi.mocked(eventsApi.spanStore).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 77,
          monitor_id: 1,
          talkgroup: 'FIRE-DISP',
          log_entry_id: 301,
          transcript: 'Engine 3104 responding to structure fire',
          evt_type: 'structure fire',
          units: '3104',
          locations: null,
          addresses: null,
          status: null,
          time_mentions: null,
          seq_label: 'INITIAL_DISPATCH',
          seq_score: 0.99,
          suppressed_by_noise: false,
          created_at: '2026-12-05T12:00:00Z',
          attached_event_ids: [],
          observations: [
            {
              id: 801,
              label: 'UNIT',
              raw: '3104',
              canonical: '3104',
              confidence: 0.98,
              start_char: 7,
              end_char: 11,
            },
          ],
        },
      ],
    })
    vi.mocked(eventsApi.entities).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 801,
          span_store_id: 77,
          monitor_id: 1,
          talkgroup: 'FIRE-DISP',
          log_entry_id: 301,
          ts: '2026-12-05T12:00:00Z',
          label: 'UNIT',
          canonical: '3104',
          raw: '3104',
          confidence: 0.98,
          seq_label: 'INITIAL_DISPATCH',
          seq_score: 0.99,
        },
      ],
    })

    wrap(<EntityClassificationPage />, ['/data/classifications'])

    expect(await screen.findByText('INIT DISP')).toBeInTheDocument()
    const spanRowCell = await screen.findByText('#77')
    fireEvent.click(spanRowCell)
    expect(await screen.findByText(/Highlighted NER Spans/i)).toBeInTheDocument()
    expect(screen.getByText('UNIT 98%')).toBeInTheDocument()

    const highlightToggle = screen.getByRole('checkbox', { name: /highlight ner labels/i })
    expect(highlightToggle).toBeChecked()
    fireEvent.click(highlightToggle)
    expect(highlightToggle).not.toBeChecked()
    expect(screen.queryByText(/Highlighted NER Spans/i)).not.toBeInTheDocument()
    expect(screen.queryByText('UNIT 98%')).not.toBeInTheDocument()

    fireEvent.click(highlightToggle)
    expect(highlightToggle).toBeChecked()
    expect(screen.getByText(/Highlighted NER Spans/i)).toBeInTheDocument()
    expect(screen.getByText('UNIT 98%')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'By Entity' }))
    expect(await screen.findByText('98%')).toBeInTheDocument()
    expect(screen.getByText('INIT DISP')).toBeInTheDocument()
  })

  it('renders Radio ID / System filters and RID pill in DatabasePage', async () => {
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['MOSWIN 3515'] })
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-05'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 501,
          filename: '20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3',
          timestamp: '2026-12-05T12:00:00Z',
          talkgroup: 'MOSWIN 3515',
          transcript: 'Unit 42 clear',
          duration: 3.1,
          file_size: 1024,
          audio_path: 'file not saved',
          confidence: 0.96,
          log_date: '2026-12-05',
          is_reviewed: false,
          corrected_transcript: null,
          created_at: '2026-12-05T12:00:00Z',
          radio_id: '49004',
          radio_alias: 'Unit 42',
          system_name: 'MOSWIN',
          tgid: '3515',
          frequency: '853.5000',
          extra_metadata: undefined,
          classification: undefined,
        },
      ],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    expect(await screen.findByPlaceholderText('UID / alias…')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('MOSWIN…')).toBeInTheDocument()
    expect(await screen.findByText('Unit 42 (49004)')).toBeInTheDocument()
  })

  it('supports asc/desc column header sorting with ml-1 text-gray-600 indicators across all Schema tables', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-05'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['FIRE-DISP'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 1,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 901,
          filename: 'sort_test.wav',
          timestamp: '2026-12-05T12:00:00Z',
          talkgroup: 'FIRE-DISP',
          transcript: 'Engine 1 responding',
          duration: 5.0,
          file_size: 2048,
          audio_path: 'file not saved',
          confidence: 0.91,
          log_date: '2026-12-05',
          is_reviewed: true,
          corrected_transcript: 'Engine 1 responding',
          created_at: '2026-12-05T12:00:00Z',
        },
      ],
    })
    vi.mocked(eventsApi.monitors).mockResolvedValue([
      { id: 1, name: 'Fire Dept', enabled: true, talkgroup_ids: ['FIRE-DISP'], start_event_labels: ['EVT_TYPE'] },
    ])
    vi.mocked(eventsApi.nerLabels).mockResolvedValue({
      labels: ['UNIT'],
      seq_labels: ['INITIAL_DISPATCH'],
    })
    vi.mocked(eventsApi.spanStore).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 77,
          monitor_id: 1,
          talkgroup: 'FIRE-DISP',
          log_entry_id: 901,
          transcript: 'Engine 1 responding',
          evt_type: 'structure fire',
          units: 'Engine 1',
          locations: null,
          addresses: null,
          status: null,
          time_mentions: null,
          seq_label: 'INITIAL_DISPATCH',
          seq_score: 0.95,
          suppressed_by_noise: false,
          created_at: '2026-12-05T12:00:00Z',
          attached_event_ids: [],
          observations: [],
        },
      ],
    })
    vi.mocked(eventsApi.entities).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 801,
          span_store_id: 77,
          monitor_id: 1,
          talkgroup: 'FIRE-DISP',
          log_entry_id: 901,
          ts: '2026-12-05T12:00:00Z',
          label: 'UNIT',
          canonical: 'Engine 1',
          raw: 'Engine 1',
          confidence: 0.95,
          seq_label: 'INITIAL_DISPATCH',
          seq_score: 0.95,
        },
      ],
    })
    vi.mocked(eventsApi.list).mockResolvedValue({
      total: 1,
      items: [
        {
          id: 1,
          event_id: 'evt_001',
          monitor_id: 1,
          status: 'open',
          event_type: 'Structure Fire',
          broadcast_type: null,
          location: '100 Main St',
          latitude: null,
          longitude: null,
          resolved_address: null,
          units: 'Engine 1',
          status_detail: null,
          original_transcription: 'Engine 1 responding',
          summary: null,
          created_at: '2026-12-05T12:00:00Z',
          incident_at: null,
          closed_at: null,
          spans_attached: 2,
          talkgroup: 'FIRE-DISP',
        },
      ],
    })

    // 1. Transmissions (DatabasePage)
    const dbRender = wrap(<DatabasePage />, ['/data/logs'])
    const dbConfHeader1 = await screen.findByRole('columnheader', { name: /Conf\./i })
    expect(dbConfHeader1.querySelector('span.ml-1.text-gray-600')).toHaveTextContent('↕')
    fireEvent.click(dbConfHeader1)
    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'confidence', sortOrder: 'desc' }),
      )
    })
    const dbConfHeader2 = await screen.findByRole('columnheader', { name: /Conf\./i })
    fireEvent.click(dbConfHeader2)
    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'confidence', sortOrder: 'asc' }),
      )
    })
    const dbConfHeaderFinal = await screen.findByRole('columnheader', { name: /Conf\./i })
    expect(dbConfHeaderFinal).toHaveAttribute('aria-sort', 'ascending')
    expect((screen.getByLabelText('Sort') as HTMLSelectElement).value).toBe('confidence:asc')
    dbRender.unmount()

    // 2. Entity Classification (By Transmission + By Entity)
    const ecRender = wrap(<EntityClassificationPage />, ['/data/classifications'])
    const spanNerHeader = await screen.findByRole('columnheader', { name: /Extracted NER/i })
    expect(spanNerHeader.querySelector('span.ml-1.text-gray-600')).toHaveTextContent('↕')
    fireEvent.click(spanNerHeader)
    await waitFor(() => {
      expect(eventsApi.spanStore).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'ner_count', sortOrder: 'desc' }),
      )
    })
    fireEvent.click(screen.getByRole('button', { name: 'By Entity' }))
    const entCallClassHeader = await screen.findByRole('columnheader', { name: /Call Class/i })
    expect(entCallClassHeader.querySelector('span.ml-1.text-gray-600')).toHaveTextContent('↕')
    fireEvent.click(entCallClassHeader)
    await waitFor(() => {
      expect(eventsApi.entities).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'seq_score', sortOrder: 'desc' }),
      )
    })
    ecRender.unmount()

    // 3. Events (EventsTable)
    const evRender = wrap(<EventsTable />, ['/data/events'])
    const evSpansHeader = await screen.findByRole('columnheader', { name: /Spans/i })
    expect(evSpansHeader.querySelector('span.ml-1.text-gray-600')).toHaveTextContent('↕')
    fireEvent.click(evSpansHeader)
    await waitFor(() => {
      expect(eventsApi.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'spans_attached', sortOrder: 'desc' }),
      )
    })
    evRender.unmount()

    // 4. Fine-Tuning Dataset (DatasetPage)
    const dsRender = wrap(<DatasetPage />, ['/data/dataset'])
    const dsTranscriptHeader = await screen.findByRole('columnheader', { name: /Reviewed Transcript/i })
    expect(dsTranscriptHeader.querySelector('span.ml-1.text-gray-600')).toHaveTextContent('↕')
    fireEvent.click(dsTranscriptHeader)
    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ sortBy: 'reviewed_transcript', sortOrder: 'desc', is_reviewed: true }),
      )
    })
    dsRender.unmount()
  })

  it('records search history on DatabasePage and re-applies selected history entry', async () => {
    window.localStorage.removeItem('scanscribe_search_history_transmissions')
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 0,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [],
    })

    wrap(<DatabasePage />, ['/data/logs'])

    const searchInput = await screen.findByLabelText('Search')
    fireEvent.change(searchInput, { target: { value: 'Pottery Road' } })
    fireEvent.keyDown(searchInput, { key: 'Enter' })

    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: 'Pottery Road' }),
      )
    })

    fireEvent.change(searchInput, { target: { value: '' } })
    fireEvent.keyDown(searchInput, { key: 'Enter' })

    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: '' }),
      )
    })

    fireEvent.focus(searchInput)
    const option = await screen.findByRole('option', { name: /Pottery Road/i })
    fireEvent.click(option)

    expect((searchInput as HTMLInputElement).value).toBe('Pottery Road')
    await waitFor(() => {
      expect(buildListParams).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: 'Pottery Road' }),
      )
    })
    window.localStorage.removeItem('scanscribe_search_history_transmissions')
  })

  it('schedules single and bulk reprocessing, shows status bar, and cancels queue', async () => {
    vi.mocked(logsApi.activeDates).mockResolvedValue({ dates: ['2026-12-24'] })
    vi.mocked(logsApi.talkgroups).mockResolvedValue({ talkgroups: ['Fire Dispatch'] })
    vi.mocked(logsApi.list).mockResolvedValue({
      total: 2,
      page: 1,
      page_size: 50,
      total_pages: 1,
      logs: [
        {
          id: 701,
          timestamp: '2026-12-24T12:00:00Z',
          filename: 'reproc_701.wav',
          talkgroup: 'Fire Dispatch',
          transcript: 'VAD_REJECTED',
          duration: 4.3,
          file_size: 35000,
          confidence: 0.0,
          audio_path: 'audio_storage/2026/12/24/reproc_701.wav',
          log_date: '2026-12-24',
          created_at: '2026-12-24T12:00:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
        {
          id: 702,
          timestamp: '2026-12-24T12:01:00Z',
          filename: 'reproc_702.wav',
          talkgroup: 'Fire Dispatch',
          transcript: 'No audio clip',
          duration: 3.1,
          file_size: 20000,
          confidence: 0.45,
          audio_path: 'file not saved',
          log_date: '2026-12-24',
          created_at: '2026-12-24T12:01:00Z',
          is_reviewed: false,
          corrected_transcript: null,
        },
      ],
    })
    vi.mocked(logsApi.reprocess).mockResolvedValue({
      queued: 1,
      queued_ids: [701],
      already_queued: 0,
      skipped_no_audio: 1,
      skipped_reviewed: 0,
      skipped_missing: 0,
    })
    vi.mocked(logsApi.cancelReprocess).mockResolvedValue({ cancelled: 1 })

    wrap(<DatabasePage />, ['/data/logs'])

    // 1. Expand row 701 and open Schedule Reprocess modal
    const rowCells = await screen.findAllByText('VAD_REJECTED')
    fireEvent.click(rowCells[0])
    const singleBtn = await screen.findByRole('button', { name: 'Schedule Reprocess' })
    fireEvent.click(singleBtn)

    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('#701')
    const nerToggle = screen.getByLabelText(/Refresh local NER & classification/i) as HTMLInputElement
    expect(nerToggle.checked).toBe(true)

    // Toggle off and back on, then submit
    fireEvent.click(nerToggle)
    expect(nerToggle.checked).toBe(false)

    // Update status mock so refetch shows active queued job
    vi.mocked(logsApi.reprocessStatus).mockResolvedValue({
      queued: 1,
      running: 0,
      completed_recent: 0,
      failed_recent: 0,
      live_queue_count: 2,
      processor_running: true,
      processor_paused: false,
      active_job: null,
      queued_log_ids: [701],
      recent_failures: [],
    })

    fireEvent.click(screen.getByRole('button', { name: 'Queue for Reprocessing' }))
    await waitFor(() => {
      expect(logsApi.reprocess).toHaveBeenCalledWith({
        ids: [701],
        refresh_ner: false,
        skip_reviewed: true,
      })
    })

    // Status bar shows yielding to live ingest and Cancel Queue button
    expect(await screen.findByText(/Yielding to live ingest/i)).toBeInTheDocument()
    const cancelBtn = screen.getByRole('button', { name: 'Cancel Queue' })
    fireEvent.click(cancelBtn)
    await waitFor(() => {
      expect(logsApi.cancelReprocess).toHaveBeenCalledTimes(1)
    })

    // 2. Bulk selection button opens modal with both selected clips
    fireEvent.click(screen.getByLabelText('Select all entries on this page'))
    const bulkBtn = await screen.findByRole('button', { name: 'Schedule Reprocess (2)' })
    fireEvent.click(bulkBtn)
    const bulkDialog = await screen.findByRole('dialog')
    expect(bulkDialog).toHaveTextContent('2 transmissions selected')
    expect(bulkDialog).toHaveTextContent('1 without saved audio')
  })
})
