import { useEffect, useRef, useState } from 'react'
import { useOptionalNotifications } from '@/context/NotificationsContext'
import { useAdminCapability } from '@/hooks/useAdminCapability'
import type { NotificationCategory, SystemNotification } from '@/types/notifications'

const CATEGORY_BADGE: Record<NotificationCategory, string> = {
  update: 'bg-indigo-500/20 text-indigo-300 border-indigo-400/30',
  warning: 'bg-amber-500/20 text-amber-300 border-amber-400/30',
  system: 'bg-sky-500/20 text-sky-300 border-sky-400/30',
  info: 'bg-white/10 text-gray-300 border-white/15',
}

function NotificationCard({
  item,
  onDismiss,
}: {
  item: SystemNotification
  onDismiss?: (id: string) => void
}) {
  return (
    <div
      className={`rounded-md border p-3 ${
        item.dismissed
          ? 'border-white/5 bg-white/[0.02] opacity-75'
          : 'border-white/10 bg-white/[0.04]'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${CATEGORY_BADGE[item.category]}`}
          >
            {item.category}
          </span>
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
          {item.action_url && (
            <a
              href={item.action_url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-xs font-medium text-indigo-300 hover:text-indigo-200 underline underline-offset-2"
            >
              {item.action_label || 'View Release'}
            </a>
          )}
        </div>
      )}
    </div>
  )
}

export function NotificationBell() {
  const ctx = useOptionalNotifications()
  const { canAdmin } = useAdminCapability()
  const [showDismissed, setShowDismissed] = useState(false)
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
    recheckUpdates,
  } = ctx

  const dismissedItems = allNotifications.filter((item) => item.dismissed)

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
        className="relative flex h-8 w-8 items-center justify-center rounded-md border border-white/10 text-gray-300 transition-colors hover:border-white/20 hover:bg-white/5 hover:text-white cursor-pointer"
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
          <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-indigo-500 px-1 text-[10px] font-bold leading-none text-white">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>

      {popoverOpen && (
        <div
          role="dialog"
          aria-label="Notifications"
          className="absolute right-0 top-10 z-[70] w-[min(24rem,calc(100vw-1.5rem))] rounded-lg border border-white/10 bg-[#121622] shadow-2xl"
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

          <div className="max-h-[70dvh] overflow-y-auto p-3 flex flex-col gap-2.5">
            {notifications.length === 0 ? (
              <div className="py-4 text-center text-xs text-gray-400">
                You&apos;re all caught up.
                {updateStatus?.checked && !updateStatus.update_available && !updateStatus.error && (
                  <div className="mt-1 font-mono text-[11px] text-gray-500">
                    Running latest release (v{updateStatus.current_version})
                  </div>
                )}
              </div>
            ) : (
              notifications.map((item) => (
                <NotificationCard
                  key={item.id}
                  item={item}
                  onDismiss={(id) => void dismiss(id)}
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
                      <NotificationCard key={item.id} item={item} />
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
