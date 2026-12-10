import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider } from '@/context/AuthContext'
import { AppLayout } from '@/components/layout/AppLayout'
import { LoginPage } from '@/pages/Login/LoginPage'
import { RegisterPage } from '@/pages/Register/RegisterPage'
import { OnboardingPage } from '@/pages/Onboarding/OnboardingPage'
import { CommandCenterPage } from '@/pages/CommandCenter/CommandCenterPage'
import { DashboardPage } from '@/pages/Dashboard/DashboardPage'
import { InsightsPage } from '@/pages/Insights/InsightsPage'
import { IntelPage } from '@/pages/Intel/IntelPage'
import { SearchPage } from '@/pages/Search/SearchPage'
import { DatabasePage } from '@/pages/Database/DatabasePage'

import { DatasetPage } from '@/pages/DataExplorer/DatasetPage'
import { DataExplorerLayout } from '@/pages/DataExplorer/DataExplorerLayout'
import { EventsTable } from '@/pages/DataExplorer/Tables/EventsTable'
import { EntityClassificationPage } from '@/pages/DataExplorer/EntityClassificationPage'
import { EventsLayout } from '@/pages/Events/EventsLayout'
import { EventsIncidentsPage } from '@/pages/Events/IncidentsPage'
import { EventsMonitorsPage } from '@/pages/Events/EventsMonitorsPage'
import { EventsDebugPage } from '@/pages/Events/EventsDebugPage'
import { UsersPage } from '@/pages/Users/UsersPage'
import { RequireAdmin } from '@/components/auth/RequireAdmin'
import { DocumentTitle } from '@/components/layout/DocumentTitle'

const SettingsPage = lazy(() =>
  import('@/pages/Settings/SettingsPage').then((m) => ({ default: m.SettingsPage })),
)

function SettingsFallback() {
  return (
    <div className="ss-splash">
      <span className="ss-splash-text">Loading settings…</span>
    </div>
  )
}

function ClassificationRedirect({ defaultView }: { defaultView: 'spans' | 'entities' }) {
  const { search } = useLocation()
  const sp = new URLSearchParams(search)
  if (defaultView === 'entities' && !sp.has('view')) {
    sp.set('view', 'entities')
  }
  const qs = sp.toString()
  return <Navigate to={`/data/classifications${qs ? `?${qs}` : ''}`} replace />
}

export default function App() {
  return (
    <AuthProvider>
      <DocumentTitle />
      <Routes>
        {/* Public / Onboarding */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/onboarding" element={<OnboardingPage />} />

        {/* Protected — all children share the AppLayout shell */}
        <Route element={<AppLayout />}>
          <Route path="/" element={<CommandCenterPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/insights" element={<InsightsPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/intel" element={<IntelPage />} />
          <Route path="/events" element={<EventsLayout />}>

            <Route index element={<EventsIncidentsPage />} />
            <Route element={<RequireAdmin />}>
              <Route path="monitors" element={<EventsMonitorsPage />} />
              <Route path="debug" element={<EventsDebugPage />} />
            </Route>
            <Route path="span-store" element={<Navigate to="/data/classifications" replace />} />
          </Route>

          {/* Desktop-only Admin Routes */}
          <Route element={<RequireAdmin />}>
            <Route path="/data" element={<DataExplorerLayout />}>
              <Route index element={<Navigate to="logs" replace />} />
              <Route path="events" element={<EventsTable />} />
              <Route path="classifications" element={<EntityClassificationPage />} />
              <Route path="spans" element={<ClassificationRedirect defaultView="spans" />} />
              <Route path="entities" element={<ClassificationRedirect defaultView="entities" />} />
              <Route path="logs" element={<DatabasePage />} />
              <Route path="dataset" element={<DatasetPage />} />
            </Route>
            <Route path="/logs" element={<Navigate to="/data/logs" replace />} />
            <Route path="/users" element={<UsersPage />} />
            <Route
              path="/settings"
              element={
                <Suspense fallback={<SettingsFallback />}>
                  <SettingsPage />
                </Suspense>
              }
            />
          </Route>
        </Route>

        {/* Fallback */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  )
}
