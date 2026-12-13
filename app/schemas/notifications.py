"""Pydantic v2 schemas for system notifications and GitHub update alerts."""
from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

NotificationCategory = Literal["update", "system", "warning", "info"]
NotificationSeverity = Literal["info", "warning", "critical"]


class NotificationRuleSettings(BaseModel):
    """Per-rule enable/threshold configuration stored in system_settings."""

    enabled: bool = True
    threshold: Optional[float] = Field(default=None, ge=0, le=100000)


def default_notification_rules() -> Dict[str, NotificationRuleSettings]:
    """Return canonical default rule settings keyed by rule ID."""
    return {
        # Critical
        "disk_critical": NotificationRuleSettings(enabled=True, threshold=2.0),
        "watcher_fault": NotificationRuleSettings(enabled=True),
        "cuda_oom_streak": NotificationRuleSettings(enabled=True, threshold=3),
        "model_load_fail": NotificationRuleSettings(enabled=True),
        # Warning
        "openrouter_limit": NotificationRuleSettings(enabled=True),
        "queue_backlog": NotificationRuleSettings(enabled=True, threshold=25),
        "feed_silence": NotificationRuleSettings(enabled=False, threshold=4.0),
        "sqlite_bloat": NotificationRuleSettings(enabled=True, threshold=100),
        # Info
        "github_release": NotificationRuleSettings(enabled=True),
        "retention_summary": NotificationRuleSettings(enabled=True),
    }


class NotificationSettingsConfig(BaseModel):
    """Notification Center & Bell behavior settings persisted in system_settings."""

    pin_critical_banner: bool = True
    auto_resolve_health: bool = True
    admin_only_ops_alerts: bool = True
    rules: Dict[str, NotificationRuleSettings] = Field(default_factory=default_notification_rules)


class SystemNotification(BaseModel):
    """A structured alert/notification surfaced in the Web UI Notification Center."""

    id: str
    category: NotificationCategory
    severity: NotificationSeverity = "info"
    rule_id: Optional[str] = None
    stateful: bool = False
    admin_only: bool = False
    title: str
    message: str
    action_label: Optional[str] = None
    action_url: Optional[str] = None
    command_hint: Optional[str] = None
    release_tag: Optional[str] = None
    release_name: Optional[str] = None
    release_notes: Optional[str] = None
    current_version: Optional[str] = None
    published_at: Optional[str] = None
    dismissible: bool = True
    dismissed: bool = False
    created_at: str


class UpdateCheckStatus(BaseModel):
    """Cached status of the startup / manual GitHub release check."""

    checked: bool = False
    update_available: bool = False
    current_version: str
    latest_version: Optional[str] = None
    release_name: Optional[str] = None
    release_url: Optional[str] = None
    published_at: Optional[str] = None
    checked_at: Optional[str] = None
    repo: str
    error: Optional[str] = None


class NotificationsResponse(BaseModel):
    """Notification feed returned to authenticated Web UI sessions."""

    notifications: List[SystemNotification]
    all_notifications: List[SystemNotification]
    unread_count: int
    update_status: UpdateCheckStatus
    settings: Optional[NotificationSettingsConfig] = None


class DismissNotificationResponse(BaseModel):
    """Confirmation payload after dismissing a notification."""

    notification_id: str
    dismissed: bool


class DismissAllNotificationsResponse(BaseModel):
    """Confirmation payload after dismissing all active notifications."""

    dismissed_count: int
