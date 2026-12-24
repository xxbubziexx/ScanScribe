import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { ExportStatusDock } from '@/components/ui/ExportStatusDock'
import {
  exportTracker,
  isExportCancelledError,
  streamTrackedDownload,
} from '@/lib/exportTracker'

describe('ExportStatusDock and streamTrackedDownload', () => {
  const originalCreateObjectURL = URL.createObjectURL
  const originalRevokeObjectURL = URL.revokeObjectURL
  const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})

  beforeEach(() => {
    exportTracker.reset()
    clickSpy.mockClear()
    URL.createObjectURL = vi.fn(() => 'blob:mock-export')
    URL.revokeObjectURL = vi.fn()
  })

  afterEach(() => {
    exportTracker.reset()
    vi.restoreAllMocks()
    URL.createObjectURL = originalCreateObjectURL
    URL.revokeObjectURL = originalRevokeObjectURL
  })

  it('streams chunks with Content-Length from preparing -> downloading -> complete', async () => {
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        streamController = controller
      },
    })

    const chunk1 = new Uint8Array(512).fill(65)
    const chunk2 = new Uint8Array(512).fill(66)

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(body, {
          status: 200,
          headers: {
            'Content-Type': 'text/csv; charset=utf-8',
            'Content-Length': '1024',
            'Content-Disposition': 'attachment; filename="scanscribe_logs.csv"',
            'X-Export-Count': '42',
          },
        }),
      ),
    )

    render(<ExportStatusDock />)

    let promise!: Promise<{ res: Response; blob: Blob; filename: string }>
    act(() => {
      promise = streamTrackedDownload({
        url: '/api/logs/export',
        label: 'Transmissions CSV',
        format: 'CSV',
        fallbackFilename: 'scanscribe_logs.csv',
        mimeType: 'text/csv; charset=utf-8',
        buildSummary: (res) => `${res.headers.get('X-Export-Count')} rows`,
      })
    })

    // First chunk -> 50% determinate progress
    await act(async () => {
      streamController!.enqueue(chunk1)
      await Promise.resolve()
    })

    const progress = await screen.findByRole('progressbar', { name: 'Transmissions CSV' })
    await waitFor(() => {
      expect(progress).toHaveAttribute('aria-valuenow', '50')
    })
    expect(screen.getByText(/50%/)).toBeInTheDocument()

    // Finish stream
    await act(async () => {
      streamController!.enqueue(chunk2)
      streamController!.close()
      await promise
    })

    expect(progress).toHaveAttribute('aria-valuenow', '100')
    expect(screen.getByText(/42 rows/)).toBeInTheDocument()
    expect(screen.getByText(/scanscribe_logs\.csv/)).toBeInTheDocument()
    expect(clickSpy).toHaveBeenCalledTimes(1)
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-export')
  })

  it('shows indeterminate progress and received bytes when Content-Length is missing', async () => {
    let streamController: ReadableStreamDefaultController<Uint8Array> | null = null
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        streamController = controller
      },
    })

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(body, {
          status: 200,
          headers: {
            'Content-Type': 'application/zip',
            'Content-Disposition': 'attachment; filename="archive.zip"',
          },
        }),
      ),
    )

    render(<ExportStatusDock />)

    let promise!: Promise<{ res: Response; blob: Blob; filename: string }>
    act(() => {
      promise = streamTrackedDownload({
        url: '/api/settings/audio-storage/download-zip',
        label: 'Audio Archive ZIP',
        format: 'ZIP',
        fallbackFilename: 'scanscribe_audio.zip',
        mimeType: 'application/zip',
      })
    })

    await act(async () => {
      streamController!.enqueue(new Uint8Array(2048))
      await Promise.resolve()
    })

    const progress = await screen.findByRole('progressbar', { name: 'Audio Archive ZIP' })
    expect(progress).not.toHaveAttribute('aria-valuenow')
    expect(screen.getByText(/2(?:\.0)? KB received/)).toBeInTheDocument()

    await act(async () => {
      streamController!.close()
      await promise
    })

    expect(progress).toHaveAttribute('aria-valuenow', '100')
    expect(screen.getByText(/archive\.zip/)).toBeInTheDocument()
  })

  it('aborts fetch signal and displays cancelled status when clicking Cancel', async () => {
    let capturedSignal: AbortSignal | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn((_url: string, init?: RequestInit) => {
        capturedSignal = init?.signal ?? undefined
        return new Promise<Response>((_resolve, reject) => {
          capturedSignal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'))
          })
        })
      }),
    )

    render(<ExportStatusDock />)

    let caught: unknown
    const p = streamTrackedDownload({
      url: '/api/logs/export',
      label: 'Transmissions CSV',
      format: 'CSV',
      fallbackFilename: 'scanscribe_logs.csv',
      mimeType: 'text/csv; charset=utf-8',
    }).catch((err) => {
      caught = err
    })

    const cancelBtn = await screen.findByRole('button', { name: 'Cancel' })
    fireEvent.click(cancelBtn)
    await p

    expect(capturedSignal?.aborted).toBe(true)
    expect(isExportCancelledError(caught)).toBe(true)
    expect(await screen.findByText('Export cancelled')).toBeInTheDocument()
  })

  it('displays error state on HTTP failure and removes card on Dismiss', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Database busy' }), {
          status: 500,
          statusText: 'Internal Server Error',
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    )

    render(<ExportStatusDock />)

    await act(async () => {
      await expect(
        streamTrackedDownload({
          url: '/api/logs/export',
          label: 'Transmissions CSV',
          format: 'CSV',
          fallbackFilename: 'scanscribe_logs.csv',
          mimeType: 'text/csv; charset=utf-8',
        }),
      ).rejects.toThrow('Database busy')
    })

    expect(await screen.findByText('Database busy')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })
})
