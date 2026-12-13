import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useOptionalNotifications } from '@/context/NotificationsContext'
import { useToast } from '@/context/ToastContext'
import { InfoTooltip } from '@/components/ui/InfoTooltip'
import {
  fetchNotificationConfig,
  saveNotificationConfig,
} from '@/lib/notifications'
import type {
  NotificationRuleSettings,
  NotificationSeverity,
  NotificationSettingsConfig,
} from '@/types/notifications'
import { errorMessage } from '@/types/api'

interface RuleMeta {
  id: string
  severity: NotificationSeverity
  title: string
  description: string
  audience: 'Admin only' | 'All users'
  stateful: boolean
  thresholdLabel?: string
  thresholdMin?: number
  thresholdMax?: number
  thresholdStep?: number
  defaultThreshold?: number
}

const RULE_CATALOG: readonly RuleMeta[] = [
  // Critical
  {
    id: 'disk_critical',
    severity: 'critical',
    title: 'Disk space critically low',
    description:
      'Triggers when the audio_storage/ or database volume drops below the minimum free GB threshold.',
    audience: 'Admin only',
    stateful: true,
    thresholdLabel: 'Min free (GB)',
    thresholdMin: 0.5,
    thresholdMax: 500,
    thresholdStep: 0.5,
    defaultThreshold: 2,
  },
  {
    id: 'watcher_fault',
    severity: 'critical',
    title: 'Watcher / ingest worker fault',
    description:
      'Alerts if the ingest/ file watcher stops unexpectedly (without an admin stop command) or loses access to ingest/.',
    audience: 'Admin only',
    stateful: true,
  },
  {
    id: 'cuda_oom_streak',
    severity: 'critical',
    title: 'Repeated Whisper errors / CUDA OOM streak',
    description:
      'Fires after consecutive transcription failures reach the streak threshold instead of paging on a single bad clip.',
    audience: 'Admin only',
    stateful: true,
    thresholdLabel: 'Streak count',
    thresholdMin: 1,
    thresholdMax: 50,
    thresholdStep: 1,
    defaultThreshold: 3,
  },
  {
    id: 'model_load_fail',
    severity: 'critical',
    title: 'Whisper / NER model initialization failure',
    description:
      'Alerts when configured speech or NER weights fail to initialize at startup.',
    audience: 'Admin only',
    stateful: true,
  },
  // Warning
  {
    id: 'openrouter_limit',
    severity: 'warning',
    title: 'OpenRouter rate limit active',
    description:
      'Surfaces active LLM daily/minute cooldowns and reset time in the top-right bell across all pages.',
    audience: 'Admin only',
    stateful: true,
  },
  {
    id: 'queue_backlog',
    severity: 'warning',
    title: 'Transcription queue backlog growing',
    description:
      'Alerts when pending audio files waiting in ingest/queue/ reach or exceed the threshold.',
    audience: 'Admin only',
    stateful: true,
    thresholdLabel: 'Pending files',
    thresholdMin: 1,
    thresholdMax: 5000,
    thresholdStep: 5,
    defaultThreshold: 25,
  },
  {
    id: 'feed_silence',
    severity: 'warning',
    title: 'Feed silence / stale SDR ingest',
    description:
      'Catches frozen SDRTrunk, ProScan, or Trunk Recorder feeders when the watcher is active but zero clips arrive.',
    audience: 'Admin only',
    stateful: true,
    thresholdLabel: 'Silent (hrs)',
    thresholdMin: 0.5,
    thresholdMax: 168,
    thresholdStep: 0.5,
    defaultThreshold: 4,
  },
  {
    id: 'sqlite_bloat',
    severity: 'warning',
    title: 'High reclaimable SQLite space',
    description:
      'Prompts to run Optimize Database when SQLite freelist pages plus WAL buffer exceed the threshold.',
    audience: 'Admin only',
    stateful: true,
    thresholdLabel: 'Threshold (MB)',
    thresholdMin: 10,
    thresholdMax: 10000,
    thresholdStep: 10,
    defaultThreshold: 100,
  },
  // Info
  {
    id: 'github_release',
    severity: 'info',
    title: 'New GitHub release available',
    description:
      'Startup and manual release checks against xxbubziexx/scanscribe with one-line update instructions.',
    audience: 'All users',
    stateful: false,
  },
  {
    id: 'retention_summary',
    severity: 'info',
    title: 'Retention & purge summary',
    description:
      'Posts cleanup results (or audio unlink warnings) to the Notification Bell after manual or scheduled purges.',
    audience: 'Admin only',
    stateful: false,
  },
] as const

const DEFAULT_CONFIG: NotificationSettingsConfig = {
  pin_critical_banner: true,
  auto_resolve_health: true,
  admin_only_ops_alerts: true,
  rules: Object.fromEntries(
    RULE_CATALOG.map((r) => [
      r.id,
      {
        enabled: r.id !== 'feed_silence',
        ...(r.defaultThreshold !== undefined ? { threshold: r.defaultThreshold } : {}),
      } satisfies NotificationRuleSettings,
    ]),
  ),
}

const SEVERITY_SECTION: Record<
  NotificationSeverity,
  { badge: string; label: string; heading: string; description: string }
> = {
  critical: {
    badge: 'bg-red-500/20 text-red-300 border-red-400/40',
    label: 'Critical',
    heading: 'Ingestion & Data Integrity Faults',
    description:
      'Red bell badge. Alerts immediately when disk space, file watching, or transcription workers fail.',
  },
  warning: {
    badge: 'bg-amber-500/20 text-amber-300 border-amber-400/40',
    label: 'Warning',
    heading: 'Degraded Pipeline & Maintenance',
    description:
      'Amber bell badge. Stateful operational warnings that auto-resolve once the condition clears.',
  },
  info: {
    badge: 'bg-indigo-500/20 text-indigo-300 border-indigo-400/30',
    label: 'Info',
    heading: 'Releases & Maintenance Summaries',
    description: 'Indigo bell badge. Low-noise status notifications.',
  },
}

interface NotificationsSettingsPanelProps {
  isAdmin: boolean
}

export function NotificationsSettingsPanel({ isAdmin }: NotificationsSettingsPanelProps) {
  const { addToast } = useToast()
  const queryClient = useQueryClient()
  const notifCtx = useOptionalNotifications()

  const [draft, setDraft] = useState<NotificationSettingsConfig>(DEFAULT_CONFIG)
  const [hydrated, setHydrated] = useState(false)
  const [feedback, setFeedback] = useState<{ text: string; tone: 'ok' | 'err' } | null>(null)

  const configQuery = useQuery({
    queryKey: ['notification-config'],
    queryFn: () => fetchNotificationConfig(),
    enabled: isAdmin,
    staleTime: 60_000,
  })

  useEffect(() => {
    if (!configQuery.data || hydrated) return
    setDraft({
      pin_critical_banner: configQuery.data.pin_critical_banner,
      auto_resolve_health: configQuery.data.auto_resolve_health,
      admin_only_ops_alerts: configQuery.data.admin_only_ops_alerts,
      rules: {
        ...DEFAULT_CONFIG.rules,
        ...configQuery.data.rules,
      },
    })
    setHydrated(true)
  }, [configQuery.data, hydrated])

  const saveMutation = useMutation({
    mutationFn: () => saveNotificationConfig(draft),
    onSuccess: (saved) => {
      setDraft(saved)
      setFeedback({ text: 'Notification rules and bell preferences saved.', tone: 'ok' })
      addToast('Notification settings saved', 'success')
      void queryClient.invalidateQueries({ queryKey: ['notification-config'] })
      if (notifCtx) void notifCtx.refresh()
    },
    onError: (err: unknown) => {
      const msg = errorMessage(err, 'Failed to save notification settings')
      setFeedback({ text: msg, tone: 'err' })
      addToast(msg, 'error')
    },
  })

  const updateRule = (id: string, patch: Partial<NotificationRuleSettings>) => {
    setDraft((prev) => ({
      ...prev,
      rules: {
        ...prev.rules,
        [id]: {
          ...(prev.rules[id] ?? DEFAULT_CONFIG.rules[id] ?? { enabled: true }),
          ...patch,
        },
      },
    }))
  }

  const controlsDisabled = !isAdmin || (isAdmin && configQuery.isLoading)

  return (
    <div className="flex w-full flex-col gap-4">
      {/* Bell & Banner Behavior */}
      <section className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="ss-page-h2">Bell &amp; Banner Behavior</h2>
              <InfoTooltip
                label="About Bell & Banner behavior"
                title="Severity Escalation & Auto-Clear"
                content="The top-right bell badge escalates color by highest active unread severity: red for Critical, amber for Warning, indigo for Info. Stateful alerts clear automatically once healthy when auto-clear is enabled."
              />
            </div>
            <p className="mt-1 text-xs text-gray-500">
              Configure how alerts surface in the top-right Notification Bell and across pages.
            </p>
          </div>
            <button
            type="button"
            className="ss-btn-primary"
            disabled={controlsDisabled || saveMutation.isPending}
            title={!isAdmin ? 'Admin only' : undefined}
            onClick={() => saveMutation.mutate()}
          >
            {saveMutation.isPending ? 'Saving…' : 'Save Notification Settings'}
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div className="flex items-start justify-between gap-3 rounded border border-white/10 bg-black/25 p-3">
            <div>
              <label
                htmlFor="notif-opt-critical-banner"
                className="block cursor-pointer text-sm font-medium text-gray-200"
              >
                Pin banner on Critical alerts
              </label>
              <p className="mt-0.5 text-xs text-gray-500">
                Shows a persistent red top bar whenever an unread critical alert is active.
              </p>
            </div>
            <input
              id="notif-opt-critical-banner"
              type="checkbox"
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-white/20 bg-black/40 text-indigo-500 cursor-pointer"
              checked={draft.pin_critical_banner}
              disabled={controlsDisabled}
              onChange={(e) =>
                setDraft((p) => ({ ...p, pin_critical_banner: e.target.checked }))
              }
            />
          </div>

          <div className="flex items-start justify-between gap-3 rounded border border-white/10 bg-black/25 p-3">
            <div>
              <label
                htmlFor="notif-opt-auto-resolve"
                className="block cursor-pointer text-sm font-medium text-gray-200"
              >
                Auto-clear stateful health alerts
              </label>
              <p className="mt-0.5 text-xs text-gray-500">
                Removes stateful alerts automatically once disk, queue, or cooldown metrics recover.
              </p>
            </div>
            <input
              id="notif-opt-auto-resolve"
              type="checkbox"
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-white/20 bg-black/40 text-indigo-500 cursor-pointer"
              checked={draft.auto_resolve_health}
              disabled={controlsDisabled}
              onChange={(e) =>
                setDraft((p) => ({ ...p, auto_resolve_health: e.target.checked }))
              }
            />
          </div>

          <div className="flex items-start justify-between gap-3 rounded border border-white/10 bg-black/25 p-3">
            <div>
              <label
                htmlFor="notif-opt-admin-only"
                className="block cursor-pointer text-sm font-medium text-gray-200"
              >
                Admin-only hardware &amp; ops alerts
              </label>
              <p className="mt-0.5 text-xs text-gray-500">
                Keeps disk, SQLite, CUDA, and OpenRouter alerts hidden from standard viewer accounts.
              </p>
            </div>
            <input
              id="notif-opt-admin-only"
              type="checkbox"
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-white/20 bg-black/40 text-indigo-500 cursor-pointer"
              checked={draft.admin_only_ops_alerts}
              disabled={controlsDisabled}
              onChange={(e) =>
                setDraft((p) => ({ ...p, admin_only_ops_alerts: e.target.checked }))
              }
            />
          </div>
        </div>

        {feedback && (
          <p
            className={`mt-3 text-sm ${feedback.tone === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}
            role={feedback.tone === 'err' ? 'alert' : 'status'}
          >
            {feedback.text}
          </p>
        )}
      </section>

      {/* Severity Rule Groups */}
      {(['critical', 'warning', 'info'] as const).map((severity) => {
        const meta = SEVERITY_SECTION[severity]
        const rules = RULE_CATALOG.filter((r) => r.severity === severity)

        return (
          <section
            key={severity}
            className="ss-settings-panel rounded-lg border border-white/10 bg-white/[0.02] p-5"
          >
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider ${meta.badge}`}
              >
                {meta.label}
              </span>
              <h2 className="ss-page-h2">{meta.heading}</h2>
            </div>
            <p className="mb-4 text-xs text-gray-500">{meta.description}</p>

            <div className="flex flex-col gap-2">
              {rules.map((rule) => {
                const state = draft.rules[rule.id] ??
                  DEFAULT_CONFIG.rules[rule.id] ?? {
                    enabled: true,
                    threshold: rule.defaultThreshold,
                  }

                const controlsDisabled = !isAdmin || (isAdmin && configQuery.isLoading)

  return (
                  <div
                    key={rule.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded border border-white/10 bg-black/25 px-3.5 py-3"
                  >
                    <div className="min-w-[220px] flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <label
                          htmlFor={`notif-rule-${rule.id}`}
                          className="cursor-pointer text-sm font-medium text-gray-100"
                        >
                          {rule.title}
                        </label>
                        <span className="rounded border border-white/10 px-1.5 py-0.5 text-[10px] text-gray-400">
                          {rule.audience}
                        </span>
                        {rule.stateful && (
                          <span className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-0.5 text-[10px] text-gray-400">
                            Auto-resolves
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-xs text-gray-500">{rule.description}</p>
                    </div>

                    <div className="flex items-center gap-3 shrink-0">
                      {rule.thresholdLabel && (
                        <div className="flex items-center gap-1.5">
                          <label
                            htmlFor={`notif-thresh-${rule.id}`}
                            className="text-xs text-gray-400"
                          >
                            {rule.thresholdLabel}
                          </label>
                          <input
                            id={`notif-thresh-${rule.id}`}
                            type="number"
                            min={rule.thresholdMin}
                            max={rule.thresholdMax}
                            step={rule.thresholdStep}
                            disabled={controlsDisabled}
                            value={state.threshold ?? rule.defaultThreshold ?? 0}
                            onChange={(e) => {
                              const parsed = Number.parseFloat(e.target.value)
                              if (!Number.isNaN(parsed)) {
                                updateRule(rule.id, { threshold: parsed })
                              }
                            }}
                            className="ss-input h-8 w-20 text-xs tabular-nums"
                          />
                        </div>
                      )}
                      <input
                        id={`notif-rule-${rule.id}`}
                        type="checkbox"
                        checked={state.enabled}
                        disabled={controlsDisabled}
                        onChange={(e) => updateRule(rule.id, { enabled: e.target.checked })}
                        className="h-4 w-4 rounded border-white/20 bg-black/40 text-indigo-500 cursor-pointer"
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )
      })}
    </div>
  )
}
