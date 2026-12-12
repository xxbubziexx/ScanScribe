import { useEffect } from 'react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '@/context/ToastContext'
import { TopNav } from '@/components/layout/TopNav'
import { SettingsPage } from '@/pages/Settings/SettingsPage'
import { usersApi } from '@/lib/users'
import { settingsApi } from '@/lib/settings'
import { maintenanceApi } from '@/lib/maintenance'

let lastEditorProps: Record<string, unknown> | null = null

vi.mock('@/pages/Settings/configureMonaco', () => ({}))
vi.mock('@monaco-editor/react', () => ({
  default: (props: {
    height?: number | string
    options?: Record<string, unknown>
    onMount?: (editor: {
      getContentHeight: () => number
      onDidContentSizeChange: (cb: () => void) => { dispose: () => void }
    }) => void
  }) => {
    lastEditorProps = props as unknown as Record<string, unknown>
    useEffect(() => {
      props.onMount?.({
        getContentHeight: () => 1420,
        onDidContentSizeChange: () => ({ dispose: () => {} }),
      })
    }, [])
    return <div data-testid="mock-monaco-editor" data-height={String(props.height ?? '')} />
  },
}))

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: 1,
      username: 'admin',
      email: 'admin@localhost',
      is_active: true,
      is_admin: true,
      created_at: '2026-01-01T00:00:00Z',
    },
    token: 'fake-token',
    isLoading: false,
    login: vi.fn(),
    logout: vi.fn(),
  }),
}))

vi.mock('@/lib/users', () => ({
  usersApi: {
    list: vi.fn(),
    create: vi.fn(),
    promote: vi.fn(),
    demote: vi.fn(),
    toggleActive: vi.fn(),
    delete: vi.fn(),
  },
}))

vi.mock('@/lib/settings', () => ({
  settingsApi: {
    getConfig: vi.fn(),
    audioStorageStats: vi.fn(),
    saveConfig: vi.fn(),
    restart: vi.fn(),
    purgeAudio: vi.fn(),
  },
  downloadAudioZip: vi.fn(),
}))

vi.mock('@/lib/maintenance', () => ({
  maintenanceApi: {
    retentionConfig: vi.fn(),
    purgeOldData: vi.fn(),
  },
}))

function wrap(ui: React.ReactElement, initialEntries = ['/settings']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={initialEntries}>
      <QueryClientProvider client={qc}>
        <ToastProvider>{ui}</ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

describe('Settings Users & Access merge', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    lastEditorProps = null
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    })

    vi.mocked(settingsApi.getConfig).mockResolvedValue({ content: 'whisper:\n  model: small.en\n' })
    vi.mocked(settingsApi.audioStorageStats).mockResolvedValue({
      total_files: 0,
      total_size_bytes: 0,
      total_size_mb: 0,
      total_size_gb: 0,
      file_types: {},
      directory: 'audio_storage',
    })
    vi.mocked(maintenanceApi.retentionConfig).mockResolvedValue({
      retention_days: 30,
      cleanup_hour: 3,
    })
  })

  it('omits standalone Users link from desktop TopNav while keeping Settings', () => {
    wrap(<TopNav />, ['/'])

    const desktopNav = document.querySelector('nav.ss-top-nav--desktop') as HTMLElement
    expect(desktopNav).toBeTruthy()
    expect(within(desktopNav).getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/settings')
    expect(within(desktopNav).queryByRole('link', { name: /users/i })).not.toBeInTheDocument()
  })

  it('renders Users & Access tab in SettingsPage and supports listing and creating users', async () => {
    vi.mocked(usersApi.list).mockResolvedValue([
      {
        id: 1,
        username: 'admin',
        email: 'admin@localhost',
        is_active: true,
        is_admin: true,
        created_at: '2026-01-01T00:00:00Z',
        last_seen_at: null,
      },
      {
        id: 2,
        username: 'trustee',
        email: 'trustee@localhost',
        is_active: true,
        is_admin: false,
        created_at: '2026-01-02T00:00:00Z',
        last_seen_at: null,
      },
    ])
    vi.mocked(usersApi.create).mockResolvedValue({
      id: 3,
      username: 'dispatcher2',
      email: 'd2@localhost',
      is_active: true,
      is_admin: false,
      created_at: '2026-01-03T00:00:00Z',
      last_seen_at: null,
    })

    wrap(
      <Routes>
        <Route path="/settings" element={<SettingsPage />} />
      </Routes>,
      ['/settings?tab=users'],
    )

    expect(screen.getByRole('tab', { name: 'Users & Access' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByText('trustee')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: '+ Add User' }))
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'dispatcher2' } })
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'd2@localhost' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret1234' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create User' }))

    await waitFor(() => {
      expect(usersApi.create).toHaveBeenCalledWith({
        username: 'dispatcher2',
        email: 'd2@localhost',
        password: 'secret1234',
        is_admin: false,
      })
    })
  })

  it('auto-sizes the Settings YAML editor to full content height without vertical scrollbars', async () => {
    wrap(
      <Routes>
        <Route path="/settings" element={<SettingsPage />} />
      </Routes>,
      ['/settings'],
    )

    const editorEl = await screen.findByTestId('mock-monaco-editor')
    await waitFor(() => {
      expect(editorEl).toHaveAttribute('data-height', '1436')
    })

    const opts = (lastEditorProps?.options ?? {}) as {
      scrollbar?: {
        vertical?: string
        alwaysConsumeMouseWheel?: boolean
      }
    }
    expect(opts.scrollbar?.vertical).toBe('hidden')
    expect(opts.scrollbar?.alwaysConsumeMouseWheel).toBe(false)
  })
})
