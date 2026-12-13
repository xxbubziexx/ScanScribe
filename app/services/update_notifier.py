"""Startup GitHub release checker and extensible system notification registry."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError
from sqlalchemy import func, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .. import __version__
from ..config import get_settings
from ..models.event import SystemSetting
from ..models.log_entry import LogEntry
from ..schemas.notifications import (
    NotificationRuleSettings,
    NotificationSettingsConfig,
    NotificationsResponse,
    SystemNotification,
    UpdateCheckStatus,
    default_notification_rules,
)
from .events_router_engine import OpenRouterRateLimitManager
from .http_client import get_async_client
from .queue_processor import get_processor
from .watcher import get_watcher_service

logger = logging.getLogger("scanscribe.update_notifier")

DEFAULT_GITHUB_REPO = "xxbubziexx/scanscribe"
GITHUB_API_TIMEOUT_S = 5.0
MAX_DISMISSED_IDS = 50
MAX_RELEASE_NOTES_CHARS = 800
DISMISSED_KEY_PREFIX = "notifications_dismissed:u:"
NOTIF_CONFIG_KEY = "notifications_config"

_SEVERITY_RANK: Dict[str, int] = {"critical": 0, "warning": 1, "info": 2}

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
        self._sticky_health_notifications: Dict[str, SystemNotification] = {}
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
        self._sticky_health_notifications.clear()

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
                    rule_id="github_release",
                    stateful=False,
                    admin_only=False,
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

    @staticmethod
    def _rule_cfg(
        cfg: NotificationSettingsConfig,
        rule_id: str,
        defaults: Dict[str, NotificationRuleSettings],
    ) -> NotificationRuleSettings:
        return cfg.rules.get(rule_id) or defaults.get(rule_id) or NotificationRuleSettings()

    def get_config(self, db: Session) -> NotificationSettingsConfig:
        """Load persisted Notification Center config merged with canonical defaults."""
        defaults = default_notification_rules()
        row = (
            db.query(SystemSetting)
            .filter(SystemSetting.key == NOTIF_CONFIG_KEY)
            .first()
        )
        if not row or not row.value:
            return NotificationSettingsConfig(rules=defaults)
        try:
            raw = json.loads(row.value)
            parsed = NotificationSettingsConfig.model_validate(raw)
        except (TypeError, ValueError, ValidationError) as exc:
            logger.warning("Invalid notifications_config JSON; falling back to defaults: %s", exc)
            return NotificationSettingsConfig(rules=defaults)

        merged_rules: Dict[str, NotificationRuleSettings] = {
            k: v.model_copy() for k, v in defaults.items()
        }
        for rule_id, rule_val in parsed.rules.items():
            if rule_id in merged_rules:
                threshold = rule_val.threshold if rule_val.threshold is not None else merged_rules[rule_id].threshold
                merged_rules[rule_id] = NotificationRuleSettings(
                    enabled=bool(rule_val.enabled),
                    threshold=threshold,
                )
        return NotificationSettingsConfig(
            pin_critical_banner=bool(parsed.pin_critical_banner),
            auto_resolve_health=bool(parsed.auto_resolve_health),
            admin_only_ops_alerts=bool(parsed.admin_only_ops_alerts),
            rules=merged_rules,
        )

    def save_config(
        self,
        db: Session,
        cfg: NotificationSettingsConfig,
    ) -> NotificationSettingsConfig:
        """Persist Notification Center config in system_settings."""
        defaults = default_notification_rules()
        merged_rules: Dict[str, NotificationRuleSettings] = {
            k: v.model_copy() for k, v in defaults.items()
        }
        for rule_id, rule_val in cfg.rules.items():
            if rule_id in merged_rules:
                threshold = rule_val.threshold if rule_val.threshold is not None else merged_rules[rule_id].threshold
                merged_rules[rule_id] = NotificationRuleSettings(
                    enabled=bool(rule_val.enabled),
                    threshold=threshold,
                )
        normalized = NotificationSettingsConfig(
            pin_critical_banner=bool(cfg.pin_critical_banner),
            auto_resolve_health=bool(cfg.auto_resolve_health),
            admin_only_ops_alerts=bool(cfg.admin_only_ops_alerts),
            rules=merged_rules,
        )
        serialized = normalized.model_dump_json()
        row = db.query(SystemSetting).filter(SystemSetting.key == NOTIF_CONFIG_KEY).first()
        if row is None:
            row = SystemSetting(key=NOTIF_CONFIG_KEY, value=serialized)
            db.add(row)
        else:
            row.value = serialized
        db.commit()
        return normalized

    def evaluate_health_notifications(
        self,
        db: Session,
        cfg: NotificationSettingsConfig,
    ) -> List[SystemNotification]:
        """Compute active stateful operational/health notifications without blocking ingest."""
        defaults = default_notification_rules()
        now_iso = datetime.now(timezone.utc).isoformat()
        s = get_settings()
        active: List[SystemNotification] = []

        # 1. Disk critically low (audio_storage & data volume)
        disk_rule = self._rule_cfg(cfg, "disk_critical", defaults)
        if disk_rule.enabled:
            min_free_gb = float(disk_rule.threshold if disk_rule.threshold is not None else 2.0)
            checked_paths: List[Tuple[str, Path]] = [
                ("Audio storage", Path(s.output_dir)),
                ("Database", Path(s.db_path).parent),
            ]
            low_targets: List[str] = []
            seen_roots = set()
            for label, target in checked_paths:
                try:
                    resolved = target.resolve()
                    if not resolved.exists():
                        continue
                    stat_dev = os.stat(resolved).st_dev
                    if stat_dev in seen_roots and low_targets:
                        continue
                    seen_roots.add(stat_dev)
                    usage = shutil.disk_usage(resolved)
                    free_gb = usage.free / (1024 ** 3)
                    if free_gb < min_free_gb:
                        pct_free = (usage.free / usage.total * 100.0) if usage.total > 0 else 0.0
                        low_targets.append(f"{label}: {free_gb:.2f} GB free ({pct_free:.1f}%)")
                except OSError as exc:
                    logger.debug("Skipping disk usage check for %s: %s", target, exc)

            if low_targets:
                active.append(
                    SystemNotification(
                        id="health:disk_critical",
                        category="warning",
                        severity="critical",
                        rule_id="disk_critical",
                        stateful=True,
                        admin_only=True,
                        title=f"Disk Space Below {min_free_gb:.1f} GB Free",
                        message="; ".join(low_targets) + ". Run retention cleanup or free disk space before writes fail.",
                        action_label="Open Storage Settings",
                        action_url="/settings?tab=storage",
                        created_at=now_iso,
                    )
                )

        # 2. Watcher / ingest worker fault
        watcher_rule = self._rule_cfg(cfg, "watcher_fault", defaults)
        if watcher_rule.enabled:
            watcher = get_watcher_service()
            ingest_missing = watcher._ever_started and not Path(s.ingest_dir).is_dir()
            stopped_unexpectedly = (
                watcher._ever_started
                and not watcher._intentionally_stopped
                and not watcher.is_running()
            )
            if ingest_missing or stopped_unexpectedly:
                reason = (
                    f"Ingest directory {s.ingest_dir} is missing or unreachable."
                    if ingest_missing
                    else "File watcher stopped unexpectedly without an admin stop command."
                )
                active.append(
                    SystemNotification(
                        id="health:watcher_fault",
                        category="warning",
                        severity="critical",
                        rule_id="watcher_fault",
                        stateful=True,
                        admin_only=True,
                        title="Ingest File Watcher Fault",
                        message=reason,
                        action_label="Open Audio Feed",
                        action_url="/dashboard",
                        created_at=now_iso,
                    )
                )

        # 3. Repeated Whisper / CUDA errors
        processor = get_processor()
        streak_rule = self._rule_cfg(cfg, "cuda_oom_streak", defaults)
        if streak_rule.enabled:
            streak_limit = max(1, int(streak_rule.threshold if streak_rule.threshold is not None else 3))
            if processor.consecutive_failures >= streak_limit:
                detail = f" Last error: {processor.last_failure_error}" if processor.last_failure_error else ""
                active.append(
                    SystemNotification(
                        id="health:cuda_oom_streak",
                        category="warning",
                        severity="critical",
                        rule_id="cuda_oom_streak",
                        stateful=True,
                        admin_only=True,
                        title=f"Transcription Failure Streak ({processor.consecutive_failures} in a row)",
                        message=f"Consecutive Whisper processing errors reached {processor.consecutive_failures}.{detail}",
                        action_label="Open Audio Feed",
                        action_url="/dashboard",
                        created_at=now_iso,
                    )
                )

        # 4. Model load failure
        model_rule = self._rule_cfg(cfg, "model_load_fail", defaults)
        if model_rule.enabled and processor.model_load_error:
            active.append(
                SystemNotification(
                    id="health:model_load_fail",
                    category="warning",
                    severity="critical",
                    rule_id="model_load_fail",
                    stateful=True,
                    admin_only=True,
                    title="Speech / NER Model Initialization Failed",
                    message=processor.model_load_error,
                    action_label="Open Settings",
                    action_url="/settings",
                    created_at=now_iso,
                )
            )

        # 5. OpenRouter rate limit active
        or_rule = self._rule_cfg(cfg, "openrouter_limit", defaults)
        if or_rule.enabled:
            or_status = OpenRouterRateLimitManager.get_status()
            if or_status.get("is_rate_limited"):
                reset_str = or_status.get("reset_time_formatted") or "cooldown expires"
                model_str = f" ({or_status['model']})" if or_status.get("model") else ""
                active.append(
                    SystemNotification(
                        id="health:openrouter_limit",
                        category="warning",
                        severity="warning",
                        rule_id="openrouter_limit",
                        stateful=True,
                        admin_only=True,
                        title=f"OpenRouter Rate Limit Active{model_str}",
                        message=(
                            f"LLM incident grouping is paused until {reset_str}. "
                            "Whisper transcription and ModernBERT NER remain active."
                        ),
                        action_label="Inspect Events Debug",
                        action_url="/events/debug",
                        created_at=now_iso,
                    )
                )

        # 6. Queue backlog growing
        backlog_rule = self._rule_cfg(cfg, "queue_backlog", defaults)
        if backlog_rule.enabled:
            max_pending = max(1, int(backlog_rule.threshold if backlog_rule.threshold is not None else 25))
            q_count = processor.get_queue_count()
            if q_count >= max_pending:
                active.append(
                    SystemNotification(
                        id="health:queue_backlog",
                        category="system",
                        severity="warning",
                        rule_id="queue_backlog",
                        stateful=True,
                        admin_only=True,
                        title=f"Transcription Queue Backlog: {q_count} Pending Clips",
                        message=(
                            f"Pending queue has {q_count} audio files waiting (threshold: {max_pending}). "
                            "Workers may be trailing live SDR traffic."
                        ),
                        action_label="Open Audio Feed",
                        action_url="/dashboard",
                        created_at=now_iso,
                    )
                )

        # 7. Feed silence / stale SDR ingest
        silence_rule = self._rule_cfg(cfg, "feed_silence", defaults)
        if silence_rule.enabled:
            threshold_hrs = max(0.5, float(silence_rule.threshold if silence_rule.threshold is not None else 4.0))
            watcher = get_watcher_service()
            if watcher.is_running():
                try:
                    latest_ts = (
                        db.query(func.max(LogEntry.timestamp))
                        .filter(LogEntry.is_deleted.is_not(True))
                        .scalar()
                    )
                    if latest_ts is not None:
                        if latest_ts.tzinfo is None:
                            age_hrs = (datetime.now() - latest_ts).total_seconds() / 3600.0
                        else:
                            age_hrs = (datetime.now(timezone.utc) - latest_ts).total_seconds() / 3600.0
                        if age_hrs >= threshold_hrs:
                            active.append(
                                SystemNotification(
                                    id="health:feed_silence",
                                    category="warning",
                                    severity="warning",
                                    rule_id="feed_silence",
                                    stateful=True,
                                    admin_only=True,
                                    title=f"No Transcriptions Ingested for {age_hrs:.1f} Hours",
                                    message=(
                                        f"Watcher is running but the latest transcription was {age_hrs:.1f}h ago "
                                        "(check SDRTrunk, ProScan, or Trunk Recorder input)."
                                    ),
                                    action_label="Open Audio Feed",
                                    action_url="/dashboard",
                                    created_at=now_iso,
                                )
                            )
                except SQLAlchemyError as exc:
                    logger.debug("Skipping feed_silence query: %s", exc)

        # 8. High reclaimable SQLite space (freelist + WAL)
        bloat_rule = self._rule_cfg(cfg, "sqlite_bloat", defaults)
        if bloat_rule.enabled:
            threshold_mb = max(1.0, float(bloat_rule.threshold if bloat_rule.threshold is not None else 100.0))
            try:
                bind = db.get_bind()
                db_url = getattr(bind, "url", None)
                db_path_str = getattr(db_url, "database", None) if db_url is not None else None
                if db_path_str and db_path_str != ":memory:":
                    page_size = int(db.execute(text("PRAGMA page_size")).scalar() or 0)
                    freelist_count = int(db.execute(text("PRAGMA freelist_count")).scalar() or 0)
                    wal_path = Path(f"{db_path_str}-wal")
                    wal_bytes = int(os.stat(wal_path).st_size) if wal_path.is_file() else 0
                    reclaimable_mb = ((page_size * freelist_count) + wal_bytes) / (1024 * 1024)
                    if reclaimable_mb >= threshold_mb:
                        active.append(
                            SystemNotification(
                                id="health:sqlite_bloat",
                                category="warning",
                                severity="warning",
                                rule_id="sqlite_bloat",
                                stateful=True,
                                admin_only=True,
                                title=f"{reclaimable_mb:.1f} MB Reclaimable in SQLite Database",
                                message=(
                                    "Deleted rows or WAL growth left unused database space. "
                                    "Run Optimize Database in Storage Settings to compact the file."
                                ),
                                action_label="Open Storage Settings",
                                action_url="/settings?tab=storage",
                                created_at=now_iso,
                            )
                        )
            except (SQLAlchemyError, OSError) as exc:
                logger.debug("Skipping sqlite_bloat check: %s", exc)

        # Sync sticky cache based on auto_resolve_health setting
        if cfg.auto_resolve_health:
            self._sticky_health_notifications = {n.id: n for n in active}
            return active

        for item in active:
            self._sticky_health_notifications[item.id] = item
        return [
            item
            for item in self._sticky_health_notifications.values()
            if item.rule_id is None or self._rule_cfg(cfg, item.rule_id, defaults).enabled
        ]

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

    def dismiss_all(self, db: Session, user_id: int, is_admin: bool = True) -> int:
        """Persist dismissal of all currently visible active notifications for user_id."""
        resp = self.build_response(db, user_id, is_admin=is_admin)
        if not resp.notifications:
            return 0
        key = self._setting_key(user_id)
        existing_ids = self.get_dismissed_ids(db, user_id)
        added = 0
        for item in resp.notifications:
            if item.id not in existing_ids:
                existing_ids.append(item.id)
                added += 1
        trimmed = existing_ids[-MAX_DISMISSED_IDS:]
        serialized = json.dumps(trimmed)

        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row is None:
            row = SystemSetting(key=key, value=serialized)
            db.add(row)
        else:
            row.value = serialized
        db.commit()
        return added

    def build_response(
        self,
        db: Session,
        user_id: int,
        is_admin: bool = True,
    ) -> NotificationsResponse:
        """Build active and historical notifications sorted by severity for user_id."""
        cfg = self.get_config(db)
        defaults = default_notification_rules()
        dismissed_set = set(self.get_dismissed_ids(db, user_id))

        raw_items: List[SystemNotification] = []
        if self._update_notification is not None:
            gh_rule = self._rule_cfg(cfg, "github_release", defaults)
            if gh_rule.enabled:
                raw_items.append(self._update_notification)

        raw_items.extend(self.evaluate_health_notifications(db, cfg))

        for item in self._custom_notifications.values():
            if item.rule_id is not None and not self._rule_cfg(cfg, item.rule_id, defaults).enabled:
                continue
            raw_items.append(item)

        if cfg.admin_only_ops_alerts and not is_admin:
            raw_items = [item for item in raw_items if not item.admin_only]

        raw_items.sort(
            key=lambda item: (
                _SEVERITY_RANK.get(item.severity, 9),
                item.created_at,
            )
        )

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
            settings=cfg,
        )


notifier_service = UpdateNotifierService()
