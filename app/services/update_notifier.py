"""Startup GitHub release checker and extensible system notification registry."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from .. import __version__
from ..models.event import SystemSetting
from ..schemas.notifications import (
    NotificationsResponse,
    SystemNotification,
    UpdateCheckStatus,
)
from .http_client import get_async_client

logger = logging.getLogger("scanscribe.update_notifier")

DEFAULT_GITHUB_REPO = "xxbubziexx/scanscribe"
GITHUB_API_TIMEOUT_S = 5.0
MAX_DISMISSED_IDS = 50
MAX_RELEASE_NOTES_CHARS = 800
DISMISSED_KEY_PREFIX = "notifications_dismissed:u:"

_SEMVER_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")
_BASE_DIR = Path(__file__).resolve().parent.parent.parent


def parse_semver(version: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """Parse a semver string like 'v2.1.1' or '2.1.1' into (major, minor, patch)."""
    if not version:
        return None
    match = _SEMVER_RE.match(version.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def normalize_version(version: str) -> str:
    """Return canonical X.Y.Z string without a leading 'v'."""
    parsed = parse_semver(version)
    if parsed is not None:
        return f"{parsed[0]}.{parsed[1]}.{parsed[2]}"
    return version.strip().lstrip("vV")


def resolve_current_version(base_dir: Optional[Path] = None) -> str:
    """Resolve running ScanScribe version from package metadata and git tags if present."""
    pkg_ver = normalize_version(__version__)
    pkg_tuple = parse_semver(pkg_ver)
    root = (base_dir or _BASE_DIR).resolve()

    if (root / ".git").is_dir():
        try:
            tag = subprocess.check_output(
                ["git", "describe", "--tags", "--abbrev=0"],
                cwd=str(root),
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2.0,
            ).strip()
            tag_tuple = parse_semver(tag)
            if tag_tuple is not None and (pkg_tuple is None or tag_tuple > pkg_tuple):
                return normalize_version(tag)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("Skipping git tag version lookup: %s", exc)

    return pkg_ver


def _sanitize_release_url(url: Optional[str]) -> Optional[str]:
    """Allow only HTTPS github.com URLs in external release links."""
    if not url or not isinstance(url, str):
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.netloc.lower() == "github.com":
        return url.strip()
    return None


def _trim_release_notes(body: Optional[str]) -> Optional[str]:
    if not body or not isinstance(body, str):
        return None
    cleaned = body.strip()
    if not cleaned:
        return None
    if len(cleaned) <= MAX_RELEASE_NOTES_CHARS:
        return cleaned
    return cleaned[: MAX_RELEASE_NOTES_CHARS - 1].rstrip() + "…"


class UpdateNotifierService:
    """Checks GitHub Releases on startup and serves per-user system notifications."""

    def __init__(self, repo: str = DEFAULT_GITHUB_REPO) -> None:
        self._repo = repo
        self._status = UpdateCheckStatus(
            checked=False,
            update_available=False,
            current_version=normalize_version(__version__),
            repo=repo,
        )
        self._update_notification: Optional[SystemNotification] = None
        self._custom_notifications: Dict[str, SystemNotification] = {}
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None

    @property
    def repo(self) -> str:
        override = os.getenv("SCANSCRIBE_GITHUB_REPO", "").strip()
        return override or self._repo

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    @staticmethod
    def is_disabled() -> bool:
        return os.getenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )

    def reset(self) -> None:
        """Reset cached state (primarily for deterministic tests)."""
        self._status = UpdateCheckStatus(
            checked=False,
            update_available=False,
            current_version=normalize_version(__version__),
            repo=self.repo,
        )
        self._update_notification = None
        self._custom_notifications.clear()

    def register_notification(self, notification: SystemNotification) -> None:
        """Register or update a custom system notification."""
        self._custom_notifications[notification.id] = notification

    def remove_notification(self, notification_id: str) -> None:
        """Remove a custom system notification by ID."""
        self._custom_notifications.pop(notification_id, None)

    async def check_github_release(self, force: bool = False) -> UpdateCheckStatus:
        """Query GitHub latest release API once on startup (or when forced)."""
        async with self._get_lock():
            if self._status.checked and not force:
                return self._status

            repo = self.repo
            now_iso = datetime.now(timezone.utc).isoformat()
            current_ver = await asyncio.to_thread(resolve_current_version)

            if self.is_disabled() and not force:
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error=None,
                )
                return self._status

            url = f"https://api.github.com/repos/{repo}/releases/latest"
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": f"ScanScribe/{current_ver}",
            }

            try:
                client = get_async_client()
                resp = await client.get(url, headers=headers, timeout=GITHUB_API_TIMEOUT_S)
            except httpx.HTTPError as exc:
                logger.info("GitHub release check skipped (network/HTTP error): %s", exc)
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error=str(exc),
                )
                return self._status

            if resp.status_code == 404:
                logger.info("GitHub release check: no published releases found for %s.", repo)
                self._update_notification = None
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error=None,
                )
                return self._status

            if resp.status_code != 200:
                err_msg = f"GitHub API returned HTTP {resp.status_code}"
                logger.warning("GitHub release check failed: %s", err_msg)
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error=err_msg,
                )
                return self._status

            try:
                payload = resp.json()
            except ValueError as exc:
                logger.warning("GitHub release check returned invalid JSON: %s", exc)
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error="Invalid JSON response from GitHub",
                )
                return self._status

            if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
                self._update_notification = None
                self._status = UpdateCheckStatus(
                    checked=True,
                    update_available=False,
                    current_version=current_ver,
                    checked_at=now_iso,
                    repo=repo,
                    error=None,
                )
                return self._status

            tag_name = str(payload.get("tag_name") or "").strip()
            latest_tuple = parse_semver(tag_name)
            current_tuple = parse_semver(current_ver)
            release_url = _sanitize_release_url(payload.get("html_url"))
            release_name = str(payload.get("name") or tag_name).strip() or tag_name
            published_at = payload.get("published_at")
            latest_norm = normalize_version(tag_name) if latest_tuple else None

            is_newer = (
                latest_tuple is not None
                and current_tuple is not None
                and latest_tuple > current_tuple
            )

            if is_newer:
                display_tag = tag_name if tag_name.startswith(("v", "V")) else f"v{tag_name}"
                self._update_notification = SystemNotification(
                    id=f"github-release-{display_tag}",
                    category="update",
                    severity="info",
                    title=f"ScanScribe {display_tag} Released",
                    message=(
                        f"A new GitHub release ({display_tag}) is available. "
                        f"You are currently running v{current_ver}."
                    ),
                    action_label="View Release" if release_url else None,
                    action_url=release_url,
                    command_hint="scanscribe update",
                    release_tag=display_tag,
                    release_name=release_name,
                    release_notes=_trim_release_notes(payload.get("body")),
                    current_version=f"v{current_ver}",
                    published_at=str(published_at) if published_at else None,
                    dismissible=True,
                    dismissed=False,
                    created_at=now_iso,
                )
                logger.info(
                    "GitHub update available: v%s -> %s (%s)",
                    current_ver,
                    display_tag,
                    release_url or repo,
                )
            else:
                self._update_notification = None
                logger.info("ScanScribe v%s is up to date (latest GitHub release: %s).", current_ver, tag_name or "none")

            self._status = UpdateCheckStatus(
                checked=True,
                update_available=is_newer,
                current_version=current_ver,
                latest_version=latest_norm,
                release_name=release_name if tag_name else None,
                release_url=release_url,
                published_at=str(published_at) if published_at else None,
                checked_at=now_iso,
                repo=repo,
                error=None,
            )
            return self._status

    @staticmethod
    def _setting_key(user_id: int) -> str:
        return f"{DISMISSED_KEY_PREFIX}{user_id}"

    def get_dismissed_ids(self, db: Session, user_id: int) -> List[str]:
        """Return ordered list of notification IDs dismissed by user_id."""
        row = (
            db.query(SystemSetting)
            .filter(SystemSetting.key == self._setting_key(user_id))
            .first()
        )
        if not row or not row.value:
            return []
        try:
            parsed = json.loads(row.value)
        except (TypeError, ValueError):
            return []
        if not isinstance(parsed, list):
            return []
        return [str(item) for item in parsed if isinstance(item, str) and item]

    def dismiss_notification(self, db: Session, user_id: int, notification_id: str) -> None:
        """Persist dismissal of notification_id for user_id in system_settings."""
        key = self._setting_key(user_id)
        existing_ids = self.get_dismissed_ids(db, user_id)
        if notification_id not in existing_ids:
            existing_ids.append(notification_id)
        trimmed = existing_ids[-MAX_DISMISSED_IDS:]
        serialized = json.dumps(trimmed)

        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row is None:
            row = SystemSetting(key=key, value=serialized)
            db.add(row)
        else:
            row.value = serialized
        db.commit()

    def build_response(self, db: Session, user_id: int) -> NotificationsResponse:
        """Build active and historical notifications annotated for user_id."""
        dismissed_set = set(self.get_dismissed_ids(db, user_id))
        raw_items: List[SystemNotification] = []
        if self._update_notification is not None:
            raw_items.append(self._update_notification)
        raw_items.extend(self._custom_notifications.values())

        all_items = [
            item.model_copy(update={"dismissed": item.id in dismissed_set})
            for item in raw_items
        ]
        active_items = [item for item in all_items if not item.dismissed]

        return NotificationsResponse(
            notifications=active_items,
            all_notifications=all_items,
            unread_count=len(active_items),
            update_status=self._status,
        )


notifier_service = UpdateNotifierService()
