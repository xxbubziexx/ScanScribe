import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Icon } from '@/components/ui/Icon'
import type { SearchHistoryEntry } from '@/hooks/useSearchHistory'

export interface SearchHistoryInputProps {
  id?: string
  type?: 'search' | 'text'
  value: string
  onChange: (value: string) => void
  onCommit?: (value: string) => void
  history: SearchHistoryEntry[]
  onRecordHistory: (query: string) => void
  onRemoveHistory: (query: string) => void
  onClearHistory: () => void
  placeholder?: string
  ariaLabel?: string
  inputClassName?: string
  wrapperClassName?: string
  leadingIcon?: React.ReactNode
  showClearButton?: boolean
  variant?: 'workbench' | 'glass'
  autoRecordDelayMs?: number
}

function formatRelativeTime(timestamp: number): string {
  const diffMs = Date.now() - timestamp
  if (diffMs < 60_000) return 'just now'
  const diffMin = Math.floor(diffMs / 60_000)
  if (diffMin < 60) return `${diffMin}m ago`
  const diffHr = Math.floor(diffMin / 60)
  if (diffHr < 24) return `${diffHr}h ago`
  const diffDays = Math.floor(diffHr / 24)
  if (diffDays < 7) return `${diffDays}d ago`
  return new Date(timestamp).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

function highlightMatch(text: string, query: string): React.ReactNode {
  const trimmed = query.trim()
  if (!trimmed) return text
  const lowerText = text.toLowerCase()
  const lowerQuery = trimmed.toLowerCase()
  const idx = lowerText.indexOf(lowerQuery)
  if (idx === -1) return text
  return (
    <>
      {text.slice(0, idx)}
      <span className="text-indigo-300 font-medium">{text.slice(idx, idx + trimmed.length)}</span>
      {text.slice(idx + trimmed.length)}
    </>
  )
}

export function SearchHistoryInput({
  id,
  type = 'text',
  value,
  onChange,
  onCommit,
  history,
  onRecordHistory,
  onRemoveHistory,
  onClearHistory,
  placeholder,
  ariaLabel,
  inputClassName,
  wrapperClassName,
  leadingIcon,
  showClearButton = false,
  variant = 'workbench',
  autoRecordDelayMs = 1200,
}: SearchHistoryInputProps) {
  const autoId = useId()
  const listboxId = `${autoId}-history`
  const rootRef = useRef<HTMLDivElement | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const dirtyRef = useRef(false)
  const recordTimerRef = useRef<number | null>(null)

  const [open, setOpen] = useState(false)
  const [hasTypedSinceOpen, setHasTypedSinceOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)

  const clearRecordTimer = () => {
    if (recordTimerRef.current !== null) {
      window.clearTimeout(recordTimerRef.current)
      recordTimerRef.current = null
    }
  }

  // Schedule auto-recording after user stops typing so partial keystrokes are not saved.
  useEffect(() => {
    clearRecordTimer()
    if (!dirtyRef.current) return
    if (value.trim().length < 2) return
    recordTimerRef.current = window.setTimeout(() => {
      if (dirtyRef.current && value.trim().length >= 2) {
        onRecordHistory(value)
        dirtyRef.current = false
      }
      recordTimerRef.current = null
    }, autoRecordDelayMs)
    return clearRecordTimer
  }, [autoRecordDelayMs, onRecordHistory, value])

  useEffect(() => {
    if (!open) return
    const handleOutside = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false)
        setActiveIndex(-1)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
    }
  }, [open])

  const visibleItems = useMemo(() => {
    if (!hasTypedSinceOpen || !value.trim()) return history
    const lower = value.trim().toLowerCase()
    return history.filter((item) => item.query.toLowerCase().includes(lower))
  }, [hasTypedSinceOpen, history, value])

  const showDropdown = open && visibleItems.length > 0

  useEffect(() => {
    if (activeIndex >= visibleItems.length) {
      setActiveIndex(-1)
    }
  }, [activeIndex, visibleItems.length])

  const activeDescendantId =
    showDropdown && activeIndex >= 0 && activeIndex < visibleItems.length
      ? `${listboxId}-opt-${activeIndex}`
      : undefined

  const handleSelect = (query: string) => {
    clearRecordTimer()
    dirtyRef.current = false
    onRecordHistory(query)
    onChange(query)
    onCommit?.(query)
    setHasTypedSinceOpen(false)
    setActiveIndex(-1)
    setOpen(false)
  }

  const handleFocus = () => {
    setHasTypedSinceOpen(false)
    setActiveIndex(-1)
    if (history.length > 0) {
      setOpen(true)
    }
  }

  const handleClick = () => {
    if (!open && history.length > 0) {
      setHasTypedSinceOpen(false)
      setActiveIndex(-1)
      setOpen(true)
    }
  }

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const next = e.target.value
    dirtyRef.current = true
    setHasTypedSinceOpen(true)
    setActiveIndex(-1)
    onChange(next)
    if (history.length > 0) {
      setOpen(true)
    }
  }

  const handleBlur = () => {
    if (dirtyRef.current && value.trim().length >= 2) {
      clearRecordTimer()
      onRecordHistory(value)
      dirtyRef.current = false
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      if (history.length === 0) return
      e.preventDefault()
      if (!open) {
        setHasTypedSinceOpen(false)
        setOpen(true)
        setActiveIndex(0)
      } else {
        setActiveIndex((prev) => (prev + 1 < visibleItems.length ? prev + 1 : 0))
      }
      return
    }
    if (e.key === 'ArrowUp') {
      if (history.length === 0) return
      e.preventDefault()
      if (!open) {
        setHasTypedSinceOpen(false)
        setOpen(true)
        setActiveIndex(Math.max(0, visibleItems.length - 1))
      } else {
        setActiveIndex((prev) => (prev > 0 ? prev - 1 : Math.max(0, visibleItems.length - 1)))
      }
      return
    }
    if (e.key === 'Escape') {
      if (open) {
        e.preventDefault()
        setOpen(false)
        setActiveIndex(-1)
      }
      return
    }
    if (e.key === 'Enter') {
      clearRecordTimer()
      if (showDropdown && activeIndex >= 0 && activeIndex < visibleItems.length) {
        e.preventDefault()
        handleSelect(visibleItems[activeIndex].query)
        return
      }
      if (value.trim().length >= 2) {
        onRecordHistory(value)
        dirtyRef.current = false
      }
      onCommit?.(value)
      setOpen(false)
      setActiveIndex(-1)
    }
  }

  const isGlass = variant === 'glass'
  const dropdownClass = isGlass
    ? 'absolute left-0 right-0 top-full z-40 mt-1 overflow-hidden rounded-lg border border-white/10 bg-[#0e121c]/98 shadow-2xl backdrop-blur-md'
    : 'absolute left-0 right-0 top-full z-40 mt-1 overflow-hidden rounded-sm border border-[#273147] bg-[#0e121c] shadow-2xl'
  const headerClass = isGlass
    ? 'flex items-center justify-between border-b border-white/10 bg-black/40 px-3 py-1.5'
    : 'flex items-center justify-between border-b border-[#1c2334] bg-[#121726] px-2.5 py-1.5'

  return (
    <div ref={rootRef} className={`relative ${wrapperClassName ?? ''}`.trim()}>
      {leadingIcon && (
        <span className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-gray-500">
          {leadingIcon}
        </span>
      )}
      <input
        ref={inputRef}
        id={id}
        type={type}
        role="combobox"
        aria-label={ariaLabel}
        aria-autocomplete="list"
        aria-expanded={showDropdown}
        aria-controls={listboxId}
        aria-activedescendant={activeDescendantId}
        className={inputClassName}
        value={value}
        onChange={handleChange}
        onFocus={handleFocus}
        onClick={handleClick}
        onBlur={handleBlur}
        onKeyDown={handleKeyDown}
        placeholder={placeholder}
        autoComplete="off"
      />
      {showClearButton && value && (
        <button
          type="button"
          aria-label="Clear search"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            clearRecordTimer()
            dirtyRef.current = false
            onChange('')
            onCommit?.('')
            setHasTypedSinceOpen(false)
            setActiveIndex(-1)
            inputRef.current?.focus()
          }}
          className="absolute inset-y-0 right-0 flex min-w-[36px] items-center justify-center text-gray-500 hover:text-gray-300 cursor-pointer"
        >
          <Icon name="close" size={14} />
        </button>
      )}

      {showDropdown && (
        <div id={listboxId} role="listbox" aria-label="Recent searches" className={dropdownClass}>
          <div className={headerClass}>
            <span className="text-[10px] font-semibold uppercase tracking-[0.07em] text-slate-400">
              Recent searches
            </span>
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => {
                onClearHistory()
                setOpen(false)
                setActiveIndex(-1)
              }}
              className="text-[11px] font-medium text-slate-300 hover:text-white cursor-pointer"
            >
              Clear all
            </button>
          </div>
          <div className="max-h-72 overflow-y-auto p-1">
            {visibleItems.map((item, idx) => {
              const isActive = idx === activeIndex
              const isExactMatch =
                !hasTypedSinceOpen &&
                value.trim().length > 0 &&
                item.query.toLowerCase() === value.trim().toLowerCase()
              return (
                <div
                  key={item.query.toLowerCase()}
                  id={`${listboxId}-opt-${idx}`}
                  role="option"
                  aria-selected={isActive || isExactMatch}
                  onMouseDown={(e) => e.preventDefault()}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => handleSelect(item.query)}
                  className={`group flex cursor-pointer items-center justify-between gap-2 rounded-sm px-2 py-1.5 text-xs transition-colors ${
                    isGlass ? 'min-h-[40px] sm:min-h-0' : ''
                  } ${
                    isActive
                      ? 'bg-indigo-500/20 text-slate-100'
                      : isExactMatch
                        ? 'bg-indigo-500/[0.09] text-slate-100'
                        : 'text-slate-300 hover:bg-white/[0.05]'
                  }`}
                >
                  <div className="flex min-w-0 flex-1 items-center gap-2">
                    <Icon name="clock" size={12} className="shrink-0 text-slate-500" />
                    <span className="truncate" title={item.query}>
                      {hasTypedSinceOpen ? highlightMatch(item.query, value) : item.query}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <span className="font-mono text-[10px] text-slate-500">
                      {formatRelativeTime(item.timestamp)}
                    </span>
                    <button
                      type="button"
                      aria-label={`Remove "${item.query}" from search history`}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={(e) => {
                        e.stopPropagation()
                        onRemoveHistory(item.query)
                      }}
                      className="flex h-5 w-5 items-center justify-center rounded-sm text-slate-500 hover:bg-white/10 hover:text-slate-200 cursor-pointer"
                    >
                      <Icon name="close" size={12} />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}
