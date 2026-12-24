import { ApiError } from '@/types/api'

export type ExportFormat = 'CSV' | 'ZIP'
export type ExportPhase =
  | 'preparing'
  | 'downloading'
  | 'saving'
  | 'complete'
  | 'error'
  | 'cancelled'

export interface ExportJob {
  id: string
  label: string
  format: ExportFormat
  phase: ExportPhase
  startedAt: number
  finishedAt: number | null
  loadedBytes: number
  totalBytes: number | null
  bytesPerSecond: number
  filename: string | null
  summary: string | null
  error: string | null
  cancellable: boolean
}

export class ExportCancelledError extends Error {
  constructor(message = 'Export cancelled') {
    super(message)
    this.name = 'ExportCancelledError'
  }
}

export function isExportCancelledError(err: unknown): boolean {
  if (err instanceof ExportCancelledError) return true
  if (err instanceof Error && err.name === 'ExportCancelledError') return true
  return false
}

type Listener = () => void

const COMPLETE_AUTO_DISMISS_MS = 6000
const CANCEL_AUTO_DISMISS_MS = 3500
const PROGRESS_THROTTLE_MS = 60

let jobs: ExportJob[] = []
let seq = 0
const listeners = new Set<Listener>()
const controllers = new Map<string, AbortController>()
const dismissTimers = new Map<string, number>()

function emit(): void {
  for (const listener of listeners) {
    listener()
  }
}

function clearDismissTimer(id: string): void {
  const timer = dismissTimers.get(id)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    dismissTimers.delete(id)
  }
}

function scheduleDismiss(id: string, delayMs: number): void {
  clearDismissTimer(id)
  const timer = window.setTimeout(() => {
    dismissTimers.delete(id)
    exportTracker.dismissJob(id)
  }, delayMs)
  dismissTimers.set(id, timer)
}

function patchJob(id: string, patch: Partial<ExportJob>): void {
  let changed = false
  const next = jobs.map((job) => {
    if (job.id !== id) return job
    changed = true
    return { ...job, ...patch }
  })
  if (!changed) return
  jobs = next
  emit()
}

export const exportTracker = {
  subscribe(listener: Listener): () => void {
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
    }
  },

  getSnapshot(): ExportJob[] {
    return jobs
  },

  startJob(args: {
    label: string
    format: ExportFormat
    controller?: AbortController
    summary?: string | null
  }): string {
    const id = `export-${++seq}`
    const job: ExportJob = {
      id,
      label: args.label,
      format: args.format,
      phase: 'preparing',
      startedAt: Date.now(),
      finishedAt: null,
      loadedBytes: 0,
      totalBytes: null,
      bytesPerSecond: 0,
      filename: null,
      summary: args.summary ?? null,
      error: null,
      cancellable: Boolean(args.controller),
    }
    if (args.controller) {
      controllers.set(id, args.controller)
    }
    jobs = [...jobs, job]
    emit()
    return id
  },

  updateJob(id: string, patch: Partial<ExportJob>): void {
    patchJob(id, patch)
  },

  completeJob(
    id: string,
    info: { filename?: string | null; bytes?: number; summary?: string | null },
  ): void {
    controllers.delete(id)
    const now = Date.now()
    const current = jobs.find((j) => j.id === id)
    if (!current) return
    const loaded = info.bytes ?? current.loadedBytes
    const total = current.totalBytes ?? (info.bytes !== undefined ? info.bytes : null)
    patchJob(id, {
      phase: 'complete',
      finishedAt: now,
      loadedBytes: loaded,
      totalBytes: total,
      filename: info.filename !== undefined ? info.filename : current.filename,
      summary: info.summary !== undefined ? info.summary : current.summary,
      cancellable: false,
      error: null,
    })
    scheduleDismiss(id, COMPLETE_AUTO_DISMISS_MS)
  },

  failJob(id: string, error: string): void {
    controllers.delete(id)
    clearDismissTimer(id)
    patchJob(id, {
      phase: 'error',
      finishedAt: Date.now(),
      error,
      cancellable: false,
    })
  },

  cancelJob(id: string): void {
    const controller = controllers.get(id)
    if (controller) {
      controllers.delete(id)
      controller.abort()
    }
    const current = jobs.find((j) => j.id === id)
    if (!current || current.phase === 'cancelled' || current.phase === 'complete') return
    patchJob(id, {
      phase: 'cancelled',
      finishedAt: Date.now(),
      cancellable: false,
      error: null,
    })
    scheduleDismiss(id, CANCEL_AUTO_DISMISS_MS)
  },

  dismissJob(id: string): void {
    clearDismissTimer(id)
    controllers.delete(id)
    const next = jobs.filter((j) => j.id !== id)
    if (next.length === jobs.length) return
    jobs = next
    emit()
  },

  reset(): void {
    for (const timer of dismissTimers.values()) {
      window.clearTimeout(timer)
    }
    dismissTimers.clear()
    for (const controller of controllers.values()) {
      controller.abort()
    }
    controllers.clear()
    if (jobs.length > 0) {
      jobs = []
      emit()
    }
  },
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export function parseContentDispositionFilename(
  header: string | null,
  fallback: string,
): string {
  if (!header) return fallback
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(header)
  if (!match?.[1]) return fallback
  const cleaned = match[1].replace(/["']/g, '').trim()
  try {
    return decodeURIComponent(cleaned) || fallback
  } catch {
    return cleaned || fallback
  }
}

async function parseFetchError(res: Response): Promise<ApiError> {
  let detail = `${res.status} ${res.statusText}`
  try {
    const body: unknown = await res.json()
    if (body && typeof body === 'object' && 'detail' in body) {
      const d = (body as { detail: unknown }).detail
      detail = typeof d === 'string' ? d : String(d)
    }
  } catch {
    // ignore JSON parse errors
  }
  if (res.status === 401) {
    localStorage.removeItem('access_token')
    localStorage.removeItem('username')
  }
  return new ApiError(detail, res.status)
}

export interface StreamTrackedDownloadArgs {
  url: string
  init?: RequestInit
  label: string
  format: ExportFormat
  fallbackFilename: string
  mimeType: string
  initialSummary?: string | null
  buildSummary?: (res: Response, blob: Blob) => string | null
}

export async function streamTrackedDownload(
  args: StreamTrackedDownloadArgs,
): Promise<{ res: Response; blob: Blob; filename: string }> {
  const controller = new AbortController()
  const id = exportTracker.startJob({
    label: args.label,
    format: args.format,
    controller,
    summary: args.initialSummary ?? null,
  })

  try {
    const res = await fetch(args.url, {
      ...args.init,
      signal: controller.signal,
    })

    if (!res.ok) {
      const apiErr = await parseFetchError(res)
      exportTracker.failJob(id, apiErr.message)
      throw apiErr
    }

    const lenRaw = res.headers.get('Content-Length')
    const parsedLen = lenRaw ? Number.parseInt(lenRaw, 10) : NaN
    const totalBytes = Number.isFinite(parsedLen) && parsedLen > 0 ? parsedLen : null
    const filename = parseContentDispositionFilename(
      res.headers.get('Content-Disposition'),
      args.fallbackFilename,
    )

    const transferStart = Date.now()
    exportTracker.updateJob(id, {
      phase: 'downloading',
      filename,
      totalBytes,
      loadedBytes: 0,
      bytesPerSecond: 0,
    })

    let blob: Blob
    if (res.body && typeof res.body.getReader === 'function') {
      const reader = res.body.getReader()
      const chunks: BlobPart[] = []
      let loadedBytes = 0
      let lastReportAt = 0

      try {
        while (true) {
          const { done, value } = await reader.read()
          if (done) break
          if (value && value.byteLength > 0) {
            chunks.push(value)
            loadedBytes += value.byteLength
            const now = Date.now()
            if (lastReportAt === 0 || now - lastReportAt >= PROGRESS_THROTTLE_MS) {
              const elapsedSec = Math.max(0.05, (now - transferStart) / 1000)
              exportTracker.updateJob(id, {
                loadedBytes,
                bytesPerSecond: loadedBytes / elapsedSec,
              })
              lastReportAt = now
            }
          }
        }
      } finally {
        reader.releaseLock()
      }

      const elapsedSec = Math.max(0.05, (Date.now() - transferStart) / 1000)
      exportTracker.updateJob(id, {
        loadedBytes,
        bytesPerSecond: loadedBytes / elapsedSec,
      })
      blob = new Blob(chunks, { type: args.mimeType })
    } else {
      blob = await res.blob()
      const elapsedSec = Math.max(0.05, (Date.now() - transferStart) / 1000)
      exportTracker.updateJob(id, {
        loadedBytes: blob.size,
        totalBytes: totalBytes ?? (blob.size > 0 ? blob.size : null),
        bytesPerSecond: blob.size / elapsedSec,
      })
    }

    if (controller.signal.aborted) {
      exportTracker.cancelJob(id)
      throw new ExportCancelledError()
    }

    exportTracker.updateJob(id, {
      phase: 'saving',
      cancellable: false,
      loadedBytes: blob.size,
      totalBytes: totalBytes ?? (blob.size > 0 ? blob.size : null),
    })

    triggerBlobDownload(blob, filename)
    const summary = args.buildSummary?.(res, blob) ?? null
    exportTracker.completeJob(id, {
      filename,
      bytes: blob.size,
      summary,
    })

    return { res, blob, filename }
  } catch (err) {
    if (
      controller.signal.aborted ||
      isExportCancelledError(err) ||
      (err instanceof DOMException && err.name === 'AbortError')
    ) {
      exportTracker.cancelJob(id)
      throw new ExportCancelledError()
    }
    const existing = exportTracker.getSnapshot().find((j) => j.id === id)
    if (existing && existing.phase !== 'error') {
      const msg = err instanceof Error ? err.message : 'Export failed'
      exportTracker.failJob(id, msg)
    }
    throw err
  }
}
