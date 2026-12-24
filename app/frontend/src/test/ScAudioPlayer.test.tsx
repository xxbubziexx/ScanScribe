import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ScAudioPlayer } from '@/components/ui/ScAudioPlayer'

class MockAudio {
  src: string
  preload = ''
  volume = 1
  muted = false
  paused = true
  ended = false
  duration = 60
  currentTime = 0
  private listeners = new Map<string, Set<EventListener>>()

  play = vi.fn(() => {
    this.paused = false
    this.emit('play')
    return Promise.resolve()
  })

  pause = vi.fn(() => {
    this.paused = true
    this.emit('pause')
  })

  load = vi.fn()

  removeAttribute = vi.fn((name: string) => {
    if (name === 'src') this.src = ''
  })

  constructor(src = '') {
    this.src = src
    lastAudio = this
  }

  addEventListener(type: string, cb: EventListener) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set())
    this.listeners.get(type)!.add(cb)
  }

  removeEventListener(type: string, cb: EventListener) {
    this.listeners.get(type)?.delete(cb)
  }

  emit(type: string) {
    this.listeners.get(type)?.forEach((cb) => cb(new Event(type)))
  }
}

let lastAudio: MockAudio

function stubWaveformRect(el: HTMLElement, width = 200, left = 100) {
  Object.defineProperty(el, 'getBoundingClientRect', {
    configurable: true,
    value: () => ({
      left,
      top: 0,
      right: left + width,
      bottom: 40,
      width,
      height: 40,
      x: left,
      y: 0,
      toJSON: () => ({}),
    }),
  })
}

describe('ScAudioPlayer scrubbing & controls', () => {
  beforeEach(() => {
    vi.stubGlobal('Audio', MockAudio)
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
    vi.stubGlobal(
      'requestAnimationFrame',
      vi.fn(() => 42),
    )
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('seeks proportionally on pointer click and displays hover timestamp', () => {
    render(<ScAudioPlayer src="/audio_storage/clip.wav" />)
    act(() => {
      lastAudio.duration = 60
      lastAudio.emit('loadedmetadata')
    })

    const slider = screen.getByRole('slider', { name: 'Audio playback position' })
    stubWaveformRect(slider, 200, 100)

    fireEvent.pointerMove(slider, { clientX: 200, pointerType: 'mouse', pointerId: 1 })
    expect(screen.getByText('00:30')).toBeInTheDocument()

    fireEvent.pointerDown(slider, { clientX: 250, button: 0, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(45, 2)
    expect(screen.getByText('00:45 / 01:00')).toBeInTheDocument()
  })

  it('continuously scrubs while dragging and clamps to [0, duration]', () => {
    render(<ScAudioPlayer src="/audio_storage/clip.wav" />)
    act(() => {
      lastAudio.duration = 40
      lastAudio.emit('loadedmetadata')
    })

    const slider = screen.getByRole('slider', { name: 'Audio playback position' })
    stubWaveformRect(slider, 200, 50)

    fireEvent.pointerDown(slider, { clientX: 150, button: 0, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(20, 2)

    fireEvent.pointerMove(slider, { clientX: 400, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(40, 2)

    fireEvent.pointerMove(slider, { clientX: 10, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(0, 2)

    fireEvent.pointerUp(slider, { clientX: 10, pointerType: 'mouse', pointerId: 1 })
    fireEvent.pointerMove(slider, { clientX: 150, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(0, 2)
  })

  it('supports keyboard seeking with Arrow keys, Home, and End', () => {
    render(<ScAudioPlayer src="/audio_storage/clip.wav" />)
    act(() => {
      lastAudio.duration = 60
      lastAudio.emit('loadedmetadata')
    })

    const slider = screen.getByRole('slider', { name: 'Audio playback position' })

    fireEvent.keyDown(slider, { key: 'ArrowRight' })
    expect(lastAudio.currentTime).toBeCloseTo(5, 2)

    fireEvent.keyDown(slider, { key: 'ArrowRight', shiftKey: true })
    expect(lastAudio.currentTime).toBeCloseTo(6, 2)

    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(lastAudio.currentTime).toBeCloseTo(1, 2)

    fireEvent.keyDown(slider, { key: 'End' })
    expect(lastAudio.currentTime).toBeCloseTo(60, 2)

    fireEvent.keyDown(slider, { key: 'Home' })
    expect(lastAudio.currentTime).toBeCloseTo(0, 2)
  })

  it('toggles Play/Pause while preserving scrubbed position and resets on Stop', async () => {
    render(<ScAudioPlayer src="/audio_storage/clip.wav" />)
    act(() => {
      lastAudio.duration = 60
      lastAudio.emit('loadedmetadata')
    })

    const slider = screen.getByRole('slider', { name: 'Audio playback position' })
    stubWaveformRect(slider, 200, 0)
    fireEvent.pointerDown(slider, { clientX: 100, button: 0, pointerType: 'mouse', pointerId: 1 })
    expect(lastAudio.currentTime).toBeCloseTo(30, 2)

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Play' }))
    })
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument()
    expect(lastAudio.currentTime).toBeCloseTo(30, 2)

    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    expect(screen.getByRole('button', { name: 'Play' })).toBeInTheDocument()
    expect(lastAudio.currentTime).toBeCloseTo(30, 2)

    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(lastAudio.currentTime).toBe(0)
    expect(screen.getByText('00:00 / 01:00')).toBeInTheDocument()
  })

  it('cleans up audio element and animation frame on unmount', async () => {
    const { unmount } = render(<ScAudioPlayer src="/audio_storage/clip.wav" />)
    const audio = lastAudio

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Play' }))
    })

    unmount()
    expect(audio.pause).toHaveBeenCalled()
    expect(audio.removeAttribute).toHaveBeenCalledWith('src')
    expect(audio.load).toHaveBeenCalled()
    expect(cancelAnimationFrame).toHaveBeenCalledWith(42)
  })
})
