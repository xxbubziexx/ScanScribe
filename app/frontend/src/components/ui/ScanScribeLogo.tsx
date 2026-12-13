export type ScanScribeLogoVariant = 'badge' | 'hybrid' | 'solid' | 'mark'

interface ScanScribeLogoProps {
  variant?: ScanScribeLogoVariant
  /** Pixel height of the rendered SVG; width scales proportionally to each variant viewBox. */
  size?: number
  className?: string
}

const VIEWBOX_RATIOS: Record<ScanScribeLogoVariant, { w: number; h: number }> = {
  badge: { w: 64, h: 64 },
  hybrid: { w: 76, h: 56 },
  solid: { w: 32, h: 32 },
  mark: { w: 32, h: 52 },
}

/** Instrument-grade ScanScribe handheld scanner brand marks (variants 2A–2D). */
export function ScanScribeLogo({
  variant = 'mark',
  size = 28,
  className,
}: ScanScribeLogoProps) {
  const ratio = VIEWBOX_RATIOS[variant]
  const width = Math.round((size * ratio.w) / ratio.h)
  const height = size

  if (variant === 'badge') {
    return (
      <svg
        viewBox="0 0 64 64"
        width={width}
        height={height}
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
        focusable="false"
      >
        <rect x="2" y="2" width="60" height="60" rx="4" fill="#161922" stroke="#6366f1" strokeWidth="1.75" />
        {/* Upward beacon arcs centered above left-mounted antenna */}
        <path d="M18.2 12.2A11 11 0 0 1 33.8 12.2" stroke="#22c55e" strokeWidth="2.2" />
        <path d="M20.7 14.9A7.5 7.5 0 0 1 31.3 14.9" stroke="#6366f1" strokeWidth="2" />
        <path d="M23.2 17.6A4 4 0 0 1 28.8 17.6" stroke="#6366f1" strokeWidth="1.8" />
        {/* Antenna */}
        <rect x="24.2" y="19" width="3.6" height="9" rx="1.6" fill="#161922" stroke="#6366f1" strokeWidth="2" />
        {/* Radio chassis */}
        <rect x="20" y="27" width="24" height="29" rx="3" fill="#161922" stroke="#6366f1" strokeWidth="2.2" />
        {/* LCD screen + amber readout */}
        <rect x="23" y="30" width="18" height="7" rx="1.2" fill="#0f1117" stroke="#6366f1" strokeWidth="1.5" />
        <path d="M34 33.5 H38.5" stroke="#f59e0b" strokeWidth="2" />
        {/* Keypad grid + action key */}
        <g stroke="#6366f1" strokeWidth="1.3">
          <path d="M23 40 H33.5" />
          <path d="M23 43 H33.5" />
          <path d="M26.5 40 V43" />
          <path d="M30 40 V43" />
          <rect x="35.5" y="40" width="5.5" height="3" rx="0.8" fill="#6366f1" fillOpacity="0.35" />
        </g>
        {/* Speaker grille panel */}
        <rect x="23" y="45.5" width="18" height="7.5" rx="1.2" fill="#0f1117" stroke="#6366f1" strokeWidth="1.3" />
      </svg>
    )
  }

  if (variant === 'hybrid') {
    return (
      <svg
        viewBox="0 0 76 56"
        width={width}
        height={height}
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
        className={className}
        aria-hidden="true"
        focusable="false"
      >
        {/* Left: Handheld radio + upward beacon arcs */}
        <path d="M9.2 8.2A11 11 0 0 1 24.8 8.2" stroke="#22c55e" strokeWidth="2.2" />
        <path d="M11.7 10.9A7.5 7.5 0 0 1 22.3 10.9" stroke="#6366f1" strokeWidth="2" />
        <path d="M14.2 13.6A4 4 0 0 1 19.8 13.6" stroke="#6366f1" strokeWidth="1.8" />
        <rect x="15.2" y="15" width="3.6" height="9" rx="1.6" fill="#161922" stroke="#6366f1" strokeWidth="2" />
        <rect x="11" y="23" width="24" height="29" rx="3" fill="#161922" stroke="#6366f1" strokeWidth="2.2" />
        <rect x="14" y="26" width="18" height="7" rx="1.2" fill="#0f1117" stroke="#6366f1" strokeWidth="1.5" />
        <path d="M25 29.5 H29.5" stroke="#f59e0b" strokeWidth="2" />
        <g stroke="#6366f1" strokeWidth="1.3">
          <path d="M14 36 H24.5" />
          <path d="M14 39 H24.5" />
          <path d="M17.5 36 V39" />
          <path d="M21 36 V39" />
          <rect x="26.5" y="36" width="5.5" height="3" rx="0.8" fill="#6366f1" fillOpacity="0.35" />
        </g>
        <rect x="14" y="41.5" width="18" height="7.5" rx="1.2" fill="#0f1117" stroke="#6366f1" strokeWidth="1.3" />

        {/* Right: Live transcript lines + emerald active indicator */}
        <circle cx="42" cy="25" r="2.2" fill="#22c55e" />
        <rect x="47" y="23.2" width="19" height="3.6" rx="1.8" fill="#f8fafc" />
        <rect x="40" y="30" width="28" height="3.6" rx="1.8" fill="#94a3b8" />
        <rect x="40" y="36.8" width="22" height="3.6" rx="1.8" fill="#f8fafc" />
        <rect x="40" y="43.6" width="15" height="3.6" rx="1.8" fill="#94a3b8" />
      </svg>
    )
  }

  if (variant === 'solid') {
    return (
      <svg
        viewBox="0 0 32 32"
        width={width}
        height={height}
        fill="none"
        className={className}
        aria-hidden="true"
        focusable="false"
      >
        <path d="M6.2 4.6A7.5 7.5 0 0 1 16.8 4.6" stroke="#22c55e" strokeWidth="2.2" strokeLinecap="round" />
        <path d="M8.5 7A4.2 4.2 0 0 1 14.5 7" stroke="#6366f1" strokeWidth="2.1" strokeLinecap="round" />
        <rect x="9.8" y="8.2" width="3.4" height="7" rx="1.7" fill="#6366f1" />
        <rect x="8" y="13" width="16" height="17" rx="2.8" fill="#6366f1" />
        <rect x="11" y="15.8" width="10" height="4.8" rx="1" fill="#0f1117" />
        <rect x="16" y="17.4" width="3.8" height="1.6" rx="0.8" fill="#f59e0b" />
        <rect x="11.5" y="22.8" width="9" height="1.6" rx="0.8" fill="#0f1117" />
        <rect x="11.5" y="25.8" width="9" height="1.6" rx="0.8" fill="#0f1117" />
      </svg>
    )
  }

  // variant === 'mark' (2D compact upright handheld radio for horizontal TopNav lockup)
  return (
    <svg
      viewBox="0 0 32 52"
      width={width}
      height={height}
      fill="none"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <path d="M5.1 6.8A9 9 0 0 1 17.9 6.8" stroke="#22c55e" strokeWidth="2.1" />
      <path d="M7.2 9.1A6 6 0 0 1 15.8 9.1" stroke="#6366f1" strokeWidth="1.9" />
      <path d="M9.4 11.3A3 3 0 0 1 13.6 11.3" stroke="#6366f1" strokeWidth="1.8" />
      <rect x="10.2" y="13.5" width="2.6" height="9.5" rx="1.3" fill="#161922" stroke="#6366f1" strokeWidth="2" />
      <rect x="6" y="22.5" width="20" height="27.5" rx="2.8" fill="#161922" stroke="#6366f1" strokeWidth="2.2" />
      <rect x="9" y="26" width="14" height="6.5" rx="1.1" fill="#0f1117" stroke="#6366f1" strokeWidth="1.4" />
      <path d="M16.5 29.25 H21" stroke="#f59e0b" strokeWidth="1.8" />
      <g stroke="#6366f1" strokeWidth="1.6">
        <path d="M9.5 36.5 H22.5" />
        <path d="M9.5 41 H22.5" />
        <path d="M9.5 45.5 H22.5" />
      </g>
    </svg>
  )
}
