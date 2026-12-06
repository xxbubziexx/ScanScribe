"""Pydantic v2 schemas for system notifications and GitHub update alerts."""
from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel

NotificationCategory = Literal["update", "system", "warning", "info"]
NotificationSeverity = Literal["info", "warning", "critical"]


class SystemNotification(BaseModel):
    """A structured alert/notification surfaced in the Web UI Notification Center."""

    id: str
    category: NotificationCategory
    severity: NotificationSeverity = "info"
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


class DismissNotificationResponse(BaseModel):
    """Confirmation payload after dismissing a notification."""

    notification_id: str
    dismissed: bool
