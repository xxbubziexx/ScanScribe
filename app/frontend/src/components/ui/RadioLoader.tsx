interface RadioLoaderProps {
  label?: string
  /** Pixel height of the radio graphic. */
  size?: number
}

/** Handheld radio with signal waves beaconing upward from its antenna; used as the buffering indicator. */
export function RadioLoader({ label = 'Loading', size = 120 }: RadioLoaderProps) {
  return (
    <div className="ss-radio-loader" role="status" aria-live="polite">
      <svg
        viewBox="0 0 100 124"
        width={(size * 100) / 124}
        height={size}
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        {/* Waves: concentric arcs centered on the antenna tip, bulging upward */}
        <g stroke="#818cf8" strokeWidth="3">
          <path className="ss-radio-wave ss-radio-wave--1" d="M52.9 20.9A10 10 0 0 1 67.1 20.9" />
          <path className="ss-radio-wave ss-radio-wave--2" d="M47.3 15.3A18 18 0 0 1 72.7 15.3" />
          <path className="ss-radio-wave ss-radio-wave--3" d="M41.6 9.6A26 26 0 0 1 78.4 9.6" />
        </g>

        {/* Antenna */}
        <rect x="56" y="30" width="8" height="24" rx="2" fill="#2a2d3a" stroke="#9ca3af" strokeWidth="2.5" />

        {/* Channel knob */}
        <rect x="36" y="46" width="8" height="8" rx="1.5" fill="#2a2d3a" stroke="#9ca3af" strokeWidth="2" />

        {/* Push-to-talk side button */}
        <rect x="24" y="68" width="6" height="18" rx="1.5" fill="#2a2d3a" stroke="#9ca3af" strokeWidth="2" />

        {/* Body */}
        <rect x="30" y="52" width="40" height="68" rx="5" fill="#1a1d27" stroke="#6366f1" strokeWidth="3" />

        {/* Status LED */}
        <circle className="ss-radio-led" cx="64" cy="60" r="2.5" fill="#4ade80" />

        {/* Speaker grille */}
        <g stroke="#6366f1" strokeWidth="2.5">
          <path d="M38 62 H56" />
          <path d="M38 69 H56" />
          <path d="M38 76 H56" />
        </g>

        {/* Display */}
        <rect x="38" y="83" width="24" height="12" rx="2" fill="#0f1117" stroke="#2a2d3a" strokeWidth="2" />
        <path d="M42 89 H58" stroke="#fbbf24" strokeWidth="2" />

        {/* Keypad */}
        <g fill="#9ca3af">
          <circle cx="42" cy="103" r="1.8" />
          <circle cx="50" cy="103" r="1.8" />
          <circle cx="58" cy="103" r="1.8" />
          <circle cx="42" cy="111" r="1.8" />
          <circle cx="50" cy="111" r="1.8" />
          <circle cx="58" cy="111" r="1.8" />
        </g>
      </svg>
      <span className="ss-radio-loader-label">
        {label}
        <span className="ss-radio-dots" aria-hidden="true">
          <span>.</span>
          <span>.</span>
          <span>.</span>
        </span>
      </span>
    </div>
  )
}
