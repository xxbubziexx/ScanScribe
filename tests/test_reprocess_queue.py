"""Tests for idle-priority Whisper reprocessing queue, API, and local NER refresh."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.database import Base, get_logs_db
from app.main import app
from app.models.event import EntityObservation, Event, EventTranscriptLink, Monitor, SpanStore
from app.models.log_entry import LogEntry
from app.models.reprocess_job import ReprocessJob
from app.models.user import User
from app.routes.auth import get_current_active_user
from app.services.events.pipeline import refresh_local_ner_for_log
from app.services.queue_processor import QueueProcessor
from app.services.retention import delete_log_entry_dependents


@pytest.fixture()
def reprocess_env(tmp_path: Path):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    current_user = User(
        id=1,
        username="admin",
        email="admin@localhost",
        is_admin=True,
        is_active=True,
    )

    def _override_user():
        return current_user

    app.dependency_overrides[get_logs_db] = _override_db
    app.dependency_overrides[get_current_active_user] = _override_user

    settings = get_settings()
    orig_output = settings.output_dir
    orig_ingest = settings.ingest_dir
    settings.output_dir = str(tmp_path / "audio_storage")
    settings.ingest_dir = tmp_path / "ingest"
    Path(settings.output_dir).mkdir(parents=True, exist_ok=True)
    (Path(settings.ingest_dir) / "queue").mkdir(parents=True, exist_ok=True)

    try:
        yield {
            "Session": Session,
            "tmp_path": tmp_path,
            "audio_dir": Path(settings.output_dir),
            "user": current_user,
        }
    finally:
        settings.output_dir = orig_output
        settings.ingest_dir = orig_ingest
        app.dependency_overrides.clear()
        engine.dispose()


def _seed_audio(audio_dir: Path, rel: str = "2026/12/24/clip1.wav") -> Path:
    dest = audio_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"RIFFmockwavdata")
    return dest


def test_reprocess_api_enqueue_status_cancel_and_auth(reprocess_env):
    Session = reprocess_env["Session"]
    audio_dir = reprocess_env["audio_dir"]
    _seed_audio(audio_dir, "2026/12/24/ok.wav")
    _seed_audio(audio_dir, "2026/12/24/rev.wav")

    db = Session()
    ok_log = LogEntry(
        filename="ok.wav",
        timestamp=datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="audio_storage/2026/12/24/ok.wav",
        transcript="VAD_REJECTED",
        confidence=0.0,
        talkgroup="FIRE-1",
    )
    no_audio_log = LogEntry(
        filename="gone.wav",
        timestamp=datetime(2026, 12, 24, 12, 1, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="file not saved",
        transcript="Old text",
        confidence=0.4,
        talkgroup="FIRE-1",
    )
    rev_log = LogEntry(
        filename="rev.wav",
        timestamp=datetime(2026, 12, 24, 12, 2, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="audio_storage/2026/12/24/rev.wav",
        transcript="Reviewed text",
        is_reviewed=True,
        corrected_transcript="Reviewed text",
        confidence=0.9,
        talkgroup="FIRE-1",
    )
    db.add_all([ok_log, no_audio_log, rev_log])
    db.commit()
    ok_id, no_audio_id, rev_id = ok_log.id, no_audio_log.id, rev_log.id
    db.close()

    client = TestClient(app)

    # Non-admin denied on enqueue and cancel
    reprocess_env["user"].is_admin = False
    assert client.post("/api/logs/reprocess", json={"ids": [ok_id]}).status_code == 403
    assert client.post("/api/logs/reprocess/cancel", json={}).status_code == 403

    # Admin enqueue skips no-audio, reviewed (skip_reviewed=True), and missing
    reprocess_env["user"].is_admin = True
    r = client.post(
        "/api/logs/reprocess",
        json={"ids": [ok_id, no_audio_id, rev_id, 999999], "refresh_ner": True, "skip_reviewed": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["queued"] == 1
    assert body["queued_ids"] == [ok_id]
    assert body["skipped_no_audio"] == 1
    assert body["skipped_reviewed"] == 1
    assert body["skipped_missing"] == 1

    # Deduplicate already queued
    r_dup = client.post("/api/logs/reprocess", json={"ids": [ok_id]})
    assert r_dup.status_code == 200
    assert r_dup.json()["queued"] == 0
    assert r_dup.json()["already_queued"] == 1

    # Status reflects queued job
    r_status = client.get("/api/logs/reprocess/status")
    assert r_status.status_code == 200
    st = r_status.json()
    assert st["queued"] == 1
    assert st["running"] == 0
    assert st["queued_log_ids"] == [ok_id]

    # Cancel queued job
    r_cancel = client.post("/api/logs/reprocess/cancel", json={"log_ids": [ok_id]})
    assert r_cancel.status_code == 200
    assert r_cancel.json()["cancelled"] == 1

    st_after = client.get("/api/logs/reprocess/status").json()
    assert st_after["queued"] == 0
    assert st_after["queued_log_ids"] == []


def test_queue_processor_reprocess_updates_in_place_and_preserves_audio(reprocess_env):
    Session = reprocess_env["Session"]
    audio_dir = reprocess_env["audio_dir"]
    audio_file = _seed_audio(audio_dir, "2026/12/24/clip_reproc.wav")

    db = Session()
    log = LogEntry(
        filename="clip_reproc.wav",
        timestamp=datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="audio_storage/2026/12/24/clip_reproc.wav",
        transcript="garbled old text",
        confidence=0.31,
        language="en",
        talkgroup="EMS-1",
    )
    db.add(log)
    db.flush()
    job = ReprocessJob(log_entry_id=log.id, status="queued", refresh_ner=True, requested_by="admin")
    db.add(job)
    db.commit()
    log_id, job_id = log.id, job.id
    db.close()

    mock_engine = MagicMock()
    mock_engine.transcribe.return_value = {
        "transcript": "Unit 5 responding with SSN 123-45-6789",
        "confidence": 0.94,
        "language": "en",
        "processing_time": 1.25,
    }
    mock_engine.last_error = None
    mock_ws = MagicMock()
    mock_ws.broadcast = AsyncMock()

    with (
        patch("app.services.queue_processor.LogsSessionLocal", Session),
        patch("app.services.queue_processor.get_engine", return_value=mock_engine),
        patch("app.services.queue_processor.refresh_local_ner_for_log", return_value=True) as mock_ner,
    ):
        proc = QueueProcessor()
        proc.websocket_manager = mock_ws
        proc.audio_storage = audio_dir
        asyncio.run(proc._process_reprocess_job(job_id))

    assert audio_file.is_file()
    mock_engine.release_gpu_memory.assert_called()
    mock_ner.assert_called_once()
    ner_args = mock_ner.call_args.args
    assert ner_args[0] == log_id
    assert "[REDACTED]" in ner_args[2] or "123-45-6789" not in ner_args[2]

    db = Session()
    try:
        updated_log = db.query(LogEntry).filter(LogEntry.id == log_id).one()
        updated_job = db.query(ReprocessJob).filter(ReprocessJob.id == job_id).one()
        assert "123-45-6789" not in updated_log.transcript
        assert "Unit 5 responding" in updated_log.transcript
        assert updated_log.confidence == pytest.approx(0.94)
        assert updated_log.audio_path == "audio_storage/2026/12/24/clip_reproc.wav"
        assert updated_job.status == "completed"
        assert updated_job.previous_transcript == "garbled old text"
        assert updated_job.previous_confidence == pytest.approx(0.31)
    finally:
        db.close()


def test_queue_processor_reprocess_failure_releases_gpu_memory(reprocess_env):
    Session = reprocess_env["Session"]
    audio_dir = reprocess_env["audio_dir"]
    _seed_audio(audio_dir, "2026/12/24/fail.wav")

    db = Session()
    log = LogEntry(
        filename="fail.wav",
        timestamp=datetime(2026, 12, 24, 15, 5, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="audio_storage/2026/12/24/fail.wav",
        transcript="original",
        confidence=0.5,
        talkgroup="LAW-1",
    )
    db.add(log)
    db.flush()
    job = ReprocessJob(log_entry_id=log.id, status="queued", refresh_ner=False)
    db.add(job)
    db.commit()
    log_id, job_id = log.id, job.id
    db.close()

    mock_engine = MagicMock()
    mock_engine.transcribe.return_value = None
    mock_engine.last_error = "CUDA out of memory"
    mock_ws = MagicMock()
    mock_ws.broadcast = AsyncMock()

    with (
        patch("app.services.queue_processor.LogsSessionLocal", Session),
        patch("app.services.queue_processor.get_engine", return_value=mock_engine),
    ):
        proc = QueueProcessor()
        proc.websocket_manager = mock_ws
        proc.audio_storage = audio_dir
        asyncio.run(proc._process_reprocess_job(job_id))

    mock_engine.release_gpu_memory.assert_called()
    db = Session()
    try:
        updated_log = db.query(LogEntry).filter(LogEntry.id == log_id).one()
        updated_job = db.query(ReprocessJob).filter(ReprocessJob.id == job_id).one()
        assert updated_log.transcript == "original"
        assert updated_job.status == "failed"
        assert "CUDA out of memory" in (updated_job.error or "")
    finally:
        db.close()


def test_refresh_local_ner_updates_span_in_place_without_breaking_event_links(reprocess_env):
    Session = reprocess_env["Session"]
    db = Session()
    mon = Monitor(name="Fire", talkgroup_ids='["FIRE-1"]', enabled=True)
    db.add(mon)
    db.flush()
    log = LogEntry(
        filename="ner.wav",
        timestamp=datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="audio_storage/2026/12/24/ner.wav",
        transcript="Engine 12 responding to 500 Oak St",
        talkgroup="FIRE-1",
    )
    db.add(log)
    db.flush()
    span = SpanStore(
        monitor_id=mon.id,
        talkgroup="FIRE-1",
        transcript="old transcript",
        log_entry_id=log.id,
        units="Engine 1",
    )
    db.add(span)
    db.flush()
    old_obs = EntityObservation(
        span_store_id=span.id,
        monitor_id=mon.id,
        talkgroup="FIRE-1",
        log_entry_id=log.id,
        label="UNIT",
        canonical="Engine 1",
        raw="Engine 1",
    )
    ev = Event(event_id="EVT-1", monitor_id=mon.id, status="open")
    db.add(ev)
    db.flush()
    link = EventTranscriptLink(event_id=ev.id, log_entry_id=log.id)
    db.add_all([old_obs, link])
    db.commit()
    span_id, log_id, mon_id, ev_id = span.id, log.id, mon.id, ev.id
    db.close()

    fake_analysis = {
        "entities": {"UNIT": ["Engine 12"], "ADDRESS": ["500 Oak St"]},
        "raw_output": [
            {"entity_group": "UNIT", "word": "Engine 12", "score": 0.96, "start": 0, "end": 9},
            {"entity_group": "ADDRESS", "word": "500 Oak St", "score": 0.91, "start": 24, "end": 34},
        ],
        "seq_label": "INITIAL_DISPATCH",
        "seq_score": 0.95,
        "suppressed_by_noise": False,
    }

    with (
        patch("app.services.events.pipeline.EventsSessionLocal", Session),
        patch("app.services.events.pipeline.ensure_ner_model_loaded", return_value=True),
        patch("app.services.events.pipeline.is_events_pipeline_active", return_value=True),
        patch("app.services.events.pipeline.analyze_transcript", return_value=fake_analysis),
    ):
        cfg = get_settings().config.events_pipeline
        orig_path = cfg.ner_model_path
        cfg.ner_model_path = "./fake-ner"
        try:
            ok = refresh_local_ner_for_log(
                log_id,
                "FIRE-1",
                "Engine 12 responding to 500 Oak St",
                datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc),
            )
        finally:
            cfg.ner_model_path = orig_path

    assert ok is True
    db = Session()
    try:
        refreshed = db.query(SpanStore).filter(SpanStore.id == span_id).one()
        assert refreshed.transcript == "Engine 12 responding to 500 Oak St"
        assert refreshed.units == "Engine 12"
        assert refreshed.addresses == "500 Oak St"
        assert refreshed.seq_label == "INITIAL_DISPATCH"
        obs = db.query(EntityObservation).filter(EntityObservation.span_store_id == span_id).all()
        assert {(o.label, o.raw) for o in obs} == {("UNIT", "Engine 12"), ("ADDRESS", "500 Oak St")}
        # EventTranscriptLink remains intact pointing to same log_entry_id
        ln = db.query(EventTranscriptLink).filter(EventTranscriptLink.event_id == ev_id).one()
        assert ln.log_entry_id == log_id
        assert refreshed.monitor_id == mon_id
    finally:
        db.close()


def test_delete_log_entry_dependents_cleans_reprocess_jobs(reprocess_env):
    Session = reprocess_env["Session"]
    db = Session()
    log = LogEntry(
        filename="del.wav",
        timestamp=datetime(2026, 12, 24, 17, 0, tzinfo=timezone.utc),
        log_date="2026-12-24",
        audio_path="file not saved",
        transcript="bye",
        talkgroup="FIRE-1",
    )
    db.add(log)
    db.flush()
    db.add(ReprocessJob(log_entry_id=log.id, status="queued"))
    db.commit()
    lid = log.id

    delete_log_entry_dependents(db, [lid])
    db.commit()
    assert db.query(ReprocessJob).filter(ReprocessJob.log_entry_id == lid).count() == 0
    db.close()
