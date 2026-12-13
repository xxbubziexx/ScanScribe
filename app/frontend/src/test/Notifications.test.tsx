import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { AppLayout } from '../components/layout/AppLayout'
import * as AuthContextModule from '../context/AuthContext'
import * as NotificationsApi from '../lib/notifications'
import type { NotificationsResponse } from '../types/notifications'

const UPDATE_RESPONSE: NotificationsResponse = {
  notifications: [
    {
      id: 'github-release-v2.2.0',
      category: 'update',
      severity: 'info',
      title: 'ScanScribe v2.2.0 Released',
      message: 'A new GitHub release (v2.2.0) is available. You are currently running v2.1.1.',
      action_label: 'View Release',
      action_url: 'https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0',
      command_hint: 'scanscribe update',
      release_tag: 'v2.2.0',
      release_name: 'ScanScribe v2.2.0',
      release_notes: '- Faster NER inference\n- Automatic backup failsafe',
      current_version: 'v2.1.1',
      published_at: '2026-12-06T00:00:00Z',
      dismissible: true,
      dismissed: false,
      created_at: '2026-12-06T00:00:00Z',
    },
  ],
  all_notifications: [
    {
      id: 'github-release-v2.2.0',
      category: 'update',
      severity: 'info',
      title: 'ScanScribe v2.2.0 Released',
      message: 'A new GitHub release (v2.2.0) is available. You are currently running v2.1.1.',
      action_label: 'View Release',
      action_url: 'https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0',
      command_hint: 'scanscribe update',
      release_tag: 'v2.2.0',
      release_name: 'ScanScribe v2.2.0',
      release_notes: '- Faster NER inference\n- Automatic backup failsafe',
      current_version: 'v2.1.1',
      published_at: '2026-12-06T00:00:00Z',
      dismissible: true,
      dismissed: false,
      created_at: '2026-12-06T00:00:00Z',
    },
  ],
  unread_count: 1,
  update_status: {
    checked: true,
    update_available: true,
    current_version: '2.1.1',
    latest_version: '2.2.0',
    release_name: 'ScanScribe v2.2.0',
    release_url: 'https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0',
    published_at: '2026-12-06T00:00:00Z',
    checked_at: '2026-12-06T00:00:00Z',
    repo: 'xxbubziexx/scanscribe',
    error: null,
  },
}

const EMPTY_RESPONSE: NotificationsResponse = {
  notifications: [],
  all_notifications: [],
  unread_count: 0,
  update_status: {
    checked: true,
    update_available: false,
    current_version: '2.1.1',
    latest_version: '2.1.1',
    repo: 'xxbubziexx/scanscribe',
    error: null,
  },
}

describe('First-startup GitHub update notification system', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(AuthContextModule, 'useAuth').mockReturnValue({
      user: {
        id: 1,
        username: 'admin',
        email: 'admin@scanscribe.local',
        is_active: true,
        is_admin: true,
        created_at: '2026-01-01T00:00:00Z',
      },
      token: 'fake-token',
      isLoading: false,
      login: vi.fn(),
      logout: vi.fn(),
    })
  })

  function renderAppLayout() {
    return render(
      <MemoryRouter initialEntries={['/insights']}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/insights" element={<div data-testid="page-content">Page</div>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    )
  }

  it('shows the floating startup update alert and persists dismissal', async () => {
    vi.spyOn(NotificationsApi, 'fetchNotifications').mockResolvedValue(UPDATE_RESPONSE)
    const dismissSpy = vi
      .spyOn(NotificationsApi, 'dismissNotification')
      .mockResolvedValue({ notification_id: 'github-release-v2.2.0', dismissed: true })

    renderAppLayout()

    const alert = await screen.findByRole('status', {
      name: /update available notification/i,
    })
    expect(alert).toHaveTextContent('ScanScribe v2.2.0 Released')
    expect(alert).toHaveTextContent('v2.1.1 -> v2.2.0')
    expect(alert).toHaveTextContent('scanscribe update')

    const releaseLink = screen.getByRole('link', { name: /view release/i })
    expect(releaseLink).toHaveAttribute(
      'href',
      'https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0',
    )

    // Bell shows unread count
    const bell = screen.getByRole('button', { name: /notifications \(1 unread\)/i })
    expect(bell).toBeInTheDocument()

    // Dismiss from startup alert card
    fireEvent.click(screen.getByRole('button', { name: /dismiss update notification/i }))

    await waitFor(() => {
      expect(dismissSpy).toHaveBeenCalledWith('github-release-v2.2.0')
    })
    expect(
      screen.queryByRole('status', { name: /update available notification/i }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^notifications$/i })).toBeInTheDocument()
  })

  it('opens the notification center popover with release notes and admin re-check', async () => {
    vi.spyOn(NotificationsApi, 'fetchNotifications').mockResolvedValue(UPDATE_RESPONSE)
    const recheckSpy = vi
      .spyOn(NotificationsApi, 'checkForUpdates')
      .mockResolvedValue(UPDATE_RESPONSE)

    renderAppLayout()

    const bell = await screen.findByRole('button', { name: /notifications \(1 unread\)/i })
    fireEvent.click(bell)

    const dialog = screen.getByRole('dialog', { name: /^notifications$/i })
    expect(dialog).toHaveTextContent('Faster NER inference')
    expect(dialog).toHaveTextContent('v2.1.1')

    const checkBtn = screen.getByRole('button', { name: /check updates/i })
    fireEvent.click(checkBtn)
    await waitFor(() => {
      expect(recheckSpy).toHaveBeenCalledTimes(1)
    })
  })

  it('does not render startup alert when already up to date', async () => {
    vi.spyOn(NotificationsApi, 'fetchNotifications').mockResolvedValue(EMPTY_RESPONSE)

    renderAppLayout()

    await waitFor(() => {
      expect(NotificationsApi.fetchNotifications).toHaveBeenCalledTimes(1)
    })
    expect(
      screen.queryByRole('status', { name: /update available notification/i }),
    ).not.toBeInTheDocument()
  })

  it('escalates bell badge severity, filters by severity, and renders CriticalAlertBanner', async () => {
    const multiSeverity: NotificationsResponse = {
      notifications: [
        {
          id: 'health:disk_critical',
          category: 'warning',
          severity: 'critical',
          rule_id: 'disk_critical',
          stateful: true,
          admin_only: true,
          title: 'Disk Space Below 2.0 GB Free',
          message: 'Audio storage has 1.1 GB remaining.',
          action_label: 'Open Storage Settings',
          action_url: '/settings?tab=storage',
          dismissible: true,
          dismissed: false,
          created_at: '2026-12-13T11:00:00Z',
        },
        {
          id: 'health:openrouter_limit',
          category: 'warning',
          severity: 'warning',
          rule_id: 'openrouter_limit',
          stateful: true,
          admin_only: true,
          title: 'OpenRouter Rate Limit Active',
          message: 'LLM incident grouping paused until 00:00 UTC.',
          dismissible: true,
          dismissed: false,
          created_at: '2026-12-13T10:30:00Z',
        },
        ...UPDATE_RESPONSE.notifications,
      ],
      all_notifications: [
        {
          id: 'health:disk_critical',
          category: 'warning',
          severity: 'critical',
          rule_id: 'disk_critical',
          stateful: true,
          admin_only: true,
          title: 'Disk Space Below 2.0 GB Free',
          message: 'Audio storage has 1.1 GB remaining.',
          action_label: 'Open Storage Settings',
          action_url: '/settings?tab=storage',
          dismissible: true,
          dismissed: false,
          created_at: '2026-12-13T11:00:00Z',
        },
        {
          id: 'health:openrouter_limit',
          category: 'warning',
          severity: 'warning',
          rule_id: 'openrouter_limit',
          stateful: true,
          admin_only: true,
          title: 'OpenRouter Rate Limit Active',
          message: 'LLM incident grouping paused until 00:00 UTC.',
          dismissible: true,
          dismissed: false,
          created_at: '2026-12-13T10:30:00Z',
        },
        ...UPDATE_RESPONSE.notifications,
      ],
      unread_count: 3,
      update_status: UPDATE_RESPONSE.update_status,
      settings: {
        pin_critical_banner: true,
        auto_resolve_health: true,
        admin_only_ops_alerts: true,
        rules: {},
      },
    }

    vi.spyOn(NotificationsApi, 'fetchNotifications').mockResolvedValue(multiSeverity)

    renderAppLayout()

    const banner = await screen.findByRole('alert', { name: /critical system notification/i })
    expect(banner).toHaveTextContent('Disk Space Below 2.0 GB Free')

    const badge = screen.getByTestId('notification-bell-badge')
    expect(badge).toHaveAttribute('data-severity', 'critical')
    expect(badge).toHaveTextContent('3')

    const bell = screen.getByRole('button', { name: /notifications \(3 unread\)/i })
    fireEvent.click(bell)

    const dialog = screen.getByRole('dialog', { name: /^notifications$/i })
    expect(dialog).toHaveTextContent('Disk Space Below 2.0 GB Free')
    expect(dialog).toHaveTextContent('OpenRouter Rate Limit Active')

    fireEvent.click(screen.getByRole('button', { name: /^warning \(1\)$/i }))
    expect(dialog).toHaveTextContent('OpenRouter Rate Limit Active')
    expect(dialog).not.toHaveTextContent('Disk Space Below 2.0 GB Free')
  })
})
