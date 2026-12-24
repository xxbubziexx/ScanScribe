import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react'

function fmtMmSs(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '00:00'
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function buildWavePeaks(channel: Float32Array, points = 220): number[] {
  if (!channel.length || points <= 0) return []
  const chunk = Math.max(1, Math.floor(channel.length / points))
  const out: number[] = []
  for (let i = 0; i < points; i += 1) {
    const start = i * chunk
    const end = Math.min(channel.length, start + chunk)
    let peak = 0
    for (let j = start; j < end; j += 1) {
      const v = Math.abs(channel[j] ?? 0)
      if (v > peak) peak = v
    }
    out.push(Math.min(1, peak))
  }
  return out
}

function traceWavePath(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  mid: number,
  peaks: number[],
): void {
  const samples = Math.max(120, Math.floor(w / 3))
  const step = w / Math.max(1, samples - 1)
  const amps = Array.from({ length: samples }, (_, i) => {
    const idx = Math.floor((i / Math.max(1, samples - 1)) * Math.max(0, peaks.length - 1))
    return Math.max(0, Math.min(1, peaks[idx] ?? 0))
  })

  ctx.beginPath()
  ctx.moveTo(0, mid)
  for (let i = 0; i < amps.length; i += 1) {
    const x = i * step
    const y = mid - Math.max(1.5, amps[i] * (h * 0.42))
    const prevX = (i - 1) * step
    const prevY = mid - Math.max(1.5, (amps[i - 1] ?? amps[i]) * (h * 0.42))
    const cx = i === 0 ? x : (prevX + x) / 2
    const cy = i === 0 ? y : (prevY + y) / 2
    if (i === 0) ctx.lineTo(x, y)
    else ctx.quadraticCurveTo(prevX, prevY, cx, cy)
  }
  for (let i = amps.length - 1; i >= 0; i -= 1) {
    const x = i * step
    const y = mid + Math.max(1.5, amps[i] * (h * 0.42))
    const nextX = (i + 1) * step
    const nextY = mid + Math.max(1.5, (amps[i + 1] ?? amps[i]) * (h * 0.42))
    const cx = i === amps.length - 1 ? x : (nextX + x) / 2
    const cy = i === amps.length - 1 ? y : (nextY + y) / 2
    if (i === amps.length - 1) ctx.lineTo(x, y)
    else ctx.quadraticCurveTo(nextX, nextY, cx, cy)
  }
  ctx.closePath()
}

function drawWave(
  canvas: HTMLCanvasElement,
  pct: number,
  peaks: number[],
  hoverPct: number | null = null,
): void {
  const dpr = window.devicePixelRatio || 1
  const w = canvas.clientWidth
  const h = canvas.clientHeight
  if (!w || !h) return
  canvas.width = Math.floor(w * dpr)
  canvas.height = Math.floor(h * dpr)
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const clampedPct = Math.max(0, Math.min(100, Number.isFinite(pct) ? pct : 0))
  const playX = w * (clampedPct / 100)
  const mid = h / 2

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = 'rgba(0,0,0,0.22)'
  ctx.fillRect(0, 0, w, h)

  if (playX > 0) {
    ctx.fillStyle = 'rgba(59,130,246,0.22)'
    ctx.fillRect(0, 0, playX, h)
  }

  ctx.strokeStyle = 'rgba(255,255,255,0.16)'
  ctx.lineWidth = 1
  ctx.beginPath()
  ctx.moveTo(0, mid)
  ctx.lineTo(w, mid)
  ctx.stroke()

  // Unplayed waveform pass
  ctx.save()
  ctx.beginPath()
  ctx.rect(0, 0, w, h)
  ctx.clip()
  traceWavePath(ctx, w, h, mid, peaks)
  ctx.fillStyle = 'rgba(255,255,255,0.18)'
  ctx.fill()
  ctx.restore()

  // Played waveform pass
  if (playX > 0) {
    ctx.save()
    ctx.beginPath()
    ctx.rect(0, 0, playX, h)
    ctx.clip()
    traceWavePath(ctx, w, h, mid, peaks)
    ctx.fillStyle = 'rgba(96,165,250,0.65)'
    ctx.fill()
    ctx.restore()

    // Playhead indicator
    const headX = Math.max(1, Math.min(w - 1, playX))
    ctx.fillStyle = '#60a5fa'
    ctx.fillRect(headX - 1, 0, 2, h)
  }

  // Hover guide line
  if (hoverPct !== null && Number.isFinite(hoverPct)) {
    const hoverX = Math.max(0, Math.min(w - 1, w * (Math.max(0, Math.min(100, hoverPct)) / 100)))
    ctx.fillStyle = 'rgba(255,255,255,0.45)'
    ctx.fillRect(hoverX, 0, 1, h)
  }
}

let sharedAudioContext: AudioContext | null = null

function getSharedAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null
  try {
    if (!sharedAudioContext || sharedAudioContext.state === 'closed') {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      if (AudioCtx) {
        sharedAudioContext = new AudioCtx()
      }
    }
    return sharedAudioContext
  } catch {
    return null
  }
}

export function ScAudioPlayer({ src }: { src: string }) {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const waveformRef = useRef<HTMLDivElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const rafRef = useRef<number | null>(null)
  const isScrubbingRef = useRef(false)
  const decodedDurationRef = useRef(0)
  const pendingSeekRatioRef = useRef<number | null>(null)
  const peaksRef = useRef<number[]>([])
  const hoverRatioRef = useRef<number | null>(null)
  const volumeRef = useRef(70)
  const mutedRef = useRef(false)

  const [duration, setDuration] = useState(0)
  const [time, setTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [volume, setVolume] = useState(70)
  const [muted, setMuted] = useState(false)
  const [peaks, setPeaks] = useState<number[]>([])
  const [hoverRatio, setHoverRatio] = useState<number | null>(null)
  const [isScrubbing, setIsScrubbing] = useState(false)

  peaksRef.current = peaks
  hoverRatioRef.current = hoverRatio
  volumeRef.current = volume
  mutedRef.current = muted

  const getEffectiveDuration = useCallback((): number => {
    const audio = audioRef.current
    if (audio && Number.isFinite(audio.duration) && audio.duration > 0) {
      return audio.duration
    }
    if (decodedDurationRef.current > 0) {
      return decodedDurationRef.current
    }
    return duration > 0 ? duration : 0
  }, [duration])

  const redraw = useCallback((currentTime: number, totalDuration: number, hover: number | null) => {
    if (!canvasRef.current) return
    const pct = totalDuration > 0 ? (currentTime / totalDuration) * 100 : 0
    const hoverPct = hover !== null ? hover * 100 : null
    drawWave(canvasRef.current, pct, peaksRef.current, hoverPct)
  }, [])

  useEffect(() => {
    decodedDurationRef.current = 0
    pendingSeekRatioRef.current = null
    isScrubbingRef.current = false
    setIsScrubbing(false)
    setHoverRatio(null)
    setTime(0)
    setDuration(0)
    setPlaying(false)

    const audio = new Audio(src)
    audio.preload = 'metadata'
    audio.volume = volumeRef.current / 100
    audio.muted = mutedRef.current
    audioRef.current = audio

    const cancelRaf = () => {
      if (rafRef.current != null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
    }

    const syncUi = () => {
      const hasAudioDuration = Number.isFinite(audio.duration) && audio.duration > 0
      const effDuration = hasAudioDuration ? audio.duration : decodedDurationRef.current
      const curTime = Number.isFinite(audio.currentTime) ? audio.currentTime : 0
      setDuration(effDuration)
      setTime(curTime)
      redraw(curTime, effDuration, hoverRatioRef.current)
    }

    const tick = () => {
      syncUi()
      if (!audio.paused && !audio.ended) {
        rafRef.current = requestAnimationFrame(tick)
      } else {
        rafRef.current = null
      }
    }

    const onLoadedMetadata = () => {
      if (
        pendingSeekRatioRef.current !== null &&
        Number.isFinite(audio.duration) &&
        audio.duration > 0
      ) {
        const target = Math.max(0, Math.min(audio.duration, pendingSeekRatioRef.current * audio.duration))
        pendingSeekRatioRef.current = null
        audio.currentTime = target
      }
      syncUi()
    }

    const onTimeUpdate = () => syncUi()
    const onSeeked = () => syncUi()

    const onPlayEvent = () => {
      setPlaying(true)
      cancelRaf()
      rafRef.current = requestAnimationFrame(tick)
    }

    const onPauseEvent = () => {
      setPlaying(false)
      cancelRaf()
      syncUi()
    }

    const onEndedEvent = () => {
      setPlaying(false)
      cancelRaf()
      setTime(0)
      const effDuration =
        Number.isFinite(audio.duration) && audio.duration > 0
          ? audio.duration
          : decodedDurationRef.current
      redraw(0, effDuration, hoverRatioRef.current)
    }

    const onResize = () => syncUi()

    audio.addEventListener('loadedmetadata', onLoadedMetadata)
    audio.addEventListener('timeupdate', onTimeUpdate)
    audio.addEventListener('seeked', onSeeked)
    audio.addEventListener('play', onPlayEvent)
    audio.addEventListener('pause', onPauseEvent)
    audio.addEventListener('ended', onEndedEvent)
    window.addEventListener('resize', onResize)
    syncUi()

    return () => {
      cancelRaf()
      window.removeEventListener('resize', onResize)
      audio.removeEventListener('loadedmetadata', onLoadedMetadata)
      audio.removeEventListener('timeupdate', onTimeUpdate)
      audio.removeEventListener('seeked', onSeeked)
      audio.removeEventListener('play', onPlayEvent)
      audio.removeEventListener('pause', onPauseEvent)
      audio.removeEventListener('ended', onEndedEvent)
      audio.pause()
      audio.removeAttribute('src')
      audio.load()
      if (audioRef.current === audio) {
        audioRef.current = null
      }
    }
  }, [src, redraw])

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()

    const load = async () => {
      try {
        const ctx = getSharedAudioContext()
        if (!ctx) return
        const res = await fetch(src, { signal: controller.signal })
        const buf = await res.arrayBuffer()
        const decoded = await ctx.decodeAudioData(buf)
        if (cancelled) return
        if (Number.isFinite(decoded.duration) && decoded.duration > 0) {
          decodedDurationRef.current = decoded.duration
          setDuration((prev) => (prev > 0 ? prev : decoded.duration))
        }
        const channel = decoded.getChannelData(0)
        setPeaks(buildWavePeaks(channel, 220))
      } catch {
        if (!cancelled) setPeaks([])
      }
    }

    void load()
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [src])

  useEffect(() => {
    const audio = audioRef.current
    const curTime = audio && Number.isFinite(audio.currentTime) ? audio.currentTime : time
    const effDuration = getEffectiveDuration()
    redraw(curTime, effDuration, hoverRatio)
  }, [peaks, hoverRatio, time, duration, getEffectiveDuration, redraw])

  const ratioFromClientX = (clientX: number): number => {
    const el = waveformRef.current
    if (!el) return 0
    const rect = el.getBoundingClientRect()
    if (!rect || rect.width <= 0) return 0
    return Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
  }

  const seekToRatio = (ratio: number) => {
    const clamped = Math.max(0, Math.min(1, ratio))
    const audio = audioRef.current
    if (!audio) return

    const effDuration = getEffectiveDuration()
    if (effDuration <= 0) {
      pendingSeekRatioRef.current = clamped
      return
    }

    const target = Math.max(0, Math.min(effDuration, clamped * effDuration))
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      audio.currentTime = target
      pendingSeekRatioRef.current = null
    } else {
      pendingSeekRatioRef.current = clamped
    }
    setTime(target)
    redraw(target, effDuration, hoverRatioRef.current)
  }

  const seekToTime = (seconds: number) => {
    const effDuration = getEffectiveDuration()
    if (effDuration <= 0) return
    seekToRatio(seconds / effDuration)
  }

  const onTogglePlay = () => {
    const audio = audioRef.current
    if (!audio) return
    if (audio.paused) {
      const playPromise = audio.play()
      if (playPromise !== undefined) {
        playPromise.catch((err: unknown) => {
          const errName = (err as { name?: string } | null)?.name
          if (errName !== 'AbortError') {
            setPlaying(false)
          }
        })
      }
    } else {
      audio.pause()
    }
  }

  const onStop = () => {
    const audio = audioRef.current
    if (!audio) return
    audio.pause()
    audio.currentTime = 0
    pendingSeekRatioRef.current = null
    setTime(0)
    setPlaying(false)
    redraw(0, getEffectiveDuration(), hoverRatioRef.current)
  }

  const onMute = () => {
    const audio = audioRef.current
    if (!audio) return
    const next = !muted
    setMuted(next)
    audio.muted = next
  }

  const onVolume = (n: number) => {
    setVolume(n)
    const audio = audioRef.current
    if (!audio) return
    audio.volume = n / 100
    if (n > 0 && muted) {
      setMuted(false)
      audio.muted = false
    }
  }

  const onWaveformPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return
    isScrubbingRef.current = true
    setIsScrubbing(true)
    e.currentTarget.setPointerCapture?.(e.pointerId)
    const ratio = ratioFromClientX(e.clientX)
    setHoverRatio(ratio)
    seekToRatio(ratio)
  }

  const onWaveformPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const ratio = ratioFromClientX(e.clientX)
    setHoverRatio(ratio)
    if (isScrubbingRef.current) {
      seekToRatio(ratio)
    }
  }

  const endScrub = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
      e.currentTarget.releasePointerCapture?.(e.pointerId)
    }
    if (isScrubbingRef.current) {
      isScrubbingRef.current = false
      setIsScrubbing(false)
    }
  }

  const onWaveformPointerLeave = () => {
    if (!isScrubbingRef.current) {
      setHoverRatio(null)
    }
  }

  const onWaveformKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const effDuration = getEffectiveDuration()
    const step = e.shiftKey ? 1 : 5
    switch (e.key) {
      case 'ArrowRight':
      case 'ArrowUp':
        e.preventDefault()
        seekToTime(Math.min(effDuration, time + step))
        break
      case 'ArrowLeft':
      case 'ArrowDown':
        e.preventDefault()
        seekToTime(Math.max(0, time - step))
        break
      case 'Home':
        e.preventDefault()
        seekToTime(0)
        break
      case 'End':
        e.preventDefault()
        seekToTime(effDuration)
        break
      case ' ':
        e.preventDefault()
        onTogglePlay()
        break
      default:
        break
    }
  }

  const effectiveDuration = getEffectiveDuration()
  const hoverSeconds = hoverRatio !== null ? hoverRatio * effectiveDuration : 0

  return (
    <div className="sc-audio-player-container">
      <div className="sc-audio-player">
        <div className="sc-audio-player__header">Audio</div>
        <div
          ref={waveformRef}
          className={`sc-audio-player__waveform${isScrubbing ? ' sc-audio-player__waveform--scrubbing' : ''}`}
          role="slider"
          tabIndex={0}
          aria-label="Audio playback position"
          aria-valuemin={0}
          aria-valuemax={Math.round(effectiveDuration)}
          aria-valuenow={Math.round(time)}
          aria-valuetext={`${fmtMmSs(time)} / ${fmtMmSs(effectiveDuration)}`}
          onPointerDown={onWaveformPointerDown}
          onPointerMove={onWaveformPointerMove}
          onPointerUp={endScrub}
          onPointerCancel={endScrub}
          onPointerLeave={onWaveformPointerLeave}
          onKeyDown={onWaveformKeyDown}
        >
          <canvas ref={canvasRef} />
          {hoverRatio !== null && effectiveDuration > 0 && (
            <div
              className="sc-audio-player__hover-time"
              style={{ left: `${Math.min(92, Math.max(8, hoverRatio * 100))}%` }}
            >
              {fmtMmSs(hoverSeconds)}
            </div>
          )}
        </div>
        <div className="sc-audio-player__controls">
          <button
            type="button"
            className={`sc-audio-player__btn sc-audio-player__btn--play ${playing ? 'playing' : ''}`}
            onClick={onTogglePlay}
          >
            {playing ? 'Pause' : 'Play'}
          </button>
          <button
            type="button"
            className="sc-audio-player__btn sc-audio-player__btn--stop"
            onClick={onStop}
            disabled={!playing && time <= 0}
          >
            Stop
          </button>
          <button
            type="button"
            className="sc-audio-player__btn sc-audio-player__btn--mute"
            onClick={onMute}
          >
            {muted ? 'Unmute' : 'Mute'}
          </button>
          <span className="sc-audio-player__vol-label">Vol</span>
          <div className="sc-audio-player__vol-wrap">
            <div className="sc-audio-player__vol-fill" style={{ width: `${volume}%` }} />
            <input
              type="range"
              className="sc-audio-player__vol"
              aria-label="Volume"
              min={0}
              max={100}
              value={volume}
              onChange={(e) => onVolume(Number(e.target.value))}
            />
          </div>
          <span className="sc-audio-player__time">
            {fmtMmSs(time)} / {fmtMmSs(effectiveDuration)}
          </span>
          <a className="sc-audio-player__open" href={src} target="_blank" rel="noreferrer">
            Open audio
          </a>
        </div>
      </div>
    </div>
  )
}
