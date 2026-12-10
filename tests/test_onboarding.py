"""Tests for first-run onboarding API, Scanner_Controller proxy routes, and config application."""
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi.testclient import TestClient

from app.config import get_settings, reload_settings
from app.database import init_db
from app.main import app
from app.models.event import SystemSetting
from app.models.user import User
from app.routes.auth import get_current_admin_user
from app.services.events_router_engine import OpenRouterRateLimitManager
from app.services.metadata_engine import get_metadata_config, invalidate_metadata_config_cache


def _isolated_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.database import Base

    db_file = tmp_path / "onboarding_test.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    return eng, Session


def test_onboarding_status_fresh_vs_existing_install(tmp_path, monkeypatch):
    """Unclaimed DB needs onboarding; first register keeps needs_onboarding=True; legacy DB without row stays False."""
    from app.routes.auth import register
    from app.schemas.user import UserCreate

    eng, Session = _isolated_db(tmp_path)
    db = Session()

    try:
        from app.database import get_db

        def _override_db():
            s = Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override_db
        monkeypatch.setattr("app.main.SessionLocal", Session)

        client = TestClient(app)

        # 1. Empty DB -> unclaimed, needs_onboarding=True, "/" redirects to /app/onboarding
        st0 = client.get("/api/onboarding/status")
        assert st0.status_code == 200
        assert st0.json()["claimed"] is False
        assert st0.json()["needs_onboarding"] is True

        root_res = client.get("/", follow_redirects=False)
        assert root_res.status_code == 307
        assert root_res.headers["location"] == "/app/onboarding"

        # 2. First user registers -> claimed=True, onboarding_completed={"completed": False}, needs_onboarding=True
        created = register(
            UserCreate(username="firstadmin", email="admin@example.com", password="Password123!"),
            db=db,
        )
        assert created.is_admin is True

        st1 = client.get("/api/onboarding/status")
        assert st1.status_code == 200
        assert st1.json()["claimed"] is True
        assert st1.json()["completed"] is False
        assert st1.json()["needs_onboarding"] is True

        # "/" now goes to /app/ (AppLayout handles routing admin to /onboarding)
        root_claimed = client.get("/", follow_redirects=False)
        assert root_claimed.status_code == 307
        assert root_claimed.headers["location"] == "/app/"

        # 3. Legacy claimed DB with no onboarding_completed row -> needs_onboarding=False
        db.query(SystemSetting).filter(SystemSetting.key == "onboarding_completed").delete()
        db.commit()

        st_legacy = client.get("/api/onboarding/status")
        assert st_legacy.status_code == 200
        assert st_legacy.json()["claimed"] is True
        assert st_legacy.json()["completed"] is True
        assert st_legacy.json()["needs_onboarding"] is False
    finally:
        app.dependency_overrides.clear()
        db.close()
        eng.dispose()


def test_onboarding_details_rbac_and_catalogs(tmp_path):
    """GET /api/onboarding/details enforces admin and returns 3 Whisper + 2 NER canonical options."""
    eng, Session = _isolated_db(tmp_path)
    from app.database import get_events_db

    def _override_events_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    try:
        client = TestClient(app)
        assert client.get("/api/onboarding/details").status_code == 401

        mock_admin = User(id=1, username="admin", is_active=True, is_admin=True)
        app.dependency_overrides[get_current_admin_user] = lambda: mock_admin
        app.dependency_overrides[get_events_db] = _override_events_db

        res = client.get("/api/onboarding/details")
        assert res.status_code == 200
        data = res.json()

        whisper_ids = [m["id"] for m in data["whisper_catalog"]]
        assert whisper_ids == [
            "scanscribe-public-safety-radio-v1.0.0",
            "whisper-small.en-police-radio",
            "whisper-small.en",
        ]
        ner_repos = [m["repo_id"] for m in data["ner_catalog"]]
        assert ner_repos == [
            "xxbubziexx/incident_NER_public-safety_v1.0.0",
            "xxbubziexx/incident_ner_v1",
        ]
        assert "hardware" in data and "ingest_dir" in data
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_scanner_controller_probe_discover_and_configure():
    """Verify Scanner_Controller proxy endpoints validate URLs, fetch state, and auto-link ingest_dir."""
    init_db()
    mock_admin = User(id=1, username="admin", is_active=True, is_admin=True)
    app.dependency_overrides[get_current_admin_user] = lambda: mock_admin
    settings = get_settings()

    try:
        client = TestClient(app)

        # Reject non-http URL
        bad = client.post(
            "/api/onboarding/scanner-controller/probe",
            json={"base_url": "ftp://127.0.0.1:8080"},
        )
        assert bad.status_code == 400

        # Mock probe GET responses
        health_resp = MagicMock()
        health_resp.raise_for_status = MagicMock()
        health_resp.json.return_value = {"status": "healthy", "scanner_a": {"connected": True, "model": "BCD996P2"}}

        cfg_resp = MagicMock()
        cfg_resp.raise_for_status = MagicMock()
        cfg_resp.json.return_value = {
            "scanner_a": {"port": "COM5", "model": "BCD996P2"},
            "feeder": {"enable_feeder": False, "inbox_directory": "C:/old"},
        }

        async def _mock_get(url, *args, **kwargs):
            if url.endswith("/api/health"):
                return health_resp
            if url.endswith("/api/config"):
                return cfg_resp
            r = MagicMock()
            r.raise_for_status = MagicMock()
            r.json.return_value = {"ports": [{"port": "COM5"}], "scanners": [], "devices": [], "models": []}
            return r

        posted_calls = []

        async def _mock_post(url, *args, **kwargs):
            posted_calls.append((url, kwargs.get("json")))
            r = MagicMock()
            r.raise_for_status = MagicMock()
            r.json.return_value = {"status": "success", "config": kwargs.get("json") or {}}
            return r

        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.get = AsyncMock(side_effect=_mock_get)
        mock_client.post = AsyncMock(side_effect=_mock_post)

        with patch("app.routes.onboarding.httpx.AsyncClient", return_value=mock_client):
            probe_res = client.post(
                "/api/onboarding/scanner-controller/probe",
                json={"base_url": "http://127.0.0.1:8080/"},
            )
            assert probe_res.status_code == 200
            assert probe_res.json()["reachable"] is True
            assert probe_res.json()["base_url"] == "http://127.0.0.1:8080"

            disc_res = client.post(
                "/api/onboarding/scanner-controller/discover",
                json={"base_url": "http://127.0.0.1:8080"},
            )
            assert disc_res.status_code == 200
            assert disc_res.json()["ports"] == [{"port": "COM5"}]

            conf_res = client.post(
                "/api/onboarding/scanner-controller/configure",
                json={
                    "base_url": "http://127.0.0.1:8080",
                    "scanner_a": {"port": "COM7", "model": "SDS200"},
                    "auto_link_ingest": True,
                    "test_dispatch": True,
                },
            )
            assert conf_res.status_code == 200
            assert conf_res.json()["ok"] is True

        assert len(posted_calls) == 2
        cfg_url, pushed_cfg = posted_calls[0]
        assert cfg_url == "http://127.0.0.1:8080/api/config"
        assert pushed_cfg["scanner_a"]["port"] == "COM7"
        assert pushed_cfg["scanner_a"]["model"] == "SDS200"
        assert pushed_cfg["feeder"]["enable_feeder"] is True
        assert pushed_cfg["feeder"]["feeder_mode"] == "DIRECTORY_DROP"
        assert pushed_cfg["feeder"]["inbox_directory"] == str(settings.ingest_dir)
        assert posted_calls[1][0] == "http://127.0.0.1:8080/api/feeder/dispatch_test"

        # Offline Scanner_Controller degrades cleanly in probe
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))
        with patch("app.routes.onboarding.httpx.AsyncClient", return_value=mock_client):
            offline_res = client.post(
                "/api/onboarding/scanner-controller/probe",
                json={"base_url": "http://127.0.0.1:9999"},
            )
            assert offline_res.status_code == 200
            assert offline_res.json()["reachable"] is False
    finally:
        app.dependency_overrides.clear()


def test_onboarding_apply_updates_config_metadata_and_skip(tmp_path):
    """POST /api/onboarding/apply updates config.yml, metadata profile priority, onboarding_completed, and restart flag."""
    settings = get_settings()
    config_path = Path(settings.config_path)
    original_content = config_path.read_text(encoding="utf-8") if config_path.exists() else None

    eng, Session = _isolated_db(tmp_path)
    from app.database import get_events_db

    def _override_events_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    mock_admin = User(id=1, username="admin", is_active=True, is_admin=True)
    app.dependency_overrides[get_current_admin_user] = lambda: mock_admin
    app.dependency_overrides[get_events_db] = _override_events_db
    OpenRouterRateLimitManager.reset()

    try:
        client = TestClient(app)

        mock_qp = MagicMock()
        mock_qp.running = True
        with patch("app.routes.onboarding.get_processor", return_value=mock_qp), \
             patch("app.routes.onboarding.task_manager.spawn"):
            res = client.post(
                "/api/onboarding/apply",
                json={
                    "source_mode": "sdrtrunk",
                    "whisper_model": "whisper-small.en",
                    "device": "cpu",
                    "workers": 6,
                    "pipeline_mode": "ner_only",
                    "ner_model_path": "./models/incident_NER_public-safety_v1.0.0",
                    "retention_days": 90,
                    "allow_public_registration": False,
                    "restart_if_needed": False,
                },
            )
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["requires_restart"] is True
        assert body["restarting"] is False
        assert any("Whisper model changed" in r for r in body["restart_reasons"])

        reloaded = get_settings().config
        assert reloaded.model.name == "whisper-small.en"
        assert reloaded.model.workers == 6
        assert reloaded.events_pipeline.enabled is False
        assert reloaded.events_pipeline.ner_only is True
        assert reloaded.events_pipeline.ner_model_path == "./models/incident_NER_public-safety_v1.0.0"
        assert reloaded.storage.retention_days == 90
        assert reloaded.auth.allow_public_registration is False

        db = Session()
        try:
            meta_cfg = get_metadata_config(db)
            assert meta_cfg.profiles[0].id == "sdrtrunk"
            assert meta_cfg.profiles[0].enabled is True

            row = db.query(SystemSetting).filter(SystemSetting.key == "onboarding_completed").first()
            assert row is not None
            saved = json.loads(row.value)
            assert saved["completed"] is True
            assert saved["source_mode"] == "sdrtrunk"
        finally:
            db.close()

        # Skip endpoint works and persists skipped flag
        with patch("app.routes.onboarding.get_processor", return_value=mock_qp):
            skip_res = client.post("/api/onboarding/skip")
        assert skip_res.status_code == 200
        assert skip_res.json()["ok"] is True
    finally:
        app.dependency_overrides.clear()
        invalidate_metadata_config_cache()
        OpenRouterRateLimitManager.reset()
        if original_content is not None:
            config_path.write_text(original_content, encoding="utf-8")
        reload_settings()
        eng.dispose()


def test_is_onboarding_pending_helper(tmp_path):
    """Verify is_onboarding_pending across empty, pending, legacy-claimed, and completed DBs."""
    from app.routes.onboarding import is_onboarding_pending

    eng, Session = _isolated_db(tmp_path)
    db = Session()
    try:
        assert is_onboarding_pending(db) is True

        db.add(User(username="admin", email="a@example.com", hashed_password="x", is_active=True, is_admin=True))
        db.commit()
        assert is_onboarding_pending(db) is False

        db.add(SystemSetting(key="onboarding_completed", value=json.dumps({"completed": False})))
        db.commit()
        assert is_onboarding_pending(db) is True

        row = db.query(SystemSetting).filter(SystemSetting.key == "onboarding_completed").first()
        row.value = json.dumps({"completed": True})
        db.commit()
        assert is_onboarding_pending(db) is False
    finally:
        db.close()
        eng.dispose()


def test_onboarding_apply_activates_deferred_runtime_without_restart(tmp_path):
    """When models were deferred at boot (queue_processor.running=False), apply activates runtime immediately."""
    settings = get_settings()
    config_path = Path(settings.config_path)
    original_content = config_path.read_text(encoding="utf-8") if config_path.exists() else None

    eng, Session = _isolated_db(tmp_path)
    from app.database import get_events_db

    def _override_events_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    mock_admin = User(id=1, username="admin", is_active=True, is_admin=True)
    app.dependency_overrides[get_current_admin_user] = lambda: mock_admin
    app.dependency_overrides[get_events_db] = _override_events_db

    try:
        client = TestClient(app)
        mock_qp = MagicMock()
        mock_qp.running = False
        spawned = []

        def _fake_spawn(coro, name=None):
            spawned.append(name)
            coro.close()
            return MagicMock()

        with patch("app.routes.onboarding.get_processor", return_value=mock_qp), \
             patch("app.routes.onboarding.task_manager.spawn", side_effect=_fake_spawn):
            res = client.post(
                "/api/onboarding/apply",
                json={
                    "source_mode": "scanner_controller",
                    "whisper_model": "whisper-small.en-police-radio",
                    "device": "cpu",
                    "workers": 4,
                    "pipeline_mode": "full",
                    "ner_model_path": "./models/incident_NER_public-safety_v1.0.0",
                    "restart_if_needed": True,
                },
            )
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["requires_restart"] is False
        assert body["restarting"] is False
        assert "onboarding-activate-runtime" in spawned
    finally:
        app.dependency_overrides.clear()
        invalidate_metadata_config_cache()
        if original_content is not None:
            config_path.write_text(original_content, encoding="utf-8")
        reload_settings()
        eng.dispose()
