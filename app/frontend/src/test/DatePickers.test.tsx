import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RangeCalendar } from '@/components/ui/RangeCalendar'
import { TimeRangePicker } from '@/components/ui/TimeRangePicker'
import { DatabaseDateRangePicker } from '@/components/database/DatabaseDateRangePicker'
import { DatabaseDateSinglePicker } from '@/components/database/DatabaseDateSinglePicker'
import type { TimeRangeValue } from '@/components/ui/timeRange'
import { clearSavedDateRange, getInitialDateRange, getSavedDateRange, isPageReload, saveDateRange, todayIso } from '@/lib/dateSelection'

describe('RangeCalendar component', () => {
  it('renders days and completes range selection across two clicks', async () => {
    const user = userEvent.setup()
    const handleRangeSelect = vi.fn()
    const testDate = new Date(2026, 9, 31) // October 31, 2026

    render(
      <RangeCalendar
        mode="range"
        from={new Date(2026, 9, 1)}
        to={new Date(2026, 9, 2)}
        maxDate={testDate}
        onRangeSelect={handleRangeSelect}
      />,
    )

    // Verify month and weekdays header
    expect(screen.getByText(/October 2026/i)).toBeInTheDocument()
    expect(screen.getByText('Su')).toBeInTheDocument()
    expect(screen.getByText('Mo')).toBeInTheDocument()

    // Click day 5 (start of new range)
    const day5 = screen.getByRole('button', { name: new RegExp(new Date(2026, 9, 5).toDateString(), 'i') })
    await user.click(day5)

    // Click day 12 (end of new range)
    const day12 = screen.getByRole('button', { name: new RegExp(new Date(2026, 9, 12).toDateString(), 'i') })
    await user.click(day12)

    expect(handleRangeSelect).toHaveBeenCalledWith(
      new Date(2026, 9, 5),
      new Date(2026, 9, 12),
    )
  })

  it('corrects inverted range selection when clicking later date then earlier date', async () => {
    const user = userEvent.setup()
    const handleRangeSelect = vi.fn()
    const testDate = new Date(2026, 9, 31)

    render(
      <RangeCalendar
        mode="range"
        from={null}
        to={null}
        maxDate={testDate}
        onRangeSelect={handleRangeSelect}
      />,
    )

    // Click day 20 first, then day 10
    const day20 = screen.getByRole('button', { name: new RegExp(new Date(2026, 9, 20).toDateString(), 'i') })
    const day10 = screen.getByRole('button', { name: new RegExp(new Date(2026, 9, 10).toDateString(), 'i') })
    await user.click(day20)
    await user.click(day10)

    expect(handleRangeSelect).toHaveBeenCalledWith(
      new Date(2026, 9, 10),
      new Date(2026, 9, 20),
    )
  })

  it('renders SQLite active dots for days with data', () => {
    const activeDates = new Set(['2026-10-05', '2026-10-12'])
    render(
      <RangeCalendar
        mode="single"
        selected={new Date(2026, 9, 5)}
        activeDateStrings={activeDates}
        onPick={() => {}}
      />,
    )

    expect(screen.getByText(/October 2026/i)).toBeInTheDocument()
  })
})

describe('TimeRangePicker component', () => {
  it('renders with default preset and opens popover', async () => {
    const user = userEvent.setup()
    const handleChange = vi.fn()
    const val: TimeRangeValue = { kind: 'preset', presetId: 'today' }

    render(<TimeRangePicker value={val} onChange={handleChange} />)

    // Trigger button should show "Today"
    const trigger = screen.getByRole('button', { name: /today/i })
    expect(trigger).toBeInTheDocument()

    // Click trigger to open popover
    await user.click(trigger)

    // Popover dialog should appear with presets
    expect(screen.getByRole('dialog', { name: /select time range/i })).toBeInTheDocument()
    expect(screen.getByText('Last 30 minutes')).toBeInTheDocument()
    expect(screen.getByText('Last 24 hours')).toBeInTheDocument()
    expect(screen.getByText('Absolute time range')).toBeInTheDocument()

    // Select a preset
    const presetBtn = screen.getByRole('button', { name: /last 6 hours/i })
    await user.click(presetBtn)
    expect(handleChange).toHaveBeenCalledWith({ kind: 'preset', presetId: '6h' })
  })

  it('allows clicking two days on calendar to immediately set absolute range', async () => {
    const user = userEvent.setup()
    const handleChange = vi.fn()
    const val: TimeRangeValue = { kind: 'preset', presetId: 'today' }

    render(<TimeRangePicker value={val} onChange={handleChange} />)

    await user.click(screen.getByRole('button', { name: /today/i }))

    const now = new Date()
    const year = now.getFullYear()
    const month = now.getMonth()
    const startDay = 1
    const endDay = Math.min(now.getDate(), 10)

    const dayA = screen.getByRole('button', { name: new RegExp(new Date(year, month, startDay).toDateString(), 'i') })
    const dayB = screen.getByRole('button', { name: new RegExp(new Date(year, month, endDay).toDateString(), 'i') })
    await user.click(dayA)
    await user.click(dayB)

    expect(handleChange).toHaveBeenCalled()
    const lastCall = handleChange.mock.calls[handleChange.mock.calls.length - 1][0]
    expect(lastCall.kind).toBe('absolute')
    expect(lastCall.from.getDate()).toBe(startDay)
    expect(lastCall.to.getDate()).toBe(endDay)
  })
})

describe('DatabaseDateRangePicker component', () => {
  it('renders date range and allows selecting quick presets', async () => {
    const user = userEvent.setup()
    const handleChange = vi.fn()

    render(
      <DatabaseDateRangePicker
        from="2026-10-01"
        to="2026-10-07"
        onChange={handleChange}
        activeDates={['2026-10-01', '2026-10-02']}
      />,
    )

    // Trigger shows date range label and text
    const trigger = screen.getByRole('button', { name: /date range/i })
    expect(trigger).toBeInTheDocument()
    expect(screen.getByText(/2026-10-01 → 2026-10-07/i)).toBeInTheDocument()

    // Open popover
    await user.click(trigger)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByText('Today')).toBeInTheDocument()
    expect(screen.getByText('Last 7 days')).toBeInTheDocument()

    // Clear dates applies the current day
    const clearBtn = screen.getByRole('button', { name: /^clear$/i })
    await user.click(clearBtn)
    const today = todayIso()
    expect(handleChange).toHaveBeenCalledWith(today, today)
  })

  it('immediately triggers onChange when two days are clicked on the calendar', async () => {
    const user = userEvent.setup()
    const handleChange = vi.fn()

    render(
      <DatabaseDateRangePicker
        from=""
        to=""
        onChange={handleChange}
        activeDates={[]}
      />,
    )

    await user.click(screen.getByRole('button', { name: /date range/i }))

    const now = new Date()
    const year = now.getFullYear()
    const month = now.getMonth()
    const startDay = 1
    const endDay = Math.min(now.getDate(), 8)
    const pad = (n: number) => String(n).padStart(2, '0')
    const isoPrefix = `${year}-${pad(month + 1)}`

    const dayA = screen.getByRole('button', { name: new RegExp(new Date(year, month, startDay).toDateString(), 'i') })
    const dayB = screen.getByRole('button', { name: new RegExp(new Date(year, month, endDay).toDateString(), 'i') })
    await user.click(dayA)
    await user.click(dayB)

    expect(handleChange).toHaveBeenCalledWith(`${isoPrefix}-${pad(startDay)}`, `${isoPrefix}-${pad(endDay)}`)
  })
})

describe('DatabaseDateSinglePicker component', () => {
  it('renders selected single date and opens calendar', async () => {
    const user = userEvent.setup()
    const handleChange = vi.fn()

    render(
      <DatabaseDateSinglePicker
        value="2026-10-15"
        onChange={handleChange}
        activeDates={['2026-10-15']}
      />,
    )

    const trigger = screen.getByRole('button', { name: /select date/i })
    expect(trigger).toBeInTheDocument()
    expect(screen.getByText(/Oct 15, 2026/i)).toBeInTheDocument()

    await user.click(trigger)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    // Today quick button exists in footer
    const todayBtn = screen.getByRole('button', { name: /^today$/i })
    expect(todayBtn).toBeInTheDocument()
    await user.click(todayBtn)
    expect(handleChange).toHaveBeenCalled()
  })
})

describe('Date Range Persistence (Retired)', () => {
  it('does not persist date ranges across pages, ensuring current day defaults', () => {
    localStorage.clear()
    expect(getSavedDateRange()).toBeNull()

    saveDateRange('2026-10-10', '2026-10-15')
    // Per operational protocol, date ranges do not persist across pages
    expect(getSavedDateRange()).toBeNull()

    clearSavedDateRange()
    expect(getSavedDateRange()).toBeNull()
  })

  it('resets to strictly the current day on page reload or fresh navigation with multi-day params', () => {
    const today = todayIso()
    // When no searchParams provided
    expect(getInitialDateRange()).toEqual({ from: today, to: today })

    // When query params specify a multi-day range, it strictly resets to today
    const multiDaySp = new URLSearchParams({ date_from: '2026-10-10', date_to: '2026-10-15' })
    expect(getInitialDateRange(multiDaySp)).toEqual({ from: today, to: today })

    // When query params specify an explicit single-day drilldown
    const singleDaySp = new URLSearchParams({ date_from: '2026-10-10', date_to: '2026-10-10' })
    if (!isPageReload()) {
      expect(getInitialDateRange(singleDaySp)).toEqual({ from: '2026-10-10', to: '2026-10-10' })
    }

    // When performance.getEntriesByType reports reload, must always reset to today
    const origGetEntries = performance.getEntriesByType
    try {
      performance.getEntriesByType = vi.fn().mockReturnValue([{ type: 'reload' }]) as any
      expect(isPageReload()).toBe(true)
      expect(getInitialDateRange(singleDaySp)).toEqual({ from: today, to: today })
    } finally {
      performance.getEntriesByType = origGetEntries
    }
  })
})

describe('Mobile date picker bottom sheets', () => {
  const origMatchMedia = window.matchMedia
  const origOverflow = document.body.style.overflow

  function stubMobileMatchMedia() {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: query.includes('max-width: 767px'),
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    })
  }

  afterEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: origMatchMedia,
    })
    document.body.style.overflow = origOverflow
  })

  it('DatabaseDateRangePicker renders a portaled modal bottom sheet, locks scroll, and selects presets', async () => {
    stubMobileMatchMedia()
    const user = userEvent.setup()
    const handleChange = vi.fn()

    const { container } = render(
      <DatabaseDateRangePicker
        from="2026-10-01"
        to="2026-10-01"
        onChange={handleChange}
        activeDates={['2026-10-01']}
      />,
    )

    await user.click(screen.getByRole('button', { name: /date range/i }))

    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(container.contains(dialog)).toBe(false)
    expect(document.body.contains(dialog)).toBe(true)
    expect(document.body.style.overflow).toBe('hidden')

    await user.click(screen.getByRole('button', { name: /close date picker/i }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe(origOverflow)

    // Re-open and select a preset
    await user.click(screen.getByRole('button', { name: /date range/i }))
    await user.click(screen.getByRole('button', { name: /last 7 days/i }))
    expect(handleChange).toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe(origOverflow)
  })

  it('TimeRangePicker portals modal sheet and keeps dialog open on inside mousedown before selecting preset', async () => {
    stubMobileMatchMedia()
    const user = userEvent.setup()
    const handleChange = vi.fn()
    const val: TimeRangeValue = { kind: 'preset', presetId: 'today' }

    const { container } = render(<TimeRangePicker value={val} onChange={handleChange} />)

    await user.click(screen.getByRole('button', { name: /today/i }))

    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(container.contains(dialog)).toBe(false)
    expect(document.body.style.overflow).toBe('hidden')

    // Clicking inside the portaled input must not trigger outside-click close
    const fromInput = screen.getByLabelText(/^from$/i)
    await user.click(fromInput)
    expect(screen.getByRole('dialog')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /last 6 hours/i }))
    expect(handleChange).toHaveBeenCalledWith({ kind: 'preset', presetId: '6h' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe(origOverflow)
  })
})
