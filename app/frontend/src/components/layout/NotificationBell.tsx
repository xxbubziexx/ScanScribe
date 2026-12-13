import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useOptionalNotifications } from '@/context/NotificationsContext'
import { useAdminCapability } from '@/hooks/useAdminCapability'
import type {
  NotificationSeverity,
  SystemNotification,
} from '@/types/notifications'

type SeverityFilter = 'all' | NotificationSeverity

const SEVERITY_RANK: Record<NotificationSeverity, number> = {
  critical: 0,
  warning: 1,
  info: 2,
}

const SEVERITY_BADGE: Record<NotificationSeverity, string> = {
  critical: 'bg-red-500/20 text-red-300 border-red-400/40',
  warning: 'bg-amber-500/20 text-amber-300 border-amber-400/40',
  info: 'bg-indigo-500/20 text-indigo-300 border-indigo-400/30',
}

const SEVERITY_ACCENT: Record<NotificationSeverity, string> = {
  critical: 'border-l-2 border-l-red-500 bg-red-500/[0.06]',
  warning: 'border-l-2 border-l-amber-500 bg-amber-500/[0.05]',
  info: 'border-l-2 border-l-indigo-500 bg-white/[0.04]',
}

function NotificationCard({
  item,
  onDismiss,
  onNavigate,
}: {
  item: SystemNotification
  onDismiss?: (id: string) => void
  onNavigate?: (path: string) => void
}) {
  const sev: NotificationSeverity = item.severity ?? 'info'
  const isInternalAction = Boolean(item.action_url && item.action_url.startsWith('/'))

  return (
    <div
      className={`rounded-md border p-3 ${
        item.dismissed
          ? 'border-white/5 bg-white/[0.02] opacity-70'
          : `border-white/10 ${SEVERITY_ACCENT[sev]}`
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <span
            className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${SEVERITY_BADGE[sev]}`}
          >
            {sev}
          </span>
          {item.stateful && (
            <span className="shrink-0 rounded border border-white/10 bg-black/30 px-1.5 py-0.5 text-[10px] text-gray-400">
              Stateful
            </span>
          )}
          <h4 className="truncate text-xs font-semibold text-gray-100">
            {item.title}
          </h4>
        </div>
        {!item.dismissed && item.dismissible && onDismiss && (
          <button
            type="button"
            onClick={() => onDismiss(item.id)}
            className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-gray-400 hover:bg-white/10 hover:text-white cursor-pointer"
          >
            Dismiss
          </button>
        )}
      </div>

      <p className="mt-1.5 text-xs leading-relaxed text-gray-300">
        {item.message}
      </p>

      {item.release_notes && (
        <pre className="mt-2 max-h-28 overflow-y-auto whitespace-pre-wrap rounded border border-white/10 bg-[#0b0d13] p-2 font-mono text-[11px] leading-relaxed text-gray-300">
          {item.release_notes}
        </pre>
      )}

      {(item.command_hint || item.action_url) && (
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
          {item.command_hint ? (
            <code className="rounded border border-white/10 bg-[#0b0d13] px-2 py-0.5 font-mono text-[11px] text-indigo-300">
              {item.command_hint}
            </code>
          ) : (
            <span />
          )}
          {item.action_url &&
            (isInternalAction && onNavigate ? (
              <button
                type="button"
                onClick={() => onNavigate(item.action_url!)}
                className="text-xs font-medium text-indigo-300 underline underline-offset-2 hover:text-indigo-200 cursor-pointer"
              >
                {item.action_label || 'Open'}
              </button>
            ) : (
              <a
                href={item.action_url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs font-medium text-indigo-300 underline underline-offset-2 hover:text-indigo-200"
              >
                {item.action_label || 'View Release'}
              </a>
            ))}
        </div>
      )}
    </div>
  )
}

export function NotificationBell() {
  const ctx = useOptionalNotifications()
  const { canAdmin } = useAdminCapability()
  const navigate = useNavigate()
  const [showDismissed, setShowDismissed] = useState(false)
  const [severityFilter, setSeverityFilter] = useState<SeverityFilter>('all')
  const containerRef = useRef<HTMLDivElement>(null)

  const popoverOpen = ctx?.popoverOpen ?? false
  const setPopoverOpen = ctx?.setPopoverOpen

  useEffect(() => {
    if (!popoverOpen || !setPopoverOpen) return

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPopoverOpen(false)
    }
    const onPointerDown = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setPopoverOpen(false)
      }
    }

    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('mousedown', onPointerDown)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('mousedown', onPointerDown)
    }
  }, [popoverOpen, setPopoverOpen])

  if (!ctx) return null

  const {
    notifications,
    allNotifications,
    unreadCount,
    updateStatus,
    isCheckingUpdates,
    dismiss,
    dismissAll,
    recheckUpdates,
  } = ctx

  const sortedActive = [...notifications].sort(
    (a, b) =>
      SEVERITY_RANK[a.severity ?? 'info'] - SEVERITY_RANK[b.severity ?? 'info'],
  )
  const critCount = sortedActive.filter((n) => n.severity === 'critical').length
  const warnCount = sortedActive.filter((n) => n.severity === 'warning').length
  const infoCount = sortedActive.filter((n) => (n.severity ?? 'info') === 'info').length

  const highestSeverity: NotificationSeverity | null =
    critCount > 0 ? 'critical' : warnCount > 0 ? 'warning' : unreadCount > 0 ? 'info' : null

  const badgeClass =
    highestSeverity === 'critical'
      ? 'bg-red-500 text-white'
      : highestSeverity === 'warning'
        ? 'bg-amber-400 text-slate-950'
        : 'bg-indigo-500 text-white'

  const bellBorderClass =
    highestSeverity === 'critical'
      ? 'border-red-500/55 text-red-200 hover:border-red-400'
      : highestSeverity === 'warning'
        ? 'border-amber-500/50 text-amber-200 hover:border-amber-400'
        : 'border-white/10 text-gray-300 hover:border-white/20 hover:text-white'

  const filteredActive =
    severityFilter === 'all'
      ? sortedActive
      : sortedActive.filter((n) => (n.severity ?? 'info') === severityFilter)

  const dismissedItems = allNotifications.filter((item) => item.dismissed)

  const handleInternalNavigate = (path: string) => {
    setPopoverOpen?.(false)
    navigate(path)
  }

  return (
    <div className="relative" ref={containerRef}>
      <button
        type="button"
        onClick={() => ctx.setPopoverOpen((prev) => !prev)}
        aria-label={
          unreadCount > 0
            ? `Notifications (${unreadCount} unread)`
            : 'Notifications'
        }
        aria-expanded={popoverOpen}
        aria-haspopup="dialog"
        className={`relative flex h-8 w-8 items-center justify-center rounded-md border transition-colors hover:bg-white/5 cursor-pointer ${bellBorderClass}`}
      >
        <svg
          className="h-4 w-4"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.8}
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
        </svg>
        {unreadCount > 0 && (
          <span
            data-testid="notification-bell-badge"
            data-severity={highestSeverity ?? 'info'}
            className={`absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-bold leading-none tabular-nums ${badgeClass}`}
          >
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>

      {popoverOpen && (
        <div
          role="dialog"
          aria-label="Notifications"
          className="absolute right-0 top-10 z-[70] w-[min(26rem,calc(100vw-1.5rem))] rounded-lg border border-white/10 bg-[#121622] shadow-2xl"
        >
          <div className="flex items-center justify-between gap-2 border-b border-white/10 px-3.5 py-2.5">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-gray-200">
                Notifications
              </span>
              {updateStatus?.current_version && (
                <span className="rounded bg-white/5 px-1.5 py-0.5 font-mono text-[10px] text-gray-400">
                  v{updateStatus.current_version}
                </span>
              )}
            </div>
            <div className="flex items-center gap-1.5">
              {unreadCount > 0 && (
                <button
                  type="button"
                  onClick={() => void dismissAll()}
                  className="rounded border border-white/10 px-2 py-1 text-[11px] font-medium text-gray-400 transition-colors hover:border-white/20 hover:bg-white/5 hover:text-white cursor-pointer"
                >
                  Dismiss all
                </button>
              )}
              {canAdmin && (
                <button
                  type="button"
                  disabled={isCheckingUpdates}
                  onClick={() => void recheckUpdates()}
                  className="rounded border border-white/10 px-2 py-1 text-[11px] font-medium text-gray-300 transition-colors hover:border-white/20 hover:bg-white/5 hover:text-white disabled:opacity-50 cursor-pointer"
                >
                  {isCheckingUpdates ? 'Checking…' : 'Check updates'}
                </button>
              )}
            </div>
          </div>

          <div className="flex gap-1.5 overflow-x-auto border-b border-white/10 bg-white/[0.015] px-3 py-2">
            {(
              [
                ['all', 'All', sortedActive.length],
                ['critical', 'Critical', critCount],
                ['warning', 'Warning', warnCount],
                ['info', 'Info', infoCount],
              ] as const
            ).map(([key, label, count]) => {
              const active = severityFilter === key
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setSeverityFilter(key)}
                  className={`shrink-0 rounded border px-2 py-0.5 text-[11px] font-medium tabular-nums transition cursor-pointer ${
                    active
                      ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-200'
                      : 'border-white/10 text-gray-400 hover:border-white/20 hover:text-gray-200'
                  }`}
                >
                  {count > 0 ? `${label} (${count})` : label}
                </button>
              )
            })}
          </div>

          <div className="max-h-[70dvh] overflow-y-auto p-3 flex flex-col gap-2.5">
            {filteredActive.length === 0 ? (
              <div className="py-4 text-center text-xs text-gray-400">
                {severityFilter === 'all'
                  ? "You're all caught up."
                  : `No active ${severityFilter} notifications.`}
                {severityFilter === 'all' &&
                  updateStatus?.checked &&
                  !updateStatus.update_available &&
                  !updateStatus.error && (
                    <div className="mt-1 font-mono text-[11px] text-gray-500">
                      Running latest release (v{updateStatus.current_version})
                    </div>
                  )}
              </div>
            ) : (
              filteredActive.map((item) => (
                <NotificationCard
                  key={item.id}
                  item={item}
                  onDismiss={(id) => void dismiss(id)}
                  onNavigate={handleInternalNavigate}
                />
              ))
            )}

            {dismissedItems.length > 0 && (
              <div className="border-t border-white/10 pt-2">
                <button
                  type="button"
                  onClick={() => setShowDismissed((prev) => !prev)}
                  className="text-[11px] font-medium text-gray-400 hover:text-gray-200 cursor-pointer"
                >
                  {showDismissed
                    ? `Hide dismissed (${dismissedItems.length})`
                    : `Show dismissed (${dismissedItems.length})`}
                </button>
                {showDismissed && (
                  <div className="mt-2 flex flex-col gap-2">
                    {dismissedItems.map((item) => (
                      <NotificationCard
                        key={item.id}
                        item={item}
                        onNavigate={handleInternalNavigate}
                      />
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {canAdmin && (
            <div className="flex items-center justify-end border-t border-white/10 bg-white/[0.015] px-3 py-2">
              <button
                type="button"
                onClick={() => handleInternalNavigate('/settings?tab=notifications')}
                className="text-[11px] font-medium text-indigo-300 hover:text-indigo-200 cursor-pointer"
              >
                Notification Settings
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
