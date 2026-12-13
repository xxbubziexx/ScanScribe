import { request } from './api'
import type {
  DismissAllNotificationsResponse,
  DismissNotificationResponse,
  NotificationSettingsConfig,
  NotificationsResponse,
} from '@/types/notifications'

export function fetchNotifications(): Promise<NotificationsResponse> {
  return request<NotificationsResponse>('/api/notifications')
}

export function dismissNotification(
  notificationId: string,
): Promise<DismissNotificationResponse> {
  return request<DismissNotificationResponse>(
    `/api/notifications/${encodeURIComponent(notificationId)}/dismiss`,
    { method: 'POST' },
  )
}

export function dismissAllNotifications(): Promise<DismissAllNotificationsResponse> {
  return request<DismissAllNotificationsResponse>('/api/notifications/dismiss-all', {
    method: 'POST',
  })
}

export function checkForUpdates(): Promise<NotificationsResponse> {
  return request<NotificationsResponse>('/api/notifications/check-updates', {
    method: 'POST',
  })
}

export function fetchNotificationConfig(): Promise<NotificationSettingsConfig> {
  return request<NotificationSettingsConfig>('/api/notifications/config')
}

export function saveNotificationConfig(
  payload: NotificationSettingsConfig,
): Promise<NotificationSettingsConfig> {
  return request<NotificationSettingsConfig>('/api/notifications/config', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}
