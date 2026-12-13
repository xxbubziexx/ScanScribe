import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useAuth } from './AuthContext'
import {
  checkForUpdates,
  dismissAllNotifications,
  dismissNotification,
  fetchNotifications,
} from '@/lib/notifications'
import type {
  NotificationSettingsConfig,
  NotificationsResponse,
  SystemNotification,
  UpdateCheckStatus,
} from '@/types/notifications'

interface NotificationsContextValue {
  notifications: SystemNotification[]
  allNotifications: SystemNotification[]
  unreadCount: number
  updateStatus: UpdateCheckStatus | null
  settings: NotificationSettingsConfig | null
  isLoading: boolean
  isCheckingUpdates: boolean
  popoverOpen: boolean
  setPopoverOpen: (open: boolean | ((prev: boolean) => boolean)) => void
  refresh: () => Promise<void>
  dismiss: (notificationId: string) => Promise<void>
  dismissAll: () => Promise<void>
  recheckUpdates: () => Promise<NotificationsResponse | null>
}

const NotificationsContext = createContext<NotificationsContextValue | null>(null)

export function NotificationsProvider({ children }: { children: React.ReactNode }) {
  const { token } = useAuth()
  const [notifications, setNotifications] = useState<SystemNotification[]>([])
  const [allNotifications, setAllNotifications] = useState<SystemNotification[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [updateStatus, setUpdateStatus] = useState<UpdateCheckStatus | null>(null)
  const [settings, setSettings] = useState<NotificationSettingsConfig | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [isCheckingUpdates, setIsCheckingUpdates] = useState(false)
  const [popoverOpen, setPopoverOpen] = useState(false)
  const retryTimerRef = useRef<number | null>(null)

  const applyResponse = useCallback((res: NotificationsResponse) => {
    setNotifications(res.notifications)
    setAllNotifications(res.all_notifications)
    setUnreadCount(res.unread_count)
    setUpdateStatus(res.update_status)
    if (res.settings !== undefined) {
      setSettings(res.settings ?? null)
    }
  }, [])

  const refresh = useCallback(async () => {
    if (!token) return
    setIsLoading(true)
    try {
      const res = await fetchNotifications()
      if (res && Array.isArray(res.notifications)) {
        applyResponse(res)
      }
    } catch {
      // Non-fatal: offline or unmocked test environment
    } finally {
      setIsLoading(false)
    }
  }, [applyResponse, token])

  useEffect(() => {
    if (!token) {
      setNotifications([])
      setAllNotifications([])
      setUnreadCount(0)
      setUpdateStatus(null)
      setSettings(null)
      setPopoverOpen(false)
      return
    }

    let cancelled = false
    const clearRetry = () => {
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current)
        retryTimerRef.current = null
      }
    }

    const loadInitial = async (allowRetry: boolean) => {
      try {
        const res = await fetchNotifications()
        if (cancelled || !res || !Array.isArray(res.notifications)) return
        applyResponse(res)
        if (allowRetry && res.update_status && !res.update_status.checked) {
          clearRetry()
          retryTimerRef.current = window.setTimeout(() => {
            if (!cancelled) void loadInitial(false)
          }, 2000)
        }
      } catch {
        // Non-fatal: keep UI silent when notification endpoint is unavailable
      }
    }

    void loadInitial(true)
    const pollTimer = window.setInterval(() => {
      if (!cancelled) void loadInitial(false)
    }, 60_000)

    return () => {
      cancelled = true
      clearRetry()
      window.clearInterval(pollTimer)
    }
  }, [applyResponse, token])

  const dismiss = useCallback(
    async (notificationId: string) => {
      setNotifications((prev) => prev.filter((item) => item.id !== notificationId))
      setAllNotifications((prev) =>
        prev.map((item) =>
          item.id === notificationId ? { ...item, dismissed: true } : item,
        ),
      )
      setUnreadCount((prev) => Math.max(0, prev - 1))

      try {
        await dismissNotification(notificationId)
      } catch {
        // Re-sync from server if persistence failed
        await refresh()
      }
    },
    [refresh],
  )

  const dismissAll = useCallback(async () => {
    setNotifications([])
    setAllNotifications((prev) => prev.map((item) => ({ ...item, dismissed: true })))
    setUnreadCount(0)
    try {
      await dismissAllNotifications()
    } catch {
      await refresh()
    }
  }, [refresh])

  const recheckUpdates = useCallback(async () => {
    if (!token) return null
    setIsCheckingUpdates(true)
    try {
      const res = await checkForUpdates()
      if (res && Array.isArray(res.notifications)) {
        applyResponse(res)
        return res
      }
      return null
    } catch {
      return null
    } finally {
      setIsCheckingUpdates(false)
    }
  }, [applyResponse, token])

  const value = useMemo<NotificationsContextValue>(
    () => ({
      notifications,
      allNotifications,
      unreadCount,
      updateStatus,
      settings,
      isLoading,
      isCheckingUpdates,
      popoverOpen,
      setPopoverOpen,
      refresh,
      dismiss,
      dismissAll,
      recheckUpdates,
    }),
    [
      notifications,
      allNotifications,
      unreadCount,
      updateStatus,
      settings,
      isLoading,
      isCheckingUpdates,
      popoverOpen,
      refresh,
      dismiss,
      dismissAll,
      recheckUpdates,
    ],
  )

  return (
    <NotificationsContext.Provider value={value}>
      {children}
    </NotificationsContext.Provider>
  )
}

export function useOptionalNotifications(): NotificationsContextValue | null {
  return useContext(NotificationsContext)
}

export function useNotifications(): NotificationsContextValue {
  const ctx = useContext(NotificationsContext)
  if (!ctx) {
    throw new Error('useNotifications must be used inside <NotificationsProvider>')
  }
  return ctx
}
