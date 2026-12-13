"""System notification and GitHub update status routes."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.user import User
from ..schemas.notifications import (
    DismissAllNotificationsResponse,
    DismissNotificationResponse,
    NotificationSettingsConfig,
    NotificationsResponse,
)
from ..services.update_notifier import notifier_service
from .auth import get_current_active_user, get_current_admin_user

router = APIRouter(prefix="/api/notifications", tags=["notifications"])

_NOTIFICATION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


@router.get("", response_model=NotificationsResponse)
def get_notifications(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> NotificationsResponse:
    """Return active and dismissed notifications for the authenticated user."""
    return notifier_service.build_response(
        db,
        current_user.id,
        is_admin=bool(current_user.is_admin),
    )


@router.post("/dismiss-all", response_model=DismissAllNotificationsResponse)
def dismiss_all_notifications(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> DismissAllNotificationsResponse:
    """Persist dismissal of all currently active notifications for the user."""
    count = notifier_service.dismiss_all(
        db,
        current_user.id,
        is_admin=bool(current_user.is_admin),
    )
    return DismissAllNotificationsResponse(dismissed_count=count)


@router.get("/config", response_model=NotificationSettingsConfig)
def get_notification_config(
    current_user: User = Depends(get_current_admin_user),
    db: Session = Depends(get_db),
) -> NotificationSettingsConfig:
    """Return Notification Center rules and bell behavior configuration (admin only)."""
    return notifier_service.get_config(db)


@router.put("/config", response_model=NotificationSettingsConfig)
def update_notification_config(
    payload: NotificationSettingsConfig,
    current_user: User = Depends(get_current_admin_user),
    db: Session = Depends(get_db),
) -> NotificationSettingsConfig:
    """Save Notification Center rules and bell behavior configuration (admin only)."""
    return notifier_service.save_config(db, payload)


@router.post("/{notification_id}/dismiss", response_model=DismissNotificationResponse)
def dismiss_notification(
    notification_id: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
) -> DismissNotificationResponse:
    """Persist notification dismissal for the authenticated user."""
    if not _NOTIFICATION_ID_RE.match(notification_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid notification ID format.",
        )
    notifier_service.dismiss_notification(db, current_user.id, notification_id)
    return DismissNotificationResponse(notification_id=notification_id, dismissed=True)


@router.post("/check-updates", response_model=NotificationsResponse)
async def check_updates_now(
    current_user: User = Depends(get_current_admin_user),
    db: Session = Depends(get_db),
) -> NotificationsResponse:
    """Force a fresh GitHub Releases check (admin only)."""
    await notifier_service.check_github_release(force=True)
    return notifier_service.build_response(
        db,
        current_user.id,
        is_admin=bool(current_user.is_admin),
    )
