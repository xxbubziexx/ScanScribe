import { useOptionalNotifications } from '@/context/NotificationsContext'

export function StartupUpdateAlert() {
  const ctx = useOptionalNotifications()
  if (!ctx || ctx.popoverOpen) return null

  const updateNotif = ctx.notifications.find(
    (item) => item.category === 'update' && !item.dismissed,
  )
  if (!updateNotif) return null

  return (
    <aside
      role="status"
      aria-label="Update available notification"
      className="fixed top-16 right-4 z-[60] w-[min(24rem,calc(100vw-2rem))] rounded-lg border border-indigo-400/35 bg-[#121622]/95 p-4 text-gray-100 shadow-2xl backdrop-blur-md"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-indigo-400/40 bg-indigo-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-indigo-200">
            Update Available
          </span>
          {updateNotif.current_version && updateNotif.release_tag && (
            <span className="font-mono text-[11px] text-gray-400">
              {updateNotif.current_version} {'->'} {updateNotif.release_tag}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={() => void ctx.dismiss(updateNotif.id)}
          aria-label="Dismiss update notification"
          className="rounded px-1.5 py-0.5 text-sm leading-none text-gray-400 hover:bg-white/10 hover:text-white cursor-pointer"
        >
          ×
        </button>
      </div>

      <h3 className="mt-2 text-sm font-semibold text-white">
        {updateNotif.title}
      </h3>
      <p className="mt-1 text-xs leading-relaxed text-gray-300">
        {updateNotif.message}
      </p>

      {updateNotif.command_hint && (
        <div className="mt-2.5 flex items-center gap-2 text-[11px] text-gray-400">
          <span>Upgrade:</span>
          <code className="rounded border border-white/10 bg-[#0b0d13] px-2 py-0.5 font-mono text-indigo-300">
            {updateNotif.command_hint}
          </code>
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {updateNotif.action_url && (
          <a
            href={updateNotif.action_url}
            target="_blank"
            rel="noopener noreferrer"
            className="rounded bg-indigo-500/25 border border-indigo-400/40 px-2.5 py-1 text-xs font-medium text-indigo-100 transition-colors hover:bg-indigo-500/35"
          >
            {updateNotif.action_label || 'View Release'}
          </a>
        )}
        <button
          type="button"
          onClick={() => ctx.setPopoverOpen(true)}
          className="rounded border border-white/10 px-2.5 py-1 text-xs font-medium text-gray-300 transition-colors hover:border-white/20 hover:bg-white/5 hover:text-white cursor-pointer"
        >
          Release Notes
        </button>
        <button
          type="button"
          onClick={() => void ctx.dismiss(updateNotif.id)}
          className="ml-auto text-xs font-medium text-gray-400 hover:text-gray-200 cursor-pointer"
        >
          Dismiss
        </button>
      </div>
    </aside>
  )
}
