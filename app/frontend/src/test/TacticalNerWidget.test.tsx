import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { TacticalNerWidget } from '@/pages/Insights/components/TacticalNerWidget'
import type { TacticalNerSummary } from '@/types/insights'

const navigateMock = vi.fn()

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: () => navigateMock,
  }
})

function sampleData(): TacticalNerSummary {
  const engineItem = {
    canonical: 'Engine 4',
    label: 'UNIT',
    freq: 5,
    avg_confidence: 0.94,
    radio_ids: ['Car 42 (49004)'],
  }
  const fireItem = {
    canonical: 'Structure Fire',
    label: 'EVT_TYPE',
    freq: 2,
    avg_confidence: 0.89,
    radio_ids: [],
  }
  const timeItem = {
    canonical: '14:30',
    label: 'TIME',
    freq: 1,
    avg_confidence: 0.86,
    radio_ids: [],
  }
  return {
    all: [engineItem, fireItem, timeItem],
    units: [engineItem],
    call_types: [fireItem],
    locations: [],
    status: [],
    time_mentions: [timeItem],
    total_entities_detected: 8,
    mean_entity_confidence: 0.91,
    total_classified_spans: 10,
    suppressed_noise_count: 2,
    model_label: 'ModernBERT Multi-Task',
    seq_breakdown: [
      { seq_label: 'INITIAL_DISPATCH', count: 4, percentage: 40.0, avg_score: 0.96 },
      { seq_label: 'UNIT_TO_DISPATCH', count: 4, percentage: 40.0, avg_score: 0.88 },
      { seq_label: 'NOISE_OR_GARBLED', count: 2, percentage: 20.0, avg_score: 0.92 },
    ],
    insufficient_data: false,
  }
}

describe('TacticalNerWidget', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders ModernBERT sequence classes, confidence scores, noise count, RIDs, and Time tab', () => {
    render(
      <MemoryRouter>
        <TacticalNerWidget data={sampleData()} dateFrom="2026-12-06" dateTo="2026-12-06" />
      </MemoryRouter>,
    )

    expect(screen.getByText('91% avg conf')).toBeInTheDocument()
    expect(screen.getByText('2 noise filtered')).toBeInTheDocument()
    expect(screen.getByText('10 classified')).toBeInTheDocument()
    expect(screen.getByText('ModernBERT Multi-Task')).toBeInTheDocument()
    expect(screen.getByText('INIT DISP')).toBeInTheDocument()
    expect(screen.getByText('94%')).toBeInTheDocument()
    expect(screen.getByText('RID Car 42 (49004)')).toBeInTheDocument()

    // Clicking a ModernBERT sequence class pill jumps to classifications workbench filtered by class
    fireEvent.click(screen.getByRole('button', { name: /INIT DISP/i }))
    expect(navigateMock).toHaveBeenCalledWith('/data/classifications?seq_label=INITIAL_DISPATCH')

    // Clicking correlated RID pill navigates directly to radio_id search without triggering entity click
    fireEvent.click(screen.getByRole('button', { name: 'RID Car 42 (49004)' }))
    expect(navigateMock).toHaveBeenCalledWith(
      '/search?date_from=2026-12-06&date_to=2026-12-06&radio_id=49004',
    )

    // Switching to Time tab shows extracted TIME entities
    fireEvent.click(screen.getByRole('button', { name: /Time/i }))
    expect(screen.getByText('14:30')).toBeInTheDocument()
  })
})
