import { useCallback, useEffect, useState } from 'react'

export interface SearchHistoryEntry {
  query: string
  timestamp: number
}

export const TRANSMISSIONS_SEARCH_HISTORY_KEY = 'scanscribe_search_history_transmissions'
const SYNC_EVENT_NAME = 'scanscribe-search-history-sync'

const DEFAULT_MAX_ITEMS = 15
const DEFAULT_MIN_LENGTH = 2

export interface UseSearchHistoryOptions {
  maxItems?: number
  minLength?: number
}

function readHistory(storageKey: string): SearchHistoryEntry[] {
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    const entries: SearchHistoryEntry[] = []
    for (const item of parsed) {
      if (
        item &&
        typeof item === 'object' &&
        typeof (item as SearchHistoryEntry).query === 'string' &&
        (item as SearchHistoryEntry).query.trim().length > 0 &&
        typeof (item as SearchHistoryEntry).timestamp === 'number' &&
        Number.isFinite((item as SearchHistoryEntry).timestamp)
      ) {
        entries.push({
          query: (item as SearchHistoryEntry).query.trim(),
          timestamp: (item as SearchHistoryEntry).timestamp,
        })
      }
    }
    return entries
  } catch {
    return []
  }
}

function writeHistory(storageKey: string, entries: SearchHistoryEntry[]): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(entries))
  } catch {
    // Ignore storage quota or private browsing errors
  }
}

function emitSync(storageKey: string): void {
  try {
    window.dispatchEvent(new CustomEvent(SYNC_EVENT_NAME, { detail: { key: storageKey } }))
  } catch {
    // Ignore environments without CustomEvent support
  }
}

export function useSearchHistory(
  storageKey: string = TRANSMISSIONS_SEARCH_HISTORY_KEY,
  options?: UseSearchHistoryOptions,
) {
  const maxItems = options?.maxItems ?? DEFAULT_MAX_ITEMS
  const minLength = options?.minLength ?? DEFAULT_MIN_LENGTH

  const [history, setHistory] = useState<SearchHistoryEntry[]>(() => readHistory(storageKey))

  useEffect(() => {
    setHistory(readHistory(storageKey))
  }, [storageKey])

  useEffect(() => {
    const handleStorage = (e: StorageEvent) => {
      if (e.key === storageKey || e.key === null) {
        setHistory(readHistory(storageKey))
      }
    }
    const handleSync = (e: Event) => {
      const detail = (e as CustomEvent<{ key?: string }>).detail
      if (detail?.key === storageKey) {
        setHistory(readHistory(storageKey))
      }
    }
    window.addEventListener('storage', handleStorage)
    window.addEventListener(SYNC_EVENT_NAME, handleSync)
    return () => {
      window.removeEventListener('storage', handleStorage)
      window.removeEventListener(SYNC_EVENT_NAME, handleSync)
    }
  }, [storageKey])

  const recordSearch = useCallback(
    (raw: string) => {
      const trimmed = raw.trim()
      if (trimmed.length < minLength) return
      const lower = trimmed.toLowerCase()
      const current = readHistory(storageKey)
      const next: SearchHistoryEntry[] = [
        { query: trimmed, timestamp: Date.now() },
        ...current.filter((item) => item.query.toLowerCase() !== lower),
      ].slice(0, maxItems)
      writeHistory(storageKey, next)
      setHistory(next)
      emitSync(storageKey)
    },
    [maxItems, minLength, storageKey],
  )

  const removeEntry = useCallback(
    (query: string) => {
      const lower = query.trim().toLowerCase()
      const current = readHistory(storageKey)
      const next = current.filter((item) => item.query.toLowerCase() !== lower)
      writeHistory(storageKey, next)
      setHistory(next)
      emitSync(storageKey)
    },
    [storageKey],
  )

  const clearHistory = useCallback(() => {
    try {
      window.localStorage.removeItem(storageKey)
    } catch {
      // Ignore storage errors
    }
    setHistory([])
    emitSync(storageKey)
  }, [storageKey])

  return {
    history,
    recordSearch,
    removeEntry,
    clearHistory,
  }
}
