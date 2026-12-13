import './configureMonaco'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import Editor, { type OnMount } from '@monaco-editor/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuth } from '@/context/AuthContext'
import { useToast } from '@/context/ToastContext'
import { settingsApi } from '@/lib/settings'
import { errorMessage } from '@/types/api'
import { MetadataSettingsPanel } from './MetadataSettingsPanel'
import { NotificationsSettingsPanel } from './NotificationsSettingsPanel'
import { StorageSettingsPanel } from './StorageSettingsPanel'
import { UsersSettingsPanel } from './UsersSettingsPanel'

export function SettingsPage() {
  const { user } = useAuth()
  const { addToast } = useToast()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const isAdmin = user?.is_admin === true

  const rawTab = searchParams.get('tab')
  const activeTab: 'config' | 'metadata' | 'storage' | 'notifications' | 'users' =
    rawTab === 'metadata' ||
    rawTab === 'storage' ||
    rawTab === 'notifications' ||
    rawTab === 'users'
      ? rawTab
      : 'config'
  const setActiveTab = (
    tab: 'config' | 'metadata' | 'storage' | 'notifications' | 'users',
  ) => {
    const next = new URLSearchParams(searchParams)
    if (tab === 'config') next.delete('tab')
    else next.set('tab', tab)
    setSearchParams(next, { replace: true })
  }

  const [yaml, setYaml] = useState<string>('')
  const [editorHeight, setEditorHeight] = useState<number>(480)
  const editorSizeSubRef = useRef<{ dispose: () => void } | null>(null)
  const [needsRestart, setNeedsRestart] = useState(false)
  const [statusBanner, setStatusBanner] = useState<{
    message: string
    variant: 'success' | 'error' | 'warning'
  } | null>(null)

  const configQuery = useQuery({
    queryKey: ['settings-config'],
    queryFn: () => settingsApi.getConfig(),
    staleTime: 60_000,
  })

  useEffect(() => {
    if (configQuery.data?.content != null) {
      setYaml(configQuery.data.content)
    }
  }, [configQuery.data?.content])

  useEffect(() => {
    if (!statusBanner) return
    const t = window.setTimeout(() => setStatusBanner(null), 5000)
    return () => window.clearTimeout(t)
  }, [statusBanner])

  useEffect(() => {
    return () => {
      editorSizeSubRef.current?.dispose()
      editorSizeSubRef.current = null
    }
  }, [])

  const handleEditorMount = useCallback<OnMount>((editor) => {
    const syncHeight = () => {
      const nextHeight = Math.max(360, Math.ceil(editor.getContentHeight()) + 16)
      setEditorHeight(nextHeight)
    }
    editorSizeSubRef.current?.dispose()
    editorSizeSubRef.current = editor.onDidContentSizeChange(syncHeight)
    syncHeight()
  }, [])

  const [autoRestart, setAutoRestart] = useState(true)

  const saveMutation = useMutation({
    mutationFn: (restart: boolean) => settingsApi.saveConfig(yaml, restart),
    onSuccess: (r) => {
      setStatusBanner({ message: r.message, variant: r.restarting ? 'warning' : 'success' })
      setNeedsRestart(!r.restarting)
      void queryClient.invalidateQueries({ queryKey: ['settings-config'] })
      void queryClient.invalidateQueries({ queryKey: ['events-rate-limit-status'] })
      addToast(r.restarting ? 'Configuration saved. Restarting ScanScribe…' : 'Configuration saved', r.restarting ? 'warning' : 'success')
      if (r.restarting) {
        window.setTimeout(() => window.location.reload(), 3500)
      }
    },
    onError: (e: unknown) => {
      const msg = errorMessage(e, 'Failed to save config')
      setStatusBanner({ message: msg, variant: 'error' })
      addToast(msg, 'error')
    },
  })

  const restartMutation = useMutation({
    mutationFn: () => settingsApi.restart(),
    onSuccess: () => {
      setStatusBanner({ message: 'Application is restarting…', variant: 'warning' })
      addToast('Restart signal sent', 'warning')
      window.setTimeout(() => window.location.reload(), 3000)
    },
    onError: (e: unknown) => {
      const msg = errorMessage(e, 'Restart failed')
      setStatusBanner({ message: msg, variant: 'error' })
      addToast(msg, 'error')
    },
  })

  const reloadFromDisk = useCallback(async () => {
    if (!window.confirm('Reload config.yml from disk? Unsaved editor changes will be lost.')) return
    try {
      const fresh = await settingsApi.getConfig()
      setYaml(fresh.content)
      setNeedsRestart(false)
      setStatusBanner({ message: 'Config reloaded from disk', variant: 'success' })
    } catch (e) {
      setStatusBanner({
        message: errorMessage(e, 'Failed to reload config'),
        variant: 'error',
      })
    }
  }, [])

  const downloadBackup = useCallback(() => {
    const blob = new Blob([yaml], { type: 'text/yaml' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `config-backup-${new Date().toISOString().split('T')[0]}.yml`
    a.click()
    URL.revokeObjectURL(url)
    addToast('Config downloaded', 'success')
  }, [yaml, addToast])

  const onSave = () => {
    saveMutation.mutate(autoRestart)
  }

  const onRestart = () => {
    if (
      !window.confirm(
        'Restart ScanScribe to apply configuration changes?\n\nThe application will be unavailable for a few seconds.',
      )
    ) {
      return
    }
    restartMutation.mutate()
  }

  const bannerClass =
    statusBanner?.variant === 'success'
      ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
      : statusBanner?.variant === 'error'
        ? 'border-red-500/30 bg-red-500/10 text-red-300'
        : 'border-amber-500/30 bg-amber-500/10 text-amber-200'

  return (
    <div className="ss-settings-page flex w-full flex-col gap-4">
      <div className="flex flex-wrap items-center gap-1 border-b border-white/10 pb-2" role="tablist" aria-label="Settings sections">
        {(
          [
            ['config', 'Configuration (YAML)'],
            ['metadata', 'File Metadata & Unit IDs'],
            ['storage', 'Storage & Retention'],
            ['notifications', 'Notifications'],
            ['users', 'Users & Access'],
          ] as const
        ).map(([tabKey, tabLabel]) => {
          const selected = activeTab === tabKey
          return (
            <button
              key={tabKey}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setActiveTab(tabKey)}
              className={`rounded-sm border px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
                selected
                  ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-100'
                  : 'border-transparent text-slate-400 hover:bg-white/[0.04] hover:text-slate-200'
              }`}
            >
              {tabLabel}
            </button>
          )
        })}
        <Link
          to="/onboarding"
          className="ml-auto rounded-sm border border-white/10 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-indigo-500/50 hover:text-white"
        >
          Run Setup Wizard
        </Link>
      </div>

      {activeTab === 'config' && (
      <section className="ss-settings-panel flex flex-col rounded-xl border border-white/10 bg-white/[0.02] p-4">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="ss-db-title mb-0">Configuration editor</h1>
          <p className="mt-1 text-sm text-gray-500">Editing: config.yml</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-gray-400 cursor-pointer select-none">
            <input
              type="checkbox"
              className="rounded border-white/20 bg-black/40 text-amber-500 focus:ring-amber-500/50"
              checked={autoRestart}
              onChange={(e) => setAutoRestart(e.target.checked)}
            />
            <span>Auto-restart to apply</span>
          </label>
          {needsRestart && (
            <button
              type="button"
              className="ss-btn-danger-soft"
              disabled={restartMutation.isPending}
              onClick={onRestart}
            >
              Restart to apply
            </button>
          )}
          <button
            type="button"
            className="ss-btn-primary"
            disabled={saveMutation.isPending || configQuery.isLoading}
            onClick={onSave}
          >
            {saveMutation.isPending ? 'Saving…' : 'Save config'}
          </button>
        </div>
      </div>

      {statusBanner && (
        <div
          className={`mb-4 rounded-lg border px-3 py-2 text-sm ${bannerClass}`}
          role="status"
        >
          {statusBanner.message}
        </div>
      )}

      {configQuery.isError && (
        <p className="ss-form-error mb-4" role="alert">
          {errorMessage(configQuery.error, 'Failed to load config.yml')}
        </p>
      )}

      <div className="ss-settings-editor-wrap min-h-[320px] overflow-hidden rounded-lg border border-white/10">
        {configQuery.isLoading ? (
          <p className="p-4 text-sm text-gray-500">Loading editor…</p>
        ) : (
          <Editor
            height={editorHeight}
            language="yaml"
            theme="vs-dark"
            value={yaml}
            onMount={handleEditorMount}
            onChange={(v) => setYaml(v ?? '')}
            options={{
              fontSize: 14,
              minimap: { enabled: false },
              scrollBeyondLastLine: false,
              wordWrap: 'on',
              tabSize: 2,
              insertSpaces: true,
              automaticLayout: true,
              overviewRulerLanes: 0,
              hideCursorInOverviewRuler: true,
              scrollbar: {
                vertical: 'hidden',
                horizontal: 'auto',
                handleMouseWheel: false,
                alwaysConsumeMouseWheel: false,
              },
            }}
          />
        )}
      </div>

      <div className="mt-4 rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-gray-500">
          <p>
            Use 2-space indentation · Changes apply after restart ·{' '}
            <kbd className="rounded border border-white/10 bg-black/30 px-1">Ctrl</kbd>+
            <kbd className="rounded border border-white/10 bg-black/30 px-1">F</kbd> to search
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="ss-ghost-sm" onClick={downloadBackup}>
              Download backup
            </button>
            <button
              type="button"
              className="ss-ghost-sm"
              onClick={() => void reloadFromDisk()}
            >
              Reload from disk
            </button>
          </div>
        </div>
      </div>
      </section>
      )}

      {activeTab === 'metadata' && <MetadataSettingsPanel />}

      {activeTab === 'storage' && <StorageSettingsPanel isAdmin={isAdmin} />}

      {activeTab === 'notifications' && <NotificationsSettingsPanel isAdmin={isAdmin} />}

      {activeTab === 'users' && <UsersSettingsPanel />}
    </div>
  )
}
