import { NavLink, Outlet } from 'react-router-dom'
import { useAdminCapability } from '@/hooks/useAdminCapability'

export function EventsLayout() {
  const { canAdmin } = useAdminCapability()

  const tabClass = ({ isActive }: { isActive: boolean }) =>
    `rounded-sm border px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
      isActive
        ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-100'
        : 'border-transparent text-slate-400 hover:bg-white/[0.04] hover:text-slate-200'
    }`

  return (
    <div className="ss-events-hub">
      {canAdmin && (
        <nav
          className="hidden md:flex flex-wrap items-center gap-1 border-b border-white/10 pb-2"
          aria-label="Events section"
        >
          <NavLink to="." end className={tabClass}>
            Incidents
          </NavLink>
          <NavLink to="monitors" className={tabClass}>
            Monitor config
          </NavLink>
          <NavLink to="debug" className={tabClass}>
            Pipeline & LLM Debug
          </NavLink>
        </nav>
      )}
      <Outlet />
    </div>
  )
}
