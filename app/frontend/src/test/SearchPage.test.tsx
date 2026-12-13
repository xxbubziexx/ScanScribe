import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'

import { SearchPage } from '@/pages/Search/SearchPage'
import { insights } from '@/lib/insights'
import * as AdminCapModule from '@/hooks/useAdminCapability'
import type { InsightsStats, LogEntry } from '@/types/insights'

vi.mock('@/lib/insights', () => ({
  insights: {
    search: vi.fn(),
    activeDates: vi.fn(),
    stats: vi.fn(),
  },
}))

const SAMPLE_ENTRY: LogEntry = {
  id: 42,
  timestamp: '2026-12-12T14:20:00Z',
  talkgroup: 'DISP_FIRE_1',
  transcript: 'Engine 14 responding to structure fire at 500 Oak Street.',
  duration: 4.6,
  file_size: 40960,
  audio_path: 'audio_storage/2026/12/12/test.wav',
  confidence: 0.94,
  radio_id: '78201',
  radio_alias: 'E-14',
  system_name: 'MOSWIN',
  entities: {
    units: ['Engine 14'],
    locations: ['500 Oak Street'],
    call_types: ['structure fire'],
    status: ['responding'],
  },
}

function renderSearchPage() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/search']}>
        <SearchPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('SearchPage mobile ergonomics and transcript typography', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(AdminCapModule, 'useAdminCapability').mockReturnValue({
      canAdmin: false,
      isMobile: true,
      isAccountAdmin: false,
    })
    vi.mocked(insights.activeDates).mockResolvedValue({ dates: ['2026-12-12'] })
    vi.mocked(insights.stats).mockResolvedValue({
      talkgroups_all: [{ talkgroup: 'DISP_FIRE_1', count: 5 }],
    } as unknown as InsightsStats)
    vi.mocked(insights.search).mockResolvedValue({
      results: [SAMPLE_ENTRY],
      total: 1,
    })
  })

  it('renders transcript preview with font-transcript class', async () => {
    renderSearchPage()

    const transcriptEl = await screen.findByText(SAMPLE_ENTRY.transcript)
    expect(transcriptEl).toBeInTheDocument()
    expect(transcriptEl).toHaveClass('font-transcript')
  })

  it('toggles mobile Filters drawer aria-expanded and reveals secondary filter controls', async () => {
    const user = userEvent.setup()
    renderSearchPage()

    const filtersBtn = screen.getByRole('button', { name: /filters/i })
    expect(filtersBtn).toHaveAttribute('aria-expanded', 'false')

    const radioInput = screen.getByLabelText(/filter radio id/i)
    expect(radioInput.closest('div')).toHaveClass('hidden')

    await user.click(filtersBtn)
    expect(filtersBtn).toHaveAttribute('aria-expanded', 'true')
    expect(radioInput.closest('div')).not.toHaveClass('hidden')
  })

  it('updates Radio ID filter when clicking Radio ID badge without expanding the card', async () => {
    const user = userEvent.setup()
    renderSearchPage()

    const radioBtn = await screen.findByRole('button', { name: /E-14 \(78201\)/i })
    await user.click(radioBtn)

    const radioInput = screen.getByLabelText(/filter radio id/i) as HTMLInputElement
    expect(radioInput.value).toBe('78201')
    expect(screen.queryByText(/Full Transcription/i)).not.toBeInTheDocument()

    await waitFor(() => {
      const calls = vi.mocked(insights.search).mock.calls
      expect(calls.length).toBeGreaterThanOrEqual(2)
      const lastParams = calls[calls.length - 1][0]
      expect(lastParams.get('radio_id')).toBe('78201')
    })
  })

  it('expands card to show Full Transcription with font-transcript and no duplicate collapsed preview', async () => {
    const user = userEvent.setup()
    renderSearchPage()

    const preview = await screen.findByText(SAMPLE_ENTRY.transcript)
    await user.click(preview)

    expect(screen.getByText(/Full Transcription/i)).toBeInTheDocument()
    const matches = screen.getAllByText(SAMPLE_ENTRY.transcript)
    expect(matches).toHaveLength(1)
    expect(matches[0]).toHaveClass('font-transcript')
  })
})
