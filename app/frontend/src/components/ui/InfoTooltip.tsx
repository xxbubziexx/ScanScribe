import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

export interface InfoTooltipProps {
  label: string
  title?: string
  content: ReactNode
  className?: string
}

interface TooltipCoords {
  top: number
  left: number
  placeBelow: boolean
}

const TOOLTIP_HALF_WIDTH = 144
const VIEWPORT_MARGIN = 12

export function InfoTooltip({ label, title, content, className }: InfoTooltipProps) {
  const tooltipId = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const [open, setOpen] = useState(false)
  const [pinned, setPinned] = useState(false)
  const [coords, setCoords] = useState<TooltipCoords>({ top: 0, left: 156, placeBelow: true })

  const updateCoords = useCallback(() => {
    const el = triggerRef.current
    if (!el || typeof window === 'undefined') return
    const rect = el.getBoundingClientRect()
    const vw =
      Number.isFinite(window.innerWidth) && window.innerWidth > 0 ? window.innerWidth : 1024
    const minLeft = TOOLTIP_HALF_WIDTH + VIEWPORT_MARGIN
    const maxLeft = Math.max(minLeft, vw - TOOLTIP_HALF_WIDTH - VIEWPORT_MARGIN)
    const rawCenter = rect.left + rect.width / 2
    const left = Math.min(Math.max(rawCenter, minLeft), maxLeft)
    const placeBelow = rect.top < 150
    const top = placeBelow ? rect.bottom + 8 : rect.top - 8
    setCoords({ top, left, placeBelow })
  }, [])

  useEffect(() => {
    if (!open) return
    updateCoords()

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setPinned(false)
        setOpen(false)
      }
    }
    const handleMouseDown = (e: MouseEvent) => {
      if (triggerRef.current && !triggerRef.current.contains(e.target as Node)) {
        setPinned(false)
        setOpen(false)
      }
    }
    const handleViewportChange = () => updateCoords()

    document.addEventListener('keydown', handleKeyDown)
    document.addEventListener('mousedown', handleMouseDown)
    window.addEventListener('scroll', handleViewportChange, true)
    window.addEventListener('resize', handleViewportChange)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('mousedown', handleMouseDown)
      window.removeEventListener('scroll', handleViewportChange, true)
      window.removeEventListener('resize', handleViewportChange)
    }
  }, [open, updateCoords])

  return (
    <span className={`inline-flex items-center ${className ?? ''}`.trim()}>
      <button
        ref={triggerRef}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? tooltipId : undefined}
        onMouseEnter={() => {
          updateCoords()
          setOpen(true)
        }}
        onMouseLeave={() => {
          if (!pinned) setOpen(false)
        }}
        onFocus={() => {
          updateCoords()
          setOpen(true)
        }}
        onBlur={() => {
          if (!pinned) setOpen(false)
        }}
        onClick={(e) => {
          e.stopPropagation()
          if (pinned) {
            setPinned(false)
            setOpen(false)
          } else {
            updateCoords()
            setPinned(true)
            setOpen(true)
          }
        }}
        className="h-4 w-4 rounded-full border border-white/15 bg-white/[0.04] text-[10px] font-mono font-semibold text-slate-400 hover:border-sky-400/50 hover:bg-sky-500/15 hover:text-sky-200 focus:outline-none focus-visible:ring-1 focus-visible:ring-sky-400 cursor-help inline-flex items-center justify-center shrink-0 transition-colors"
      >
        ?
      </button>

      {open && typeof document !== 'undefined'
        ? createPortal(
            <div
              id={tooltipId}
              role="tooltip"
              style={{
                position: 'fixed',
                top: `${coords.top}px`,
                left: `${coords.left}px`,
                transform: coords.placeBelow ? 'translate(-50%, 0)' : 'translate(-50%, -100%)',
                zIndex: 9999,
              }}
              className="w-72 rounded-md border border-sky-500/30 bg-[#0d1220] px-3 py-2 text-left text-[11px] font-normal normal-case tracking-normal leading-relaxed text-slate-200 shadow-2xl pointer-events-none"
            >
              {title ? (
                <div className="mb-1 font-semibold text-sky-300">{title}</div>
              ) : null}
              <div className="text-slate-300">{content}</div>
            </div>,
            document.body,
          )
        : null}
    </span>
  )
}
