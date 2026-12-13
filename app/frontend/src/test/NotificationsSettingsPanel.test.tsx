import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '@/context/ToastContext'
import { NotificationsSettingsPanel } from '@/pages/Settings/NotificationsSettingsPanel'
import {
  fetchNotificationConfig,
  saveNotificationConfig,
} from '@/lib/notifications'

vi.mock('@/lib/notifications', () => ({
  fetchNotificationConfig: vi.fn(),
  saveNotificationConfig: vi.fn(),
}))

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>{ui}</ToastProvider>
    </QueryClientProvider>,
  )
}

describe('NotificationsSettingsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(fetchNotificationConfig).mockResolvedValue({
      pin_critical_banner: true,
      auto_resolve_health: true,
      admin_only_ops_alerts: true,
      rules: {
        disk_critical: { enabled: true, threshold: 2 },
        watcher_fault: { enabled: true },
        cuda_oom_streak: { enabled: true, threshold: 3 },
        model_load_fail: { enabled: true },
        openrouter_limit: { enabled: true },
        queue_backlog: { enabled: true, threshold: 25 },
        feed_silence: { enabled: false, threshold: 4 },
        sqlite_bloat: { enabled: true, threshold: 100 },
        github_release: { enabled: true },
        retention_summary: { enabled: true },
      },
    })
    vi.mocked(saveNotificationConfig).mockImplementation(async (payload) => payload)
  })

  it('renders severity rule groups, updates thresholds, and saves config', async () => {
    wrap(<NotificationsSettingsPanel isAdmin />)

    expect(await screen.findByText('Bell & Banner Behavior')).toBeInTheDocument()
    expect(screen.getByText('Ingestion & Data Integrity Faults')).toBeInTheDocument()
    expect(screen.getByText('Degraded Pipeline & Maintenance')).toBeInTheDocument()
    expect(screen.getByText('Releases & Maintenance Summaries')).toBeInTheDocument()

    // Wait for persisted config hydration before toggling controls
    const feedToggle = screen.getByLabelText(/feed silence \/ stale sdr ingest/i)
    await waitFor(() => expect(feedToggle).not.toBeDisabled())

    // Enable feed_silence and change queue_backlog threshold
    fireEvent.click(feedToggle)
    const backlogInput = screen.getByLabelText(/pending files/i)
    fireEvent.change(backlogInput, { target: { value: '50' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save Notification Settings' }))

    await waitFor(() => {
      expect(saveNotificationConfig).toHaveBeenCalledTimes(1)
    })

    const savedArg = vi.mocked(saveNotificationConfig).mock.calls[0][0]
    expect(savedArg.rules.feed_silence.enabled).toBe(true)
    expect(savedArg.rules.queue_backlog.threshold).toBe(50)
  })
})
