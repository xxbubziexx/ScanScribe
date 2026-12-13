"""Tests for startup GitHub release check and notification API routes."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register ORM tables
from app.database import Base, get_db
from app.main import app
from app.models.user import User
from app.routes.auth import get_current_user
from app.schemas.notifications import NotificationRuleSettings, NotificationSettingsConfig
from app.services import update_notifier as un
from app.services.events_router_engine import OpenRouterRateLimitManager
from app.services.update_notifier import UpdateNotifierService, notifier_service


def _make_sqlite_session():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @sa_event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    return eng, sessionmaker(autocommit=False, autoflush=False, bind=eng)


@pytest.fixture()
def notif_ctx(monkeypatch):
    monkeypatch.delenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", raising=False)
    notifier_service.reset()
    eng, Session = _make_sqlite_session()
    active_user = {
        "user": User(
            id=1,
            username="admin",
            email="admin@localhost",
            is_active=True,
            is_admin=True,
        )
    }

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def _override_user():
        return active_user["user"]

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    try:
        yield Session, active_user
    finally:
        app.dependency_overrides.clear()
        notifier_service.reset()
        eng.dispose()


def _mock_http_response(status_code: int = 200, json_body: dict | None = None):
    resp = MagicMock()
    resp.status_code = status_code
    if json_body is not None:
        resp.json.return_value = json_body
    return resp


def test_parse_semver_and_comparisons():
    assert un.parse_semver("v2.2.0") == (2, 2, 0)
    assert un.parse_semver("2.1.1") == (2, 1, 1)
    assert un.parse_semver("v2.1.1-rc1") == (2, 1, 1)
    assert un.parse_semver("v2.2.0") > un.parse_semver("v2.1.1")
    assert un.parse_semver("not-a-version") is None


@pytest.mark.asyncio
async def test_check_github_release_creates_notification_when_newer(monkeypatch):
    monkeypatch.delenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", raising=False)
    svc = UpdateNotifierService()

    mock_client = MagicMock()
    mock_client.get = AsyncMock(
        return_value=_mock_http_response(
            200,
            {
                "tag_name": "v2.2.0",
                "name": "ScanScribe v2.2.0",
                "html_url": "https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0",
                "published_at": "2026-12-06T00:00:00Z",
                "body": "- Added new feature\n- Fixed bug",
                "draft": False,
                "prerelease": False,
            },
        )
    )

    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        status = await svc.check_github_release(force=False)

    assert status.checked is True
    assert status.update_available is True
    assert status.current_version == "2.1.1"
    assert status.latest_version == "2.2.0"
    assert status.error is None
    assert svc._update_notification is not None
    assert svc._update_notification.id == "github-release-v2.2.0"
    assert svc._update_notification.action_url == "https://github.com/xxbubziexx/scanscribe/releases/tag/v2.2.0"
    assert svc._update_notification.command_hint == "scanscribe update"


@pytest.mark.asyncio
async def test_check_github_release_up_to_date_and_ignores_drafts(monkeypatch):
    monkeypatch.delenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", raising=False)
    svc = UpdateNotifierService()

    mock_client = MagicMock()
    mock_client.get = AsyncMock(
        side_effect=[
            _mock_http_response(
                200,
                {
                    "tag_name": "v2.1.1",
                    "html_url": "https://github.com/xxbubziexx/scanscribe/releases/tag/v2.1.1",
                    "draft": False,
                    "prerelease": False,
                },
            ),
            _mock_http_response(
                200,
                {
                    "tag_name": "v9.9.9",
                    "html_url": "https://github.com/xxbubziexx/scanscribe/releases/tag/v9.9.9",
                    "draft": True,
                    "prerelease": False,
                },
            ),
        ]
    )

    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        s1 = await svc.check_github_release(force=True)
        s2 = await svc.check_github_release(force=True)

    assert s1.update_available is False
    assert s2.update_available is False
    assert svc._update_notification is None


@pytest.mark.asyncio
async def test_check_github_release_sanitizes_non_github_urls(monkeypatch):
    monkeypatch.delenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", raising=False)
    svc = UpdateNotifierService()

    mock_client = MagicMock()
    mock_client.get = AsyncMock(
        return_value=_mock_http_response(
            200,
            {
                "tag_name": "v2.5.0",
                "html_url": "javascript:alert(1)",
                "draft": False,
                "prerelease": False,
            },
        )
    )

    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        status = await svc.check_github_release(force=True)

    assert status.update_available is True
    assert status.release_url is None
    assert svc._update_notification is not None
    assert svc._update_notification.action_url is None


@pytest.mark.asyncio
async def test_check_github_release_handles_network_errors_and_disable_flag(monkeypatch):
    monkeypatch.setenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", "1")
    svc = UpdateNotifierService()

    with patch("app.services.update_notifier.get_async_client") as mock_get_client:
        disabled_status = await svc.check_github_release(force=False)
    assert disabled_status.checked is True
    assert disabled_status.update_available is False
    mock_get_client.assert_not_called()

    monkeypatch.delenv("SCANSCRIBE_DISABLE_UPDATE_CHECK", raising=False)
    mock_client = MagicMock()
    mock_client.get = AsyncMock(side_effect=httpx.ConnectTimeout("timed out"))

    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        err_status = await svc.check_github_release(force=True)

    assert err_status.checked is True
    assert err_status.update_available is False
    assert err_status.error == "timed out"
    assert svc._update_notification is None


def test_notifications_api_requires_auth():
    app.dependency_overrides.clear()
    client = TestClient(app)
    resp = client.get("/api/notifications")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_notifications_api_per_user_dismissal_and_admin_recheck(notif_ctx):
    _, active_user = notif_ctx

    mock_client = MagicMock()
    mock_client.get = AsyncMock(
        return_value=_mock_http_response(
            200,
            {
                "tag_name": "v2.3.0",
                "name": "ScanScribe v2.3.0",
                "html_url": "https://github.com/xxbubziexx/scanscribe/releases/tag/v2.3.0",
                "published_at": "2026-12-06T12:00:00Z",
                "body": "Performance improvements",
                "draft": False,
                "prerelease": False,
            },
        )
    )

    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        await notifier_service.check_github_release(force=True)

    client = TestClient(app)

    # User 1 sees unread update notification
    r1 = client.get("/api/notifications")
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["unread_count"] == 1
    assert body1["notifications"][0]["id"] == "github-release-v2.3.0"
    assert body1["update_status"]["update_available"] is True

    # Invalid notification ID rejected
    bad = client.post("/api/notifications/bad id with spaces/dismiss")
    assert bad.status_code == 400

    # User 1 dismisses notification
    d1 = client.post("/api/notifications/github-release-v2.3.0/dismiss")
    assert d1.status_code == 200
    assert d1.json() == {"notification_id": "github-release-v2.3.0", "dismissed": True}

    r1_after = client.get("/api/notifications").json()
    assert r1_after["unread_count"] == 0
    assert r1_after["notifications"] == []
    assert len(r1_after["all_notifications"]) == 1
    assert r1_after["all_notifications"][0]["dismissed"] is True

    # User 2 (non-admin) still sees the undismissed notification, and cannot force check-updates
    active_user["user"] = User(
        id=2,
        username="viewer",
        email="viewer@localhost",
        is_active=True,
        is_admin=False,
    )
    r2 = client.get("/api/notifications").json()
    assert r2["unread_count"] == 1
    assert r2["notifications"][0]["id"] == "github-release-v2.3.0"

    forbidden = client.post("/api/notifications/check-updates")
    assert forbidden.status_code == 403

    # Admin can force re-check
    active_user["user"] = User(
        id=1,
        username="admin",
        email="admin@localhost",
        is_active=True,
        is_admin=True,
    )
    with patch("app.services.update_notifier.resolve_current_version", return_value="2.1.1"), \
         patch("app.services.update_notifier.get_async_client", return_value=mock_client):
        recheck = client.post("/api/notifications/check-updates")
    assert recheck.status_code == 200
    assert recheck.json()["update_status"]["latest_version"] == "2.3.0"


def test_notification_config_and_severity_health_alerts(notif_ctx, monkeypatch, tmp_path):
    _, active_user = notif_ctx
    client = TestClient(app)

    # Non-admin cannot view or update notification config
    active_user["user"] = User(
        id=2,
        username="viewer",
        email="viewer@localhost",
        is_active=True,
        is_admin=False,
    )
    assert client.get("/api/notifications/config").status_code == 403
    assert client.put("/api/notifications/config", json=NotificationSettingsConfig().model_dump()).status_code == 403

    # Admin reads default config and updates threshold
    active_user["user"] = User(
        id=1,
        username="admin",
        email="admin@localhost",
        is_active=True,
        is_admin=True,
    )
    r_cfg = client.get("/api/notifications/config")
    assert r_cfg.status_code == 200
    cfg_body = r_cfg.json()
    assert cfg_body["pin_critical_banner"] is True
    assert cfg_body["rules"]["disk_critical"]["enabled"] is True

    cfg_body["rules"]["queue_backlog"] = NotificationRuleSettings(enabled=True, threshold=10).model_dump()
    r_save = client.put("/api/notifications/config", json=cfg_body)
    assert r_save.status_code == 200
    assert r_save.json()["rules"]["queue_backlog"]["threshold"] == 10

    # Trigger Critical (disk + streak), Warning (queue backlog + OpenRouter limit), and Info
    fake_proc = SimpleNamespace(
        consecutive_failures=4,
        last_failure_error="CUDA out of memory",
        model_load_error=None,
        get_queue_count=lambda: 15,
    )
    fake_watcher = SimpleNamespace(
        _ever_started=False,
        _intentionally_stopped=False,
        is_running=lambda: False,
    )
    audio_dir = tmp_path / "audio_storage"
    audio_dir.mkdir()
    db_file = tmp_path / "scanscribe.db"
    db_file.write_bytes(b"")

    monkeypatch.setattr(un, "get_processor", lambda: fake_proc)
    monkeypatch.setattr(un, "get_watcher_service", lambda: fake_watcher)
    monkeypatch.setattr(
        un,
        "get_settings",
        lambda: SimpleNamespace(output_dir=audio_dir, db_path=db_file, ingest_dir=tmp_path),
    )
    monkeypatch.setattr(
        un.shutil,
        "disk_usage",
        lambda _p: SimpleNamespace(total=100 * 1024**3, used=99 * 1024**3, free=int(0.8 * 1024**3)),
    )
    monkeypatch.setattr(
        OpenRouterRateLimitManager,
        "get_status",
        classmethod(lambda cls: {"is_rate_limited": True, "model": "test/model", "reset_time_formatted": "00:00 UTC"}),
    )

    notifier_service.register_notification(
        un.SystemNotification(
            id="info-test",
            category="info",
            severity="info",
            rule_id="retention_summary",
            admin_only=True,
            title="Cleanup Complete",
            message="Removed 50 rows",
            created_at="2026-12-13T10:00:00Z",
        )
    )

    res = client.get("/api/notifications")
    assert res.status_code == 200
    items = res.json()["notifications"]
    rule_ids = [n["rule_id"] for n in items]
    severities = [n["severity"] for n in items]

    # Critical alerts appear first, then warnings, then info
    assert "disk_critical" in rule_ids
    assert "cuda_oom_streak" in rule_ids
    assert "queue_backlog" in rule_ids
    assert "openrouter_limit" in rule_ids
    assert "retention_summary" in rule_ids
    assert severities == sorted(severities, key=lambda s: {"critical": 0, "warning": 1, "info": 2}[s])

    # Non-admin viewer sees 0 ops alerts when admin_only_ops_alerts=True
    active_user["user"] = User(
        id=2,
        username="viewer",
        email="viewer@localhost",
        is_active=True,
        is_admin=False,
    )
    r_viewer = client.get("/api/notifications").json()
    assert r_viewer["unread_count"] == 0

    # Admin dismiss-all clears active feed; resolved health conditions auto-clear
    active_user["user"] = User(
        id=1,
        username="admin",
        email="admin@localhost",
        is_active=True,
        is_admin=True,
    )
    r_dismiss_all = client.post("/api/notifications/dismiss-all")
    assert r_dismiss_all.status_code == 200
    assert r_dismiss_all.json()["dismissed_count"] == len(items)
    assert client.get("/api/notifications").json()["unread_count"] == 0
