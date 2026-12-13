import { useNavigate } from 'react-router-dom'
import { useOptionalNotifications } from '@/context/NotificationsContext'

export function CriticalAlertBanner() {
  const ctx = useOptionalNotifications()
  const navigate = useNavigate()

  if (!ctx) return null
  if (ctx.settings && !ctx.settings.pin_critical_banner) return null

  const criticalItem = ctx.notifications.find((item) => item.severity === 'critical')
  if (!criticalItem) return null

  return (
    <div
      role="alert"
      aria-label="Critical system notification"
      className="border-b border-red-500/40 bg-red-500/15 px-4 py-2 text-xs text-red-100"
    >
      <div className="mx-auto flex max-w-screen-2xl flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="rounded border border-red-400/50 bg-red-500/25 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-red-200">
            Critical
          </span>
          <strong className="font-semibold text-white">{criticalItem.title}</strong>
          <span className="text-red-200/90">{criticalItem.message}</span>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {criticalItem.action_url && criticalItem.action_url.startsWith('/') && (
            <button
              type="button"
              onClick={() => navigate(criticalItem.action_url!)}
              className="rounded border border-red-400/40 bg-red-500/20 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-red-500/35 cursor-pointer"
            >
              {criticalItem.action_label || 'Inspect'}
            </button>
          )}
          <button
            type="button"
            onClick={() => ctx.setPopoverOpen(true)}
            className="rounded border border-white/15 bg-black/30 px-2.5 py-1 text-[11px] font-medium text-red-100 hover:bg-black/50 cursor-pointer"
          >
            Open Bell
          </button>
        </div>
      </div>
    </div>
  )
}
