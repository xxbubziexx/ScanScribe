import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { SearchHistoryInput } from '@/components/ui/SearchHistoryInput'
import { useSearchHistory } from '@/hooks/useSearchHistory'

const TEST_KEY = 'scanscribe_search_history_test'

interface HarnessProps {
  initialValue?: string
  onCommit?: (value: string) => void
  onChangeSpy?: (value: string) => void
}

function Harness({ initialValue = '', onCommit, onChangeSpy }: HarnessProps) {
  const [value, setValue] = useState(initialValue)
  const { history, recordSearch, removeEntry, clearHistory } = useSearchHistory(TEST_KEY)

  return (
    <SearchHistoryInput
      id="test-search"
      type="search"
      value={value}
      onChange={(next) => {
        setValue(next)
        onChangeSpy?.(next)
      }}
      onCommit={onCommit}
      history={history}
      onRecordHistory={recordSearch}
      onRemoveHistory={removeEntry}
      onClearHistory={clearHistory}
      placeholder="Search…"
      ariaLabel="Search input"
    />
  )
}

describe('SearchHistoryInput and useSearchHistory', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('records queries on Enter and blur, ignores short/whitespace queries, deduplicates case-insensitively, and persists', () => {
    const onCommit = vi.fn()
    render(<Harness onCommit={onCommit} />)
    const input = screen.getByRole('combobox', { name: 'Search input' })

    // Short / whitespace ignored
    fireEvent.change(input, { target: { value: 'a' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    fireEvent.change(input, { target: { value: '   ' } })
    fireEvent.blur(input)
    expect(window.localStorage.getItem(TEST_KEY)).toBeNull()

    // Valid query via Enter
    fireEvent.change(input, { target: { value: 'structure fire' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onCommit).toHaveBeenCalledWith('structure fire')

    // Valid query via blur
    fireEvent.change(input, { target: { value: 'Engine 14' } })
    fireEvent.blur(input)

    // Case-insensitive deduplication moves entry to top
    fireEvent.change(input, { target: { value: 'Structure Fire' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    const saved = JSON.parse(window.localStorage.getItem(TEST_KEY) || '[]') as Array<{ query: string; timestamp: number }>
    expect(saved.map((entry) => entry.query)).toEqual(['Structure Fire', 'Engine 14'])
    expect(typeof saved[0].timestamp).toBe('number')
  })

  it('opens dropdown on focus only when history exists, shows full history on focus, and filters when typing', () => {
    const { unmount } = render(<Harness />)
    const emptyInput = screen.getByRole('combobox', { name: 'Search input' })
    fireEvent.focus(emptyInput)
    expect(screen.queryByRole('listbox', { name: 'Recent searches' })).not.toBeInTheDocument()
    unmount()

    window.localStorage.setItem(
      TEST_KEY,
      JSON.stringify([
        { query: 'structure fire', timestamp: Date.now() - 10_000 },
        { query: 'highway 67', timestamp: Date.now() - 120_000 },
        { query: 'medical alarm', timestamp: Date.now() - 3_600_000 },
      ]),
    )

    render(<Harness initialValue="highway 67" />)
    const input = screen.getByRole('combobox', { name: 'Search input' })

    // Focus with pre-populated input still shows all history entries
    fireEvent.focus(input)
    const listbox = screen.getByRole('listbox', { name: 'Recent searches' })
    const options = within(listbox).getAllByRole('option')
    expect(options).toHaveLength(3)

    // Typing filters live
    fireEvent.change(input, { target: { value: 'fire' } })
    const filteredOptions = within(listbox).getAllByRole('option')
    expect(filteredOptions).toHaveLength(1)
    expect(filteredOptions[0]).toHaveTextContent('structure fire')
  })

  it('selects history item via click and via ArrowDown + Enter, calling onChange and onCommit', () => {
    const onCommit = vi.fn()
    const onChangeSpy = vi.fn()
    window.localStorage.setItem(
      TEST_KEY,
      JSON.stringify([
        { query: 'structure fire', timestamp: Date.now() - 10_000 },
        { query: 'highway 67', timestamp: Date.now() - 120_000 },
      ]),
    )

    render(<Harness onCommit={onCommit} onChangeSpy={onChangeSpy} />)
    const input = screen.getByRole('combobox', { name: 'Search input' }) as HTMLInputElement

    // Select via click
    fireEvent.focus(input)
    const listbox = screen.getByRole('listbox', { name: 'Recent searches' })
    fireEvent.click(within(listbox).getByRole('option', { name: /highway 67/i }))

    expect(input.value).toBe('highway 67')
    expect(onChangeSpy).toHaveBeenCalledWith('highway 67')
    expect(onCommit).toHaveBeenCalledWith('highway 67')
    expect(screen.queryByRole('listbox', { name: 'Recent searches' })).not.toBeInTheDocument()

    // Now 'highway 67' is on top; ArrowDown -> index 0 ('highway 67'), ArrowDown -> index 1 ('structure fire')
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(input.value).toBe('structure fire')
    expect(onCommit).toHaveBeenLastCalledWith('structure fire')
    expect(screen.queryByRole('listbox', { name: 'Recent searches' })).not.toBeInTheDocument()
  })

  it('removes an individual history entry and clears all history', () => {
    window.localStorage.setItem(
      TEST_KEY,
      JSON.stringify([
        { query: 'alpha', timestamp: Date.now() - 10_000 },
        { query: 'bravo', timestamp: Date.now() - 20_000 },
      ]),
    )

    render(<Harness />)
    const input = screen.getByRole('combobox', { name: 'Search input' })
    fireEvent.focus(input)

    // Remove one entry
    fireEvent.click(screen.getByRole('button', { name: 'Remove "alpha" from search history' }))
    const listbox = screen.getByRole('listbox', { name: 'Recent searches' })
    expect(within(listbox).getAllByRole('option')).toHaveLength(1)
    expect(within(listbox).queryByText('alpha')).not.toBeInTheDocument()
    expect(within(listbox).getByText('bravo')).toBeInTheDocument()

    // Clear all
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    expect(screen.queryByRole('listbox', { name: 'Recent searches' })).not.toBeInTheDocument()
    expect(window.localStorage.getItem(TEST_KEY)).toBeNull()
  })
})
