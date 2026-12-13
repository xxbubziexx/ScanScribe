import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '@/context/AuthContext'
import { NotificationsProvider } from '@/context/NotificationsContext'
import { onboardingApi } from '@/lib/onboarding'
import { CriticalAlertBanner } from './CriticalAlertBanner'
import { StartupUpdateAlert } from './StartupUpdateAlert'
import { TopNav } from './TopNav'
import { RadioLoader } from '@/components/ui/RadioLoader'

export function AppLayout() {
  const { token, user, isLoading } = useAuth()
  const location = useLocation()
  const [needsOnboarding, setNeedsOnboarding] = useState(false)
  const isFullBleed =
    location.pathname === '/' ||
    location.pathname.startsWith('/intel') ||
    location.pathname.startsWith('/data')

  useEffect(() => {
    if (!token || !user?.is_admin) {
      setNeedsOnboarding(false)
      return
    }
    let active = true
    onboardingApi
      .status()
      .then((res) => {
        if (active) setNeedsOnboarding(Boolean(res?.needs_onboarding))
      })
      .catch(() => {
        // Ignore transient status lookup failures
      })
    return () => {
      active = false
    }
  }, [token, user?.is_admin])

  if (isLoading) {
    return (
      <div className="ss-splash">
        <RadioLoader />
      </div>
    )
  }

  if (!token) return <Navigate to="/login" replace />

  if (user?.is_admin && needsOnboarding) {
    return <Navigate to="/onboarding" replace />
  }

  return (
    <NotificationsProvider>
      <div className="ss-app">
        <TopNav />
        <CriticalAlertBanner />
        <StartupUpdateAlert />
        <main className={`ss-app-main ${isFullBleed ? 'ss-app-main--fullbleed' : ''}`}>
          <Outlet />
        </main>
      </div>
    </NotificationsProvider>
  )
}
