"""Backend tests for clean, zero-leftover retention and audio/log purging."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event, text
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.database import Base, get_logs_db
from app.main import app
from app.models.chat import ChatMessage, ChatThread
from app.models.event import (
    EntityObservation,
    Event,
    EventTranscriptLink,
    Monitor,
    PipelineDebugLog,
    SpanStore,
    SystemSetting,
)
from app.models.hour_summary import HourSummary
from app.models.log_entry import LogEntry
from app.models.user import User
from app.routes import maintenance as maintenance_route
from app.routes.auth import get_current_active_user
from app.services import retention
from app.services.retention import (
    PROTECTED_TABLES,
    release_purge_lock,
    run_retention,
    try_acquire_purge_lock,
)
from app.utils.audio_paths import NOT_SAVED


@pytest.fixture()
def isolated_env(tmp_path):
    """Create an isolated file-backed SQLite DB (FKs enabled) and sharded audio dir."""
    db_file = tmp_path / "retention_test.db"
    audio_dir = tmp_path / "audio_storage"
    audio_dir.mkdir(parents=True, exist_ok=True)

    eng = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @sa_event.listens_for(eng, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    try:
        yield Session, eng, audio_dir
    finally:
        eng.dispose()


def _date_str(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d")


def _dt_days_ago(days_ago: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days_ago)


def _write_sharded_audio(audio_dir: Path, date_str: str, filename: str, payload: bytes = b"RIFFdata") -> tuple[Path, str]:
    y, m, d = date_str.split("-")
    dest_dir = audio_dir / y / m / d
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / filename
    dest.write_bytes(payload)
    return dest, f"audio_storage/{y}/{m}/{d}/{filename}"


def _seed_full_dataset(Session, audio_dir: Path):
    """Seed expired + fresh rows across log_entries, dependents, events, summaries, debug, and protected tables."""
    old_date = _date_str(45)
    fresh_date = _date_str(2)
    old_dt = _dt_days_ago(45)
    fresh_dt = _dt_days_ago(2)

    db = Session()
    try:
        user = User(
            username="admin_user",
            email="admin@scanscribe.local",
            hashed_password="x",
            is_active=True,
            is_admin=True,
        )
        monitor = Monitor(name="Iron Law", enabled=True)
        setting = SystemSetting(key="station_name", value="ScanScribe")
        db.add_all([user, monitor, setting])
        db.flush()

        thread = ChatThread(user_id=user.id, title="Intel Thread")
        db.add(thread)
        db.flush()
        chat_msg = ChatMessage(thread_id=thread.id, role="user", content="hello")
        db.add(chat_msg)

        old_audio_1, old_path_1 = _write_sharded_audio(audio_dir, old_date, "old_1.wav", b"1234567890")
        fresh_audio, fresh_path = _write_sharded_audio(audio_dir, fresh_date, "fresh.wav", b"12345")

        old_log_1 = LogEntry(
            filename="old_1.wav",
            timestamp=old_dt,
            log_date=old_date,
            audio_path=old_path_1,
            transcript="Unit 310 responding",
            talkgroup="FIRE",
        )
        old_log_2 = LogEntry(
            filename="old_2.wav",
            timestamp=old_dt,
            log_date=old_date,
            audio_path=NOT_SAVED,
            transcript="Copy 310",
            talkgroup="FIRE",
        )
        fresh_log = LogEntry(
            filename="fresh.wav",
            timestamp=fresh_dt,
            log_date=fresh_date,
            audio_path=fresh_path,
            transcript="Engine 14 on scene",
            talkgroup="FIRE",
        )
        db.add_all([old_log_1, old_log_2, fresh_log])
        db.flush()

        old_span = SpanStore(
            monitor_id=monitor.id,
            talkgroup="FIRE",
            transcript=old_log_1.transcript,
            log_entry_id=old_log_1.id,
            created_at=old_dt,
        )
        fresh_span = SpanStore(
            monitor_id=monitor.id,
            talkgroup="FIRE",
            transcript=fresh_log.transcript,
            log_entry_id=fresh_log.id,
            created_at=fresh_dt,
        )
        db.add_all([old_span, fresh_span])
        db.flush()

        old_obs = EntityObservation(
            span_store_id=old_span.id,
            monitor_id=monitor.id,
            talkgroup="FIRE",
            log_entry_id=old_log_1.id,
            ts=old_dt,
            label="UNIT",
            canonical="310",
            raw="310",
        )
        fresh_obs = EntityObservation(
            span_store_id=fresh_span.id,
            monitor_id=monitor.id,
            talkgroup="FIRE",
            log_entry_id=fresh_log.id,
            ts=fresh_dt,
            label="UNIT",
            canonical="Engine 14",
            raw="Engine 14",
        )
        db.add_all([old_obs, fresh_obs])

        closed_event = Event(
            event_id="EVT-OLD-CLOSED",
            monitor_id=monitor.id,
            status="closed",
            created_at=old_dt,
        )
        open_event = Event(
            event_id="EVT-OLD-OPEN",
            monitor_id=monitor.id,
            status="open",
            created_at=old_dt,
        )
        fresh_event = Event(
            event_id="EVT-FRESH",
            monitor_id=monitor.id,
            status="closed",
            created_at=fresh_dt,
        )
        db.add_all([closed_event, open_event, fresh_event])
        db.flush()

        db.add_all([
            EventTranscriptLink(event_id=closed_event.id, log_entry_id=old_log_1.id),
            EventTranscriptLink(event_id=open_event.id, log_entry_id=old_log_2.id),
            EventTranscriptLink(event_id=fresh_event.id, log_entry_id=fresh_log.id),
        ])

        db.add_all([
            HourSummary(summary_date=old_date, summary_hour=10, summary_text="old summary"),
            HourSummary(summary_date=fresh_date, summary_hour=10, summary_text="fresh summary"),
            PipelineDebugLog(created_at=old_dt, payload_json='{"action":"old"}'),
            PipelineDebugLog(created_at=fresh_dt, payload_json='{"action":"fresh"}'),
        ])

        # Orphan audio older than cutoff
        orphan_file, _ = _write_sharded_audio(audio_dir, _date_str(50), f"{_date_str(50).replace('-', '')}_orphan.wav", b"orphan")

        db.commit()
        return {
            "old_date": old_date,
            "fresh_date": fresh_date,
            "old_audio_1": old_audio_1,
            "fresh_audio": fresh_audio,
            "orphan_file": orphan_file,
            "old_log_ids": [old_log_1.id, old_log_2.id],
            "fresh_log_id": fresh_log.id,
        }
    finally:
        db.close()


def test_run_retention_dry_run_and_clean_apply_with_vacuum(isolated_env):
    Session, _eng, audio_dir = isolated_env
    seeded = _seed_full_dataset(Session, audio_dir)

    db = Session()
    try:
        # 1) Dry run: must report exact counts and perform zero mutations
        dry = run_retention(30, dry_run=True, vacuum=True, session=db, output_dir=str(audio_dir))
        assert dry.dry_run is True
        assert dry.log_entries == 2
        assert dry.audio_files_deleted == 1
        assert dry.audio_bytes_freed == 10
        assert dry.orphan_files_deleted == 1
        assert dry.span_store == 1
        assert dry.entity_observations == 1
        assert dry.event_links == 2
        assert dry.events == 1
        assert dry.events_skipped_open == 1
        assert dry.hour_summaries == 1
        assert dry.pipeline_debug_logs == 1
        assert dry.vacuumed is False
        assert seeded["old_audio_1"].exists()
        assert seeded["orphan_file"].exists()
        assert db.query(LogEntry).count() == 3

        # 2) Live run with VACUUM: zero leftovers, zero nulled FKs, protected tables untouched
        applied = run_retention(30, dry_run=False, vacuum=True, session=db, output_dir=str(audio_dir))
        assert applied.dry_run is False
        assert applied.log_entries == 2
        assert applied.audio_files_deleted == 1
        assert applied.audio_files_failed == 0
        assert applied.orphan_files_deleted == 1
        assert applied.empty_dirs_removed >= 2
        assert applied.span_store == 1
        assert applied.entity_observations == 1
        assert applied.event_links == 2
        assert applied.events == 1
        assert applied.events_skipped_open == 1
        assert applied.hour_summaries == 1
        assert applied.pipeline_debug_logs == 1
        assert applied.vacuumed is True

        assert not seeded["old_audio_1"].exists()
        assert not seeded["orphan_file"].exists()
        assert seeded["fresh_audio"].exists()
        assert not seeded["old_audio_1"].parent.exists()

        assert [r.id for r in db.query(LogEntry).all()] == [seeded["fresh_log_id"]]
        assert db.query(SpanStore).count() == 1
        assert db.query(SpanStore).filter(SpanStore.log_entry_id.is_(None)).count() == 0
        assert db.query(EntityObservation).count() == 1
        assert db.query(EntityObservation).filter(EntityObservation.log_entry_id.is_(None)).count() == 0
        assert db.query(EventTranscriptLink).count() == 1
        assert {e.event_id for e in db.query(Event).all()} == {"EVT-OLD-OPEN", "EVT-FRESH"}
        assert db.query(HourSummary).count() == 1
        assert db.query(PipelineDebugLog).count() == 1

        for table in PROTECTED_TABLES:
            count = db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            assert count == 1, f"Protected table {table} should remain intact"
    finally:
        db.close()


def test_run_retention_sweeps_legacy_nulled_fk_rows(isolated_env):
    Session, _eng, audio_dir = isolated_env
    old_dt = _dt_days_ago(45)
    fresh_dt = _dt_days_ago(1)

    db = Session()
    try:
        monitor = Monitor(name="Legacy", enabled=True)
        db.add(monitor)
        db.flush()

        old_orphan_span = SpanStore(
            monitor_id=monitor.id,
            talkgroup="LAW",
            transcript="old orphaned span",
            log_entry_id=None,
            created_at=old_dt,
        )
        fresh_orphan_span = SpanStore(
            monitor_id=monitor.id,
            talkgroup="LAW",
            transcript="fresh span",
            log_entry_id=None,
            created_at=fresh_dt,
        )
        db.add_all([old_orphan_span, fresh_orphan_span])
        db.flush()

        db.add_all([
            EntityObservation(
                span_store_id=old_orphan_span.id,
                monitor_id=monitor.id,
                talkgroup="LAW",
                log_entry_id=None,
                ts=old_dt,
                label="UNIT",
                canonical="101",
                raw="101",
            ),
            EntityObservation(
                span_store_id=fresh_orphan_span.id,
                monitor_id=monitor.id,
                talkgroup="LAW",
                log_entry_id=None,
                ts=fresh_dt,
                label="UNIT",
                canonical="102",
                raw="102",
            ),
        ])
        db.commit()

        report = run_retention(30, dry_run=False, session=db, output_dir=str(audio_dir))
        assert report.span_store == 1
        assert report.entity_observations == 1
        assert [s.transcript for s in db.query(SpanStore).all()] == ["fresh span"]
        assert [o.raw for o in db.query(EntityObservation).all()] == ["102"]
    finally:
        db.close()


def test_run_retention_keeps_db_row_when_audio_unlink_fails(isolated_env):
    Session, _eng, audio_dir = isolated_env
    old_date = _date_str(45)
    old_dt = _dt_days_ago(45)

    db = Session()
    try:
        monitor = Monitor(name="LockTest", enabled=True)
        db.add(monitor)
        db.flush()

        locked_audio, locked_path = _write_sharded_audio(audio_dir, old_date, "locked.wav", b"locked")
        ok_audio, ok_path = _write_sharded_audio(audio_dir, old_date, "ok.wav", b"okdata")

        locked_log = LogEntry(
            filename="locked.wav",
            timestamp=old_dt,
            log_date=old_date,
            audio_path=locked_path,
            transcript="locked clip",
        )
        ok_log = LogEntry(
            filename="ok.wav",
            timestamp=old_dt,
            log_date=old_date,
            audio_path=ok_path,
            transcript="ok clip",
        )
        db.add_all([locked_log, ok_log])
        db.flush()

        locked_span = SpanStore(monitor_id=monitor.id, transcript="locked clip", log_entry_id=locked_log.id, created_at=old_dt)
        ok_span = SpanStore(monitor_id=monitor.id, transcript="ok clip", log_entry_id=ok_log.id, created_at=old_dt)
        db.add_all([locked_span, ok_span])
        db.commit()

        orig_unlink = Path.unlink

        def guarded_unlink(self: Path, missing_ok: bool = False):
            if self.name == "locked.wav":
                raise PermissionError("file locked by test")
            return orig_unlink(self, missing_ok=missing_ok)

        with patch.object(Path, "unlink", new=guarded_unlink):
            report = run_retention(30, dry_run=False, session=db, output_dir=str(audio_dir))

        assert report.audio_files_failed == 1
        assert report.audio_files_deleted == 1
        assert report.log_entries == 1
        assert report.span_store == 1

        # Locked file & its DB row + dependents survived together — no orphan manufactured
        assert locked_audio.exists()
        assert not ok_audio.exists()
        assert [r.id for r in db.query(LogEntry).all()] == [locked_log.id]
        assert [s.id for s in db.query(SpanStore).all()] == [locked_span.id]
    finally:
        db.close()


def test_maintenance_purge_endpoint_auth_lock_and_breakdown(isolated_env, monkeypatch):
    Session, _eng, audio_dir = isolated_env
    _seed_full_dataset(Session, audio_dir)

    fake_settings = SimpleNamespace(output_dir=audio_dir)
    monkeypatch.setattr(retention, "get_settings", lambda: fake_settings)

    def _db_override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    current_user = User(id=1, username="viewer", email="v@local", is_active=True, is_admin=False)
    app.dependency_overrides[get_logs_db] = _db_override
    app.dependency_overrides[get_current_active_user] = lambda: current_user
    client = TestClient(app)

    try:
        # Non-admin must get 403
        r_forbidden = client.post("/api/maintenance/purge", json={"retention_days": 30})
        assert r_forbidden.status_code == 403

        # Switch to admin
        current_user.is_admin = True

        # Negative days rejected by Pydantic schema
        r_bad = client.post("/api/maintenance/purge", json={"retention_days": -1})
        assert r_bad.status_code == 422

        # Held lock yields 409 Conflict
        assert try_acquire_purge_lock() is True
        try:
            r_conflict = client.post("/api/maintenance/purge", json={"retention_days": 30})
            assert r_conflict.status_code == 409
        finally:
            release_purge_lock()

        # Dry run returns full breakdown without deleting rows
        r_dry = client.post(
            "/api/maintenance/purge",
            json={"retention_days": 30, "dry_run": True},
        )
        assert r_dry.status_code == 200
        dry_body = r_dry.json()
        assert dry_body["dry_run"] is True
        assert dry_body["log_entries"] == 2
        assert dry_body["span_store"] == 1
        assert dry_body["entity_observations"] == 1
        assert dry_body["pipeline_debug_logs"] == 1

        # Live purge succeeds and frees lock
        r_apply = client.post(
            "/api/maintenance/purge",
            json={"retention_days": 30, "dry_run": False, "vacuum": True},
        )
        assert r_apply.status_code == 200
        apply_body = r_apply.json()
        assert apply_body["dry_run"] is False
        assert apply_body["log_entries"] == 2
        assert apply_body["vacuumed"] is True

        # Lock was released cleanly
        assert try_acquire_purge_lock() is True
        release_purge_lock()
    finally:
        app.dependency_overrides.clear()


def test_logs_delete_and_bulk_delete_remove_dependents_cleanly(isolated_env, monkeypatch):
    Session, _eng, audio_dir = isolated_env
    seeded = _seed_full_dataset(Session, audio_dir)

    from app.routes import logs as logs_route
    monkeypatch.setattr(logs_route, "get_settings", lambda: SimpleNamespace(output_dir=audio_dir))

    def _db_override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    admin = User(id=1, username="admin", email="a@local", is_active=True, is_admin=True)
    app.dependency_overrides[get_logs_db] = _db_override
    app.dependency_overrides[get_current_active_user] = lambda: admin
    client = TestClient(app)

    try:
        # Single delete on old_log_1 must delete its span_store, entity_observations, and audio
        res_one = client.delete(f"/api/logs/{seeded['old_log_ids'][0]}")
        assert res_one.status_code == 200
        assert not seeded["old_audio_1"].exists()

        # Bulk delete on remaining logs (old_log_2 and fresh_log)
        res_bulk = client.post(
            "/api/logs/bulk-delete",
            json={"ids": [seeded["old_log_ids"][1], seeded["fresh_log_id"]]},
        )
        assert res_bulk.status_code == 200
        assert res_bulk.json()["deleted"] == 2
        assert not seeded["fresh_audio"].exists()

        db = Session()
        try:
            assert db.query(LogEntry).count() == 0
            assert db.query(SpanStore).count() == 0
            assert db.query(EntityObservation).count() == 0
            assert db.query(EventTranscriptLink).count() == 0
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()


def test_settings_audio_storage_purge_prunes_dirs_and_protects_failed_paths(isolated_env, monkeypatch):
    Session, _eng, audio_dir = isolated_env
    seeded = _seed_full_dataset(Session, audio_dir)

    from app.routes import settings as settings_route
    monkeypatch.setattr(settings_route, "get_settings", lambda: SimpleNamespace(output_dir=audio_dir))

    def _db_override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    current_user = User(id=1, username="viewer", email="v@local", is_active=True, is_admin=False)
    app.dependency_overrides[get_logs_db] = _db_override
    app.dependency_overrides[get_current_active_user] = lambda: current_user
    client = TestClient(app)

    try:
        # Non-admin blocked
        assert client.post("/api/settings/audio-storage/purge").status_code == 403

        # Admin purges, with one file failing unlink
        current_user.is_admin = True
        orig_unlink = Path.unlink

        def fail_fresh_unlink(self: Path, missing_ok: bool = False):
            if self.name == "fresh.wav":
                raise PermissionError("busy")
            return orig_unlink(self, missing_ok=missing_ok)

        with patch.object(Path, "unlink", new=fail_fresh_unlink):
            res = client.post("/api/settings/audio-storage/purge")

        assert res.status_code == 200
        body = res.json()
        assert body["deleted_files"] == 2  # old_1.wav + orphan.wav
        assert body["database_updated"] == 1  # only old_log_1 cleared to NOT_SAVED
        assert body["empty_dirs_removed"] >= 2
        assert len(body["errors"]) == 1

        db = Session()
        try:
            old_row = db.query(LogEntry).filter(LogEntry.id == seeded["old_log_ids"][0]).one()
            fresh_row = db.query(LogEntry).filter(LogEntry.id == seeded["fresh_log_id"]).one()
            assert old_row.audio_path == NOT_SAVED
            assert fresh_row.audio_path != NOT_SAVED
        finally:
            db.close()
    finally:
        app.dependency_overrides.clear()


def test_retention_config_put_updates_yaml_and_reloads(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.yml"
    cfg_file.write_text(
        "whisper:\n  model: base\nstorage:\n  save_audio_for_playback: true\n  sanitize_audio_filenames: true\n  retention_days: 30\n  cleanup_hour: 3\n",
        encoding="utf-8",
    )

    def _build_settings():
        data = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        st = data["storage"]
        return SimpleNamespace(
            config_path=cfg_file,
            config=SimpleNamespace(
                storage=SimpleNamespace(
                    save_audio_for_playback=st["save_audio_for_playback"],
                    sanitize_audio_filenames=st.get("sanitize_audio_filenames", True),
                    retention_days=st["retention_days"],
                    cleanup_hour=st["cleanup_hour"],
                )
            ),
        )

    reload_calls = 0

    def _reload():
        nonlocal reload_calls
        reload_calls += 1
        return _build_settings()

    monkeypatch.setattr(maintenance_route, "get_settings", _build_settings)
    monkeypatch.setattr(maintenance_route, "reload_settings", _reload)

    current_user = User(id=1, username="viewer", email="v@local", is_active=True, is_admin=False)
    app.dependency_overrides[get_current_active_user] = lambda: current_user
    client = TestClient(app)

    try:
        r_forbidden = client.put(
            "/api/maintenance/retention-config",
            json={
                "save_audio_for_playback": False,
                "sanitize_audio_filenames": False,
                "retention_days": 14,
                "cleanup_hour": 5,
            },
        )
        assert r_forbidden.status_code == 403

        current_user.is_admin = True
        r_ok = client.put(
            "/api/maintenance/retention-config",
            json={
                "save_audio_for_playback": False,
                "sanitize_audio_filenames": False,
                "retention_days": 14,
                "cleanup_hour": 5,
            },
        )
        assert r_ok.status_code == 200
        assert r_ok.json() == {
            "save_audio_for_playback": False,
            "sanitize_audio_filenames": False,
            "retention_days": 14,
            "cleanup_hour": 5,
        }
        assert reload_calls == 1

        persisted = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        assert persisted["whisper"]["model"] == "base"
        assert persisted["storage"] == {
            "save_audio_for_playback": False,
            "sanitize_audio_filenames": False,
            "retention_days": 14,
            "cleanup_hour": 5,
        }
    finally:
        app.dependency_overrides.clear()


def test_optimize_db_endpoint_auth_lock_and_modes(isolated_env, monkeypatch):
    Session, eng, audio_dir = isolated_env
    _seed_full_dataset(Session, audio_dir)
    db_file = Path(str(eng.url.database))

    monkeypatch.setattr(
        maintenance_route,
        "get_settings",
        lambda: SimpleNamespace(
            db_path=db_file,
            config=SimpleNamespace(
                storage=SimpleNamespace(
                    retention_days=30,
                    cleanup_hour=3,
                    save_audio_for_playback=True,
                )
            ),
        ),
    )

    def _db_override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    current_user = User(id=1, username="viewer", email="v@local", is_active=True, is_admin=False)
    app.dependency_overrides[get_logs_db] = _db_override
    app.dependency_overrides[get_current_active_user] = lambda: current_user
    client = TestClient(app)

    try:
        assert client.post("/api/maintenance/optimize-db", json={"mode": "optimize"}).status_code == 403

        current_user.is_admin = True
        assert try_acquire_purge_lock() is True
        try:
            assert client.post("/api/maintenance/optimize-db", json={"mode": "optimize"}).status_code == 409
        finally:
            release_purge_lock()

        r_cp = client.post("/api/maintenance/optimize-db", json={"mode": "checkpoint"})
        assert r_cp.status_code == 200
        cp_body = r_cp.json()
        assert cp_body["mode"] == "checkpoint"
        assert cp_body["checkpointed"] is True
        assert cp_body["vacuumed"] is False

        r_opt = client.post("/api/maintenance/optimize-db", json={"mode": "optimize"})
        assert r_opt.status_code == 200
        opt_body = r_opt.json()
        assert opt_body["mode"] == "optimize"
        assert opt_body["checkpointed"] is True
        assert opt_body["vacuumed"] is True
        assert opt_body["db_bytes_after"] > 0

        assert try_acquire_purge_lock() is True
        release_purge_lock()
    finally:
        app.dependency_overrides.clear()
