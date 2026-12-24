export interface SpinnerProps {
  className?: string
  size?: number
}

export function Spinner({ className = '', size = 12 }: SpinnerProps) {
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size }}
      className={`inline-block shrink-0 animate-spin rounded-full border-[1.5px] border-current border-t-transparent ${className}`.trim()}
    />
  )
}
