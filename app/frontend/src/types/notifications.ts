export type NotificationCategory = 'update' | 'system' | 'warning' | 'info'
export type NotificationSeverity = 'info' | 'warning' | 'critical'

export interface NotificationRuleSettings {
  enabled: boolean
  threshold?: number | null
}

export interface NotificationSettingsConfig {
  pin_critical_banner: boolean
  auto_resolve_health: boolean
  admin_only_ops_alerts: boolean
  rules: Record<string, NotificationRuleSettings>
}

export interface SystemNotification {
  id: string
  category: NotificationCategory
  severity: NotificationSeverity
  rule_id?: string | null
  stateful?: boolean
  admin_only?: boolean
  title: string
  message: string
  action_label?: string | null
  action_url?: string | null
  command_hint?: string | null
  release_tag?: string | null
  release_name?: string | null
  release_notes?: string | null
  current_version?: string | null
  published_at?: string | null
  dismissible: boolean
  dismissed: boolean
  created_at: string
}

export interface UpdateCheckStatus {
  checked: boolean
  update_available: boolean
  current_version: string
  latest_version?: string | null
  release_name?: string | null
  release_url?: string | null
  published_at?: string | null
  checked_at?: string | null
  repo: string
  error?: string | null
}

export interface NotificationsResponse {
  notifications: SystemNotification[]
  all_notifications: SystemNotification[]
  unread_count: number
  update_status: UpdateCheckStatus
  settings?: NotificationSettingsConfig | null
}

export interface DismissNotificationResponse {
  notification_id: string
  dismissed: boolean
}

export interface DismissAllNotificationsResponse {
  dismissed_count: number
}
