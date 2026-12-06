import { request } from './api'
import type {
  DismissNotificationResponse,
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

export function checkForUpdates(): Promise<NotificationsResponse> {
  return request<NotificationsResponse>('/api/notifications/check-updates', {
    method: 'POST',
  })
}
