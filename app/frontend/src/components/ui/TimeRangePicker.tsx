import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { useIsMobile } from '@/hooks/useAdminCapability'
import { Icon } from './Icon'
import { RangeCalendar } from './RangeCalendar'
import {
  TIME_RANGE_PRESETS,
  describeTimeRange,
  endOfDay,
  formatLocal,
  localZoneAbbr,
  parseLocal,
  resolveTimeRange,
  startOfDay,
  type TimeRangeValue,
} from './timeRange'

function CalendarIcon({ className = 'h-4 w-4' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.3"
      aria-hidden="true"
    >
      <rect x="2" y="3" width="12" height="11" rx="1.5" />
      <path d="M2 6.5h12M5.5 1.5v3M10.5 1.5v3" strokeLinecap="round" />
    </svg>
  )
}

export interface TimeRangePickerProps {
  value: TimeRangeValue
  onChange: (next: TimeRangeValue) => void
  className?: string
  disabled?: boolean
}

export function TimeRangePicker({ value, onChange, className = '', disabled }: TimeRangePickerProps) {
  const uid = useId()
  const isMobile = useIsMobile(768)
  const [open, setOpen] = useState(false)
  const [desktopAlign, setDesktopAlign] = useState<'left' | 'right'>('right')
  const rootRef = useRef<HTMLDivElement>(null)
  const popRef = useRef<HTMLDivElement>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  const zone = useMemo(() => localZoneAbbr(), [])

  const [fromText, setFromText] = useState('')
  const [toText, setToText] = useState('')
  const [error, setError] = useState<string | null>(null)

  const seedDrafts = useCallback(() => {
    const { start, end } = resolveTimeRange(value)
    setFromText(formatLocal(start))
    setToText(formatLocal(end))
    setError(null)
  }, [value])

  const toggle = () => {
    if (disabled) return
    if (!open) {
      seedDrafts()
      if (!isMobile && btnRef.current) {
        const rect = btnRef.current.getBoundingClientRect()
        if (rect.right < 760 && window.innerWidth - rect.left >= 760) {
          setDesktopAlign('left')
        } else {
          setDesktopAlign('right')
        }
      }
    }
    setOpen((o) => !o)
  }

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      const path = e.composedPath ? e.composedPath() : []
      const t = e.target as Node
      if (
        (rootRef.current && (rootRef.current.contains(t) || path.includes(rootRef.current))) ||
        (popRef.current && (popRef.current.contains(t) || path.includes(popRef.current)))
      ) {
        return
      }
      setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  useEffect(() => {
    if (!open || !isMobile) return
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prevOverflow
    }
  }, [open, isMobile])

  const draftFrom = useMemo(() => parseLocal(fromText), [fromText])
  const draftTo = useMemo(() => parseLocal(toText), [toText])

  const handleCalendarRangeSelect = (start: Date, end: Date) => {
    const fromDate = startOfDay(start)
    const toDate = endOfDay(end)
    setFromText(formatLocal(fromDate))
    setToText(formatLocal(toDate))
    setError(null)
    onChange({ kind: 'absolute', from: fromDate, to: toDate })
  }

  const handleCalendarDayPick = (day: Date) => {
    setError(null)
    setFromText(formatLocal(startOfDay(day)))
  }

  const apply = () => {
    if (!draftFrom || !draftTo) {
      setError('Use format YYYY-MM-DD HH:mm:ss')
      return
    }

    // Auto-swap if start > end
    const from = draftFrom <= draftTo ? draftFrom : draftTo
    const to = draftFrom <= draftTo ? draftTo : draftFrom

    if (to > new Date()) {
      setError('"To" cannot be in the future')
      return
    }

    onChange({ kind: 'absolute', from, to })
    setOpen(false)
  }

  const inputClass =
    'w-full rounded-md border bg-[#0c0e14] px-2.5 py-1.5 font-mono text-xs text-gray-100 outline-none transition-colors focus:border-indigo-500'

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <button
        ref={btnRef}
        type="button"
        onClick={toggle}
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={open}
        className="flex items-center gap-2 rounded-md border border-[#2b2f42] bg-[#11131c] px-3 py-2 md:py-1.5 text-xs text-gray-200 transition-colors hover:border-indigo-500/60 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
      >
        <span className="font-medium">{describeTimeRange(value)}</span>
        <span className="text-gray-500">({zone})</span>
        <CalendarIcon className="h-3.5 w-3.5 text-gray-400" />
      </button>

      {open &&
        (isMobile ? (
          createPortal(
            <div
              className="fixed inset-0 z-[100] flex items-end justify-center bg-black/70 backdrop-blur-xs"
              onClick={(e) => {
                if (e.target === e.currentTarget) setOpen(false)
              }}
            >
              <div
                ref={popRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={`${uid}-title`}
                className="w-full max-w-md max-h-[88dvh] flex flex-col overflow-hidden rounded-t-xl border-t border-x border-[#2b2f42] bg-[#141722] shadow-2xl shadow-black/80"
              >
                <div className="flex shrink-0 items-center justify-between border-b border-[#222533] px-4 py-3">
                  <div
                    id={`${uid}-title`}
                    className="flex items-center gap-2 text-sm font-semibold text-gray-100"
                  >
                    <span>Time range</span>
                    <span className="text-xs font-normal text-gray-500">({zone})</span>
                  </div>
                  <button
                    type="button"
                    aria-label="Close time picker"
                    onClick={() => setOpen(false)}
                    className="flex h-9 w-9 items-center justify-center rounded-md text-gray-400 hover:bg-white/10 hover:text-white transition cursor-pointer"
                  >
                    <Icon name="close" size={16} />
                  </button>
                </div>

                <div className="flex-1 overflow-y-auto pb-[max(0.75rem,env(safe-area-inset-bottom))]">
                  <ul className="flex flex-wrap gap-1.5 border-b border-[#222533] p-3">
                    {TIME_RANGE_PRESETS.map((p) => {
                      const selected = value.kind === 'preset' && value.presetId === p.id
                      return (
                        <li key={p.id}>
                          <button
                            type="button"
                            onClick={() => {
                              onChange({ kind: 'preset', presetId: p.id })
                              setOpen(false)
                            }}
                            className={`flex min-h-9 items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs transition-colors cursor-pointer ${
                              selected
                                ? 'border-indigo-500/60 bg-indigo-500/20 text-white font-medium'
                                : 'border-[#2b2f42] bg-[#11131c] text-gray-300 hover:bg-[#1e2333]'
                            }`}
                          >
                            <span className="whitespace-nowrap">{p.label}</span>
                            {selected && <span aria-hidden="true">&#10003;</span>}
                          </button>
                        </li>
                      )
                    })}
                  </ul>

                  <div className="border-b border-[#222533] px-1">
                    <RangeCalendar
                      mode="range"
                      from={draftFrom}
                      to={draftTo}
                      maxDate={new Date()}
                      onPick={handleCalendarDayPick}
                      onRangeSelect={handleCalendarRangeSelect}
                    />
                  </div>

                  <div className="p-3">
                    <div className="mb-2 text-xs font-semibold text-gray-200">
                      Absolute time range
                    </div>

                    <div className="mb-2.5">
                      <label
                        htmlFor="time-range-from"
                        className="mb-1 block text-xs text-gray-400"
                      >
                        From
                      </label>
                      <input
                        id="time-range-from"
                        value={fromText}
                        onChange={(e) => {
                          setError(null)
                          setFromText(e.target.value)
                        }}
                        placeholder="YYYY-MM-DD HH:mm:ss"
                        spellCheck={false}
                        className={`${inputClass} py-2 ${
                          fromText && parseLocal(fromText) === null
                            ? 'border-red-500/70'
                            : 'border-[#2b2f42]'
                        }`}
                      />
                    </div>

                    <div className="mb-2.5">
                      <label
                        htmlFor="time-range-to"
                        className="mb-1 block text-xs text-gray-400"
                      >
                        To
                      </label>
                      <input
                        id="time-range-to"
                        value={toText}
                        onChange={(e) => {
                          setError(null)
                          setToText(e.target.value)
                        }}
                        placeholder="YYYY-MM-DD HH:mm:ss"
                        spellCheck={false}
                        className={`${inputClass} py-2 ${
                          toText && parseLocal(toText) === null
                            ? 'border-red-500/70'
                            : 'border-[#2b2f42]'
                        }`}
                      />
                    </div>

                    {error && (
                      <div role="alert" className="mb-2 text-xs text-red-400">
                        {error}
                      </div>
                    )}

                    <button
                      type="button"
                      onClick={apply}
                      className="w-full min-h-10 rounded-md bg-indigo-600 py-2 text-xs font-medium text-white transition-colors hover:bg-indigo-500 cursor-pointer"
                    >
                      Apply
                    </button>

                    <p className="mt-3 text-[11px] text-gray-500">
                      Pick 2 days on the calendar to set the range, or type local datetimes above.
                    </p>
                  </div>
                </div>
              </div>
            </div>,
            document.body,
          )
        ) : (
          <div
            ref={popRef}
            role="dialog"
            aria-label="Select time range"
            className={`absolute ${desktopAlign === 'left' ? 'left-0' : 'right-0'} z-50 mt-2 flex max-w-[calc(100vw-1.5rem)] flex-row overflow-hidden rounded-xl border border-[#2b2f42] bg-[#141722] shadow-2xl shadow-black/60`}
          >
            {/* Left Column: Presets */}
            <ul className="flex w-44 shrink-0 flex-col gap-0.5 border-r border-[#222533] p-2">
              {TIME_RANGE_PRESETS.map((p) => {
                const selected = value.kind === 'preset' && value.presetId === p.id
                return (
                  <li key={p.id} className="shrink-0">
                    <button
                      type="button"
                      onClick={() => {
                        onChange({ kind: 'preset', presetId: p.id })
                        setOpen(false)
                      }}
                      className={`flex min-h-9 w-full items-center justify-between gap-3 rounded-md px-3 text-left text-xs transition-colors cursor-pointer ${
                        selected
                          ? 'bg-indigo-500/15 text-white font-medium'
                          : 'text-gray-300 hover:bg-[#1e2333]'
                      }`}
                    >
                      <span className="whitespace-nowrap">{p.label}</span>
                      {selected && <span aria-hidden="true">&#10003;</span>}
                    </button>
                  </li>
                )
              })}
            </ul>

            {/* Middle Column: Absolute Date & Time Inputs */}
            <div className="w-72 border-r border-[#222533] p-3">
              <div className="mb-2 text-xs font-semibold text-gray-200">Absolute time range</div>

              <div className="mb-2.5">
                <label
                  htmlFor="time-range-from"
                  className="mb-1 block text-xs text-gray-400"
                >
                  From
                </label>
                <input
                  id="time-range-from"
                  value={fromText}
                  onChange={(e) => {
                    setError(null)
                    setFromText(e.target.value)
                  }}
                  placeholder="YYYY-MM-DD HH:mm:ss"
                  spellCheck={false}
                  className={`${inputClass} ${
                    fromText && parseLocal(fromText) === null
                      ? 'border-red-500/70'
                      : 'border-[#2b2f42]'
                  }`}
                />
              </div>

              <div className="mb-2.5">
                <label
                  htmlFor="time-range-to"
                  className="mb-1 block text-xs text-gray-400"
                >
                  To
                </label>
                <input
                  id="time-range-to"
                  value={toText}
                  onChange={(e) => {
                    setError(null)
                    setToText(e.target.value)
                  }}
                  placeholder="YYYY-MM-DD HH:mm:ss"
                  spellCheck={false}
                  className={`${inputClass} ${
                    toText && parseLocal(toText) === null
                      ? 'border-red-500/70'
                      : 'border-[#2b2f42]'
                  }`}
                />
              </div>

              {error && (
                <div role="alert" className="mb-2 text-xs text-red-400">
                  {error}
                </div>
              )}

              <button
                type="button"
                onClick={apply}
                className="w-full rounded-md bg-indigo-600 py-1.5 text-xs font-medium text-white transition-colors hover:bg-indigo-500 cursor-pointer"
              >
                Apply
              </button>

              <p className="mt-3 text-[11px] text-gray-500">
                Pick 2 days on the calendar to set the range, or type local datetimes above.
              </p>
            </div>

            {/* Right Column: Month Range Calendar */}
            <div className="p-1">
              <RangeCalendar
                mode="range"
                from={draftFrom}
                to={draftTo}
                maxDate={new Date()}
                onPick={handleCalendarDayPick}
                onRangeSelect={handleCalendarRangeSelect}
              />
            </div>
          </div>
        ))}
    </div>
  )
}
