import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

interface WidgetInfoTooltipProps {
  title: string
  description: string
  bullets?: string[]
  align?: 'left' | 'right'
}

interface TooltipCoords {
  top: number
  left: number
  placeAbove: boolean
}

const TOOLTIP_MAX_WIDTH = 288
const VIEWPORT_MARGIN = 12

function InfoCircleIcon({ className = '' }: { className?: string }) {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 16 16"
      className={`h-3.5 w-3.5 shrink-0 ${className}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      aria-hidden="true"
    >
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 7v4.5M8 4.75v.5" strokeLinecap="round" />
    </svg>
  )
}

export function WidgetInfoTooltip({
  title,
  description,
  bullets = [],
}: WidgetInfoTooltipProps) {
  const tooltipId = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const tooltipRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [pinned, setPinned] = useState(false)
  const [coords, setCoords] = useState<TooltipCoords>({
    top: 0,
    left: VIEWPORT_MARGIN,
    placeAbove: false,
  })

  const updateCoords = useCallback(() => {
    const el = triggerRef.current
    if (!el || typeof window === 'undefined') return
    const rect = el.getBoundingClientRect()
    const vw =
      Number.isFinite(window.innerWidth) && window.innerWidth > 0 ? window.innerWidth : 1024
    const vh =
      Number.isFinite(window.innerHeight) && window.innerHeight > 0 ? window.innerHeight : 768

    const width = Math.min(TOOLTIP_MAX_WIDTH, Math.max(0, vw - VIEWPORT_MARGIN * 2))
    const maxLeft = Math.max(VIEWPORT_MARGIN, vw - width - VIEWPORT_MARGIN)
    const left = Math.min(Math.max(rect.left, VIEWPORT_MARGIN), maxLeft)
    const placeAbove = rect.bottom + 200 > vh && rect.top > 180
    const top = placeAbove ? rect.top - 8 : rect.bottom + 8
    setCoords({ top, left, placeAbove })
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
      const target = e.target as Node
      if (
        triggerRef.current?.contains(target) ||
        tooltipRef.current?.contains(target)
      ) {
        return
      }
      setPinned(false)
      setOpen(false)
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
    <div className="relative inline-flex items-center">
      <button
        ref={triggerRef}
        type="button"
        aria-label={`About ${title}`}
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
        className="flex h-6 w-6 sm:h-5 sm:w-5 items-center justify-center rounded-full text-gray-500 transition-colors hover:bg-white/5 hover:text-sky-300 focus:outline-hidden cursor-pointer"
      >
        <InfoCircleIcon />
      </button>

      {open && typeof document !== 'undefined'
        ? createPortal(
            <div
              ref={tooltipRef}
              id={tooltipId}
              role="tooltip"
              style={{
                position: 'fixed',
                top: `${coords.top}px`,
                left: `${coords.left}px`,
                transform: coords.placeAbove ? 'translateY(-100%)' : undefined,
                zIndex: 9999,
              }}
              className="w-[min(18rem,calc(100vw-1.5rem))] rounded-lg border border-sky-500/25 bg-[#0b0f17]/95 p-3 text-xs shadow-2xl shadow-black/80 backdrop-blur-md"
            >
              <div className="flex items-center gap-1.5 border-b border-gray-800/80 pb-1.5">
                <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />
                <h4 className="font-semibold tracking-wide text-sky-200">{title}</h4>
              </div>

              <p className="mt-2 leading-relaxed text-gray-300">{description}</p>

              {bullets.length > 0 && (
                <ul className="mt-2 space-y-1.5 border-t border-gray-800/60 pt-2 text-[11px] text-gray-400">
                  {bullets.map((b, i) => (
                    <li key={i} className="flex items-start gap-1.5 leading-snug">
                      <span className="mt-1 h-1 w-1 shrink-0 rounded-full bg-sky-500/60" />
                      <span>{b}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>,
            document.body,
          )
        : null}
    </div>
  )
}
