"""Integration tests for Database Overview, Audio Logs bulk ZIP, and NER CSV Exporter."""
import csv
import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register all ORM tables on Base.metadata
from app.config import get_settings
from app.database import Base, get_events_db, get_logs_db
from app.main import app
from app.models.event import (
    EntityObservation,
    Event,
    EventTranscriptLink,
    Monitor,
    SpanStore,
    SystemSetting,
)
from app.models.log_entry import LogEntry
from app.models.user import User
from app.routes.auth import get_current_user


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
def db_ctx():
    """Isolated SQLite session factory + FastAPI dependency overrides."""
    eng, Session = _make_sqlite_session()
    active_user = {"user": User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)}

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    def _override_user():
        return active_user["user"]

    app.dependency_overrides[get_logs_db] = _override_db
    app.dependency_overrides[get_events_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user

    try:
        yield Session, active_user
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def _seed_dashboard_data(Session, audio_dir: Path):
    """Populate realistic logs, monitors, spans, observations, and events."""
    db = Session()
    try:
        today = datetime.now().date()
        now_local = datetime.now()
        yesterday_local = now_local - timedelta(days=1)

        # Save one real audio file under audio_dir
        rel_audio = f"{today.strftime('%Y/%m/%d')}/clip1.wav"
        real_audio = audio_dir / rel_audio
        real_audio.parent.mkdir(parents=True, exist_ok=True)
        real_audio.write_bytes(b"RIFFtestwavdata")

        log1 = LogEntry(
            filename="clip1.wav",
            timestamp=now_local,
            log_date=today.isoformat(),
            duration=12.5,
            file_size=real_audio.stat().st_size,
            audio_path=f"audio_storage/{rel_audio}",
            transcript="Engine 1 responding to 123 Main St for structure fire",
            confidence=0.94,
            talkgroup="FIRE-DISP",
            is_reviewed=True,
            corrected_transcript="Engine 1 responding to 123 Main St for structure fire",
            is_deleted=False,
        )
        log2 = LogEntry(
            filename="clip2.wav",
            timestamp=yesterday_local,
            log_date=(today - timedelta(days=1)).isoformat(),
            duration=7.0,
            file_size=2048,
            audio_path="file not saved",
            transcript="Medic 4 en route to 123 Main St",
            confidence=0.88,
            talkgroup="EMS-TAC",
            is_reviewed=False,
            is_deleted=False,
        )
        log_deleted = LogEntry(
            filename="deleted.wav",
            timestamp=now_local,
            log_date=today.isoformat(),
            duration=5.0,
            file_size=1024,
            audio_path="file not saved",
            transcript="Deleted entry must be excluded",
            talkgroup="FIRE-DISP",
            is_deleted=True,
        )
        db.add_all([log1, log2, log_deleted])
        db.flush()

        mon = Monitor(
            name="County Fire & EMS",
            enabled=True,
            talkgroup_ids='["FIRE-DISP", "EMS-TAC"]',
            keyword_config='["EVT_TYPE"]',
        )
        db.add(mon)
        db.flush()

        span1 = SpanStore(
            monitor_id=mon.id,
            talkgroup="FIRE-DISP",
            transcript=log1.transcript,
            evt_type="structure fire",
            units="Engine 1",
            addresses="123 Main St",
            log_entry_id=log1.id,
            created_at=datetime.now(timezone.utc),
        )
        span2 = SpanStore(
            monitor_id=mon.id,
            talkgroup="EMS-TAC",
            transcript=log2.transcript,
            units="Medic 4",
            addresses="123 Main St",
            log_entry_id=log2.id,
            created_at=datetime.now(timezone.utc),
        )
        db.add_all([span1, span2])
        db.flush()

        obs = [
            EntityObservation(
                span_store_id=span1.id,
                monitor_id=mon.id,
                talkgroup="FIRE-DISP",
                log_entry_id=log1.id,
                ts=datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc),
                label="UNIT",
                canonical="Engine 1",
                raw="Engine 1",
            ),
            EntityObservation(
                span_store_id=span1.id,
                monitor_id=mon.id,
                talkgroup="FIRE-DISP",
                log_entry_id=log1.id,
                ts=datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc),
                label="ADDRESS",
                canonical="123 Main St",
                raw="123 Main St",
            ),
            EntityObservation(
                span_store_id=span2.id,
                monitor_id=mon.id,
                talkgroup="EMS-TAC",
                log_entry_id=log2.id,
                ts=datetime(2026, 11, 24, 13, 0, 0, tzinfo=timezone.utc),
                label="ADDRESS",
                canonical="123 Main St",
                raw="123 Main St",
            ),
            EntityObservation(
                span_store_id=span2.id,
                monitor_id=mon.id,
                talkgroup="EMS-TAC",
                log_entry_id=log2.id,
                ts=datetime(2026, 11, 24, 13, 0, 0, tzinfo=timezone.utc),
                label="UNIT",
                canonical="Medic 4",
                raw="Medic 4",
            ),
        ]
        db.add_all(obs)

        ev = Event(
            event_id="evt_test_001",
            monitor_id=mon.id,
            status="open",
            event_type="Structure Fire",
            created_at=datetime.now(timezone.utc),
        )
        db.add(ev)
        db.add(SystemSetting(key="audio_layout", value="sharded"))
        db.commit()

        return {
            "log1_id": log1.id,
            "log2_id": log2.id,
            "log_deleted_id": log_deleted.id,
            "monitor_id": mon.id,
            "obs_ids": [o.id for o in obs],
        }
    finally:
        db.close()


def test_maintenance_overview_admin_only_and_metrics(db_ctx, tmp_path):
    """GET /api/maintenance/overview enforces admin role and returns accurate counts and telemetry."""
    Session, active_user = db_ctx
    _seed_dashboard_data(Session, tmp_path)
    client = TestClient(app)

    # Non-admin must get 403
    active_user["user"] = User(id=2, username="viewer", email="viewer@localhost", is_active=True, is_admin=False)
    r_forbidden = client.get("/api/maintenance/overview")
    assert r_forbidden.status_code == 403

    # Admin succeeds
    active_user["user"] = User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)
    r = client.get("/api/maintenance/overview")
    assert r.status_code == 200
    body = r.json()

    tables_by_key = {t["key"]: t for t in body["tables"]}
    # Soft-deleted entry must be excluded
    assert tables_by_key["logs"]["row_count"] == 2
    assert tables_by_key["logs"]["secondary_value"] == "1"  # 1 reviewed
    assert tables_by_key["spans"]["row_count"] == 2
    assert tables_by_key["entities"]["row_count"] == 4
    assert tables_by_key["entities"]["secondary_value"] == "3"  # Engine 1, 123 Main St, Medic 4
    assert tables_by_key["events"]["row_count"] == 1
    assert tables_by_key["events"]["secondary_value"] == "1"  # 1 open
    assert tables_by_key["monitors"]["row_count"] == 1

    ner = body["ner"]
    assert ner["total_logs"] == 2
    assert ner["covered_logs"] == 2
    assert ner["coverage_pct"] == 100.0
    assert ner["total_observations"] == 4
    labels = {item["label"]: item for item in ner["labels"]}
    assert labels["ADDRESS"]["total_count"] == 2
    assert labels["ADDRESS"]["unique_raw_count"] == 1
    assert labels["UNIT"]["total_count"] == 2
    assert labels["UNIT"]["unique_raw_count"] == 2

    storage = body["storage"]
    assert storage["audio_files_count"] == 1
    assert storage["audio_layout"] == "sharded"
    assert storage["page_size"] > 0
    assert len(body["daily_volume"]) == 7
    assert body["logs_last_24h"] >= 1
    assert any(tg["talkgroup"] == "FIRE-DISP" for tg in body["top_talkgroups_24h"])


def test_logs_talkgroup_filter_and_bulk_zip_download(db_ctx, tmp_path):
    """GET /api/logs?talkgroup= filters accurately and POST /api/logs/bulk-download builds audio+CSV ZIP."""
    Session, _ = db_ctx
    seeded = _seed_dashboard_data(Session, tmp_path)
    client = TestClient(app)

    # Talkgroup filter
    r_tg = client.get("/api/logs", params={"talkgroup": "EMS-TAC"})
    assert r_tg.status_code == 200
    tg_data = r_tg.json()
    assert tg_data["total"] == 1
    assert tg_data["logs"][0]["id"] == seeded["log2_id"]

    # Empty IDs rejected by schema validation
    r_empty = client.post("/api/logs/bulk-download", json={"ids": []})
    assert r_empty.status_code == 422

    # Bulk download with 1 real audio file + 1 missing/unsaved file + 1 soft-deleted ID
    settings = get_settings()
    with patch.object(settings, "output_dir", str(tmp_path)):
        r_zip = client.post(
            "/api/logs/bulk-download",
            json={"ids": [seeded["log1_id"], seeded["log2_id"], seeded["log_deleted_id"]]},
        )

    assert r_zip.status_code == 200
    assert r_zip.headers["content-type"] == "application/zip"
    assert int(r_zip.headers["content-length"]) == len(r_zip.content)
    assert r_zip.headers["x-export-count"] == "2"
    assert r_zip.headers["x-audio-count"] == "1"

    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        names = zf.namelist()
        assert "metadata.csv" in names
        audio_entries = [n for n in names if n.startswith("audio/")]
        assert len(audio_entries) == 1
        assert zf.read(audio_entries[0]) == b"RIFFtestwavdata"

        meta_rows = list(csv.DictReader(io.StringIO(zf.read("metadata.csv").decode("utf-8"))))
        assert len(meta_rows) == 2
        by_id = {int(row["id"]): row for row in meta_rows}
        assert by_id[seeded["log1_id"]]["audio_included"] == "True"
        assert by_id[seeded["log1_id"]]["audio_file"] == audio_entries[0]
        assert by_id[seeded["log2_id"]]["audio_included"] == "False"
        assert by_id[seeded["log2_id"]]["audio_file"] == ""


def test_entities_csv_export_all_modes(db_ctx, tmp_path):
    """POST /api/events/entities/export-csv supports single/multi-label, dedupe, context, and selected IDs."""
    Session, _ = db_ctx
    seeded = _seed_dashboard_data(Session, tmp_path)
    client = TestClient(app)

    # Mode 1: Single label, raw only, no dedupe -> 1-column CSV
    r1 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["ADDRESS"], "deduplicate": False, "include_context": False},
    )
    assert r1.status_code == 200
    assert int(r1.headers["content-length"]) == len(r1.content)
    assert r1.headers["x-row-count"] == "2"
    rows1 = list(csv.reader(io.StringIO(r1.text)))
    assert rows1[0] == ["raw"]
    assert rows1[1:] == [["123 Main St"], ["123 Main St"]]

    # Mode 2a: Single label, deduplicated with counts
    r2a = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["ADDRESS"], "deduplicate": True, "include_counts": True, "include_context": False},
    )
    assert r2a.status_code == 200
    rows2a = list(csv.reader(io.StringIO(r2a.text)))
    assert rows2a[0] == ["raw", "count"]
    assert rows2a[1] == ["123 Main St", "2"]

    # Mode 2b: Multi-label, deduplicated without counts
    r2b = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["UNIT", "ADDRESS"], "deduplicate": True, "include_counts": False, "include_context": False},
    )
    assert r2b.status_code == 200
    rows2b = list(csv.reader(io.StringIO(r2b.text)))
    assert rows2b[0] == ["label", "raw"]
    assert len(rows2b) == 4  # header + 3 unique (label, raw) pairs

    # Mode 3: With context, non-deduplicated -> includes transcript from SpanStore join
    r3 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["UNIT"], "deduplicate": False, "include_context": True, "talkgroup": "FIRE"},
    )
    assert r3.status_code == 200
    assert r3.headers["x-row-count"] == "1"
    rows3 = list(csv.DictReader(io.StringIO(r3.text)))
    assert len(rows3) == 1
    assert rows3[0]["raw"] == "Engine 1"
    assert "structure fire" in rows3[0]["transcript"]

    # Mode 4: With context + deduplicated -> aggregated talkgroups and first/last seen
    r4 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["ADDRESS"], "deduplicate": True, "include_context": True},
    )
    assert r4.status_code == 200
    rows4 = list(csv.DictReader(io.StringIO(r4.text)))
    assert len(rows4) == 1
    assert rows4[0]["count"] == "2"
    assert rows4[0]["talkgroups"] == "EMS-TAC | FIRE-DISP"

    # Mode 5: Selected observation IDs only
    r5 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["UNIT", "ADDRESS"], "ids": [seeded["obs_ids"][0]], "deduplicate": False, "include_context": False},
    )
    assert r5.status_code == 200
    assert r5.headers["x-row-count"] == "1"
    rows5 = list(csv.reader(io.StringIO(r5.text)))
    assert rows5[1] == ["UNIT", "Engine 1"]


def test_monitor_delete_impact_and_cascade(db_ctx, tmp_path):
    """GET /api/events/monitors/{id}/delete-impact reports exact cascade counts and DELETE preserves log_entries."""
    Session, _ = db_ctx
    seeded = _seed_dashboard_data(Session, tmp_path)

    # Link a transcript to the seeded event so event_links_count == 1
    db = Session()
    try:
        ev = db.query(Event).filter(Event.monitor_id == seeded["monitor_id"]).first()
        db.add(EventTranscriptLink(event_id=ev.id, log_entry_id=seeded["log1_id"]))
        db.commit()
    finally:
        db.close()

    client = TestClient(app)

    # 404 on missing monitor
    r_missing = client.get("/api/events/monitors/99999/delete-impact")
    assert r_missing.status_code == 404

    # Exact counts on seeded monitor
    r_impact = client.get(f"/api/events/monitors/{seeded['monitor_id']}/delete-impact")
    assert r_impact.status_code == 200
    impact = r_impact.json()
    assert impact["monitor_id"] == seeded["monitor_id"]
    assert impact["monitor_name"] == "County Fire & EMS"
    assert impact["events_count"] == 1
    assert impact["event_links_count"] == 1
    assert impact["span_store_count"] == 2
    assert impact["entity_observations_count"] == 4
    assert impact["total_dependent_rows"] == 8

    # Deleting the monitor cascades all 4 dependent tables while preserving log_entries
    r_del = client.delete(f"/api/events/monitors/{seeded['monitor_id']}")
    assert r_del.status_code == 200

    verify_db = Session()
    try:
        assert verify_db.query(Monitor).count() == 0
        assert verify_db.query(Event).count() == 0
        assert verify_db.query(EventTranscriptLink).count() == 0
        assert verify_db.query(SpanStore).count() == 0
        assert verify_db.query(EntityObservation).count() == 0
        # Transmissions (log_entries) are preserved
        assert verify_db.query(LogEntry).filter(LogEntry.is_deleted.is_not(True)).count() == 2
    finally:
        verify_db.close()


def test_logs_multi_talkgroup_filter_and_export(db_ctx):
    """GET /api/logs and /api/logs/export support repeated talkgroup parameters."""
    Session, _ = db_ctx
    now_local = datetime.now()
    db = Session()
    try:
        db.add_all(
            [
                LogEntry(
                    filename="tg_fire.mp3",
                    timestamp=now_local,
                    log_date=now_local.date().isoformat(),
                    duration=5.0,
                    file_size=1024,
                    audio_path="audio_storage/tg_fire.mp3",
                    transcript="Engine 1 on scene",
                    confidence=0.9,
                    talkgroup="FIRE-DISP",
                ),
                LogEntry(
                    filename="tg_ems.mp3",
                    timestamp=now_local - timedelta(minutes=1),
                    log_date=now_local.date().isoformat(),
                    duration=4.0,
                    file_size=1024,
                    audio_path="audio_storage/tg_ems.mp3",
                    transcript="Medic 2 responding",
                    confidence=0.88,
                    talkgroup="EMS-TAC",
                ),
                LogEntry(
                    filename="tg_pd.mp3",
                    timestamp=now_local - timedelta(minutes=2),
                    log_date=now_local.date().isoformat(),
                    duration=3.0,
                    file_size=1024,
                    audio_path="audio_storage/tg_pd.mp3",
                    transcript="Unit 4 clear",
                    confidence=0.85,
                    talkgroup="PD-DISP",
                ),
                LogEntry(
                    filename="tg_empty.mp3",
                    timestamp=now_local - timedelta(minutes=3),
                    log_date=now_local.date().isoformat(),
                    duration=2.0,
                    file_size=1024,
                    audio_path="audio_storage/tg_empty.mp3",
                    transcript="Unlabeled carrier",
                    confidence=0.8,
                    talkgroup=None,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    client = TestClient(app)

    # Single talkgroup still works
    r_single = client.get("/api/logs", params=[("talkgroup", "FIRE-DISP")])
    assert r_single.status_code == 200
    assert [row["talkgroup"] for row in r_single.json()["logs"]] == ["FIRE-DISP"]

    # Multiple talkgroups return union
    r_multi = client.get("/api/logs", params=[("talkgroup", "FIRE-DISP"), ("talkgroup", "EMS-TAC")])
    assert r_multi.status_code == 200
    assert {row["talkgroup"] for row in r_multi.json()["logs"]} == {"FIRE-DISP", "EMS-TAC"}

    # Mixing N/A with named talkgroup includes null/empty talkgroup
    r_na = client.get("/api/logs", params=[("talkgroup", "N/A"), ("talkgroup", "FIRE-DISP")])
    assert r_na.status_code == 200
    assert {row["filename"] for row in r_na.json()["logs"]} == {"tg_fire.mp3", "tg_empty.mp3"}

    # Export CSV respects multiple talkgroups
    r_export = client.get("/api/logs/export", params=[("talkgroup", "FIRE-DISP"), ("talkgroup", "EMS-TAC")])
    assert r_export.status_code == 200
    assert int(r_export.headers["content-length"]) == len(r_export.content)
    assert r_export.headers["x-export-count"] == "2"
    csv_rows = list(csv.reader(io.StringIO(r_export.text)))
    assert len(csv_rows) == 3  # header + 2 matching rows
    exported_tgs = {row[2] for row in csv_rows[1:]}
    assert exported_tgs == {"FIRE-DISP", "EMS-TAC"}


def test_modernbert_classification_api_filters_logs_and_csv(db_ctx):
    """Verify ModernBERT seq_label, confidence, offsets, and filters across span-store, entities, CSV, and logs."""
    Session, _ = db_ctx
    now_local = datetime.now()
    db = Session()
    try:
        log_disp = LogEntry(
            filename="disp.mp3",
            timestamp=now_local,
            log_date=now_local.date().isoformat(),
            duration=6.0,
            file_size=4096,
            audio_path="audio_storage/disp.mp3",
            transcript="Engine 3104 responding to structure fire",
            confidence=0.95,
            talkgroup="FIRE-DISP",
        )
        log_noise = LogEntry(
            filename="noise.mp3",
            timestamp=now_local - timedelta(seconds=10),
            log_date=now_local.date().isoformat(),
            duration=1.5,
            file_size=1024,
            audio_path="audio_storage/noise.mp3",
            transcript="Thank you for watching.",
            confidence=0.80,
            talkgroup="FIRE-DISP",
        )
        log_plain = LogEntry(
            filename="plain.mp3",
            timestamp=now_local - timedelta(seconds=20),
            log_date=now_local.date().isoformat(),
            duration=2.0,
            file_size=1024,
            audio_path="audio_storage/plain.mp3",
            transcript="Unmonitored channel traffic",
            confidence=0.90,
            talkgroup="UNMON",
        )
        db.add_all([log_disp, log_noise, log_plain])
        db.flush()

        mon = Monitor(name="County Fire", enabled=True, talkgroup_ids='["FIRE-DISP"]', keyword_config='["EVT_TYPE"]')
        db.add(mon)
        db.flush()

        sp_disp = SpanStore(
            monitor_id=mon.id,
            talkgroup="FIRE-DISP",
            transcript=log_disp.transcript,
            units="3104",
            evt_type="structure fire",
            seq_label="INITIAL_DISPATCH",
            seq_score=0.99,
            suppressed_by_noise=False,
            log_entry_id=log_disp.id,
            created_at=datetime.now(timezone.utc),
        )
        sp_noise = SpanStore(
            monitor_id=mon.id,
            talkgroup="FIRE-DISP",
            transcript=log_noise.transcript,
            seq_label="NOISE_OR_GARBLED",
            seq_score=0.98,
            suppressed_by_noise=True,
            log_entry_id=log_noise.id,
            created_at=datetime.now(timezone.utc),
        )
        db.add_all([sp_disp, sp_noise])
        db.flush()

        db.add_all([
            EntityObservation(
                span_store_id=sp_disp.id,
                monitor_id=mon.id,
                talkgroup="FIRE-DISP",
                log_entry_id=log_disp.id,
                ts=datetime.now(timezone.utc),
                label="UNIT",
                canonical="3104",
                raw="3104",
                confidence=0.995,
                start_char=7,
                end_char=11,
            ),
            EntityObservation(
                span_store_id=sp_disp.id,
                monitor_id=mon.id,
                talkgroup="FIRE-DISP",
                log_entry_id=log_disp.id,
                ts=datetime.now(timezone.utc),
                label="EVT_TYPE",
                canonical="structure fire",
                raw="structure fire",
                confidence=0.72,
                start_char=26,
                end_char=40,
            ),
        ])
        db.commit()
        disp_log_id, plain_log_id = log_disp.id, log_plain.id
    finally:
        db.close()

    client = TestClient(app)

    # 1. /api/events/span-store filters + observations payload
    r_spans_all = client.get("/api/events/span-store")
    assert r_spans_all.status_code == 200
    assert r_spans_all.json()["total"] == 2

    r_spans_clean = client.get("/api/events/span-store", params={"hide_noise": "true"})
    assert r_spans_clean.status_code == 200
    assert r_spans_clean.json()["total"] == 1
    item0 = r_spans_clean.json()["items"][0]
    assert item0["seq_label"] == "INITIAL_DISPATCH"
    assert item0["seq_score"] == pytest.approx(0.99)
    assert len(item0["observations"]) == 2
    assert item0["observations"][0]["start_char"] == 7
    assert item0["observations"][0]["end_char"] == 11

    r_spans_ent = client.get("/api/events/span-store", params={"entity_label": "UNIT"})
    assert r_spans_ent.status_code == 200
    assert r_spans_ent.json()["total"] == 1

    # 2. /api/events/entities max_confidence + parent seq_label join + sorting by confidence
    r_ent_low = client.get("/api/events/entities", params={"max_confidence": 0.75})
    assert r_ent_low.status_code == 200
    ent_data = r_ent_low.json()
    assert ent_data["total"] == 1
    assert ent_data["items"][0]["raw"] == "structure fire"
    assert ent_data["items"][0]["seq_label"] == "INITIAL_DISPATCH"
    assert ent_data["items"][0]["confidence"] == pytest.approx(0.72)

    # 3. Export CSV includes confidence, seq_label, seq_score (Mode 3) and avg_confidence (Mode 4)
    r_csv3 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["UNIT", "EVT_TYPE"], "include_context": True, "deduplicate": False, "max_confidence": 0.8},
    )
    assert r_csv3.status_code == 200
    csv3_rows = list(csv.DictReader(io.StringIO(r_csv3.text)))
    assert len(csv3_rows) == 1
    assert csv3_rows[0]["seq_label"] == "INITIAL_DISPATCH"
    assert csv3_rows[0]["confidence"] == "0.7200"

    r_csv4 = client.post(
        "/api/events/entities/export-csv",
        json={"labels": ["UNIT"], "include_context": True, "deduplicate": True, "seq_label": "INITIAL_DISPATCH"},
    )
    assert r_csv4.status_code == 200
    csv4_rows = list(csv.DictReader(io.StringIO(r_csv4.text)))
    assert len(csv4_rows) == 1
    assert csv4_rows[0]["avg_confidence"] == "0.9950"

    # 4. /api/logs includes compact classification summary only when SpanStore row exists
    r_logs = client.get("/api/logs")
    assert r_logs.status_code == 200
    logs_by_id = {row["id"]: row for row in r_logs.json()["logs"]}
    assert logs_by_id[disp_log_id]["classification"]["seq_label"] == "INITIAL_DISPATCH"
    assert logs_by_id[disp_log_id]["classification"]["entities"]["UNIT"] == ["3104"]
    assert logs_by_id[plain_log_id]["classification"] is None


def test_schema_tables_column_sorting(db_ctx):
    """All Database Schema list endpoints support asc/desc sorting across every column."""
    Session, _ = db_ctx
    db = Session()
    try:
        t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
        mon_a = Monitor(name="Alpha Dispatch", enabled=True, talkgroup_ids='["FIRE"]', keyword_config='["EVT_TYPE"]')
        mon_b = Monitor(name="Zulu EMS", enabled=True, talkgroup_ids='["EMS"]', keyword_config='["EVT_TYPE"]')
        db.add_all([mon_a, mon_b])
        db.flush()

        log_a = LogEntry(
            filename="alpha.wav",
            timestamp=t0,
            log_date="2026-12-01",
            duration=4.0,
            file_size=1000,
            transcript="Zebra call",
            confidence=0.60,
            talkgroup="FIRE",
            is_reviewed=True,
            corrected_transcript="Beta corrected",
            is_deleted=False,
        )
        log_b = LogEntry(
            filename="zulu.wav",
            timestamp=t0 + timedelta(minutes=5),
            log_date="2026-12-01",
            duration=15.0,
            file_size=5000,
            transcript="Alpha call",
            confidence=0.95,
            talkgroup="EMS",
            is_reviewed=True,
            corrected_transcript="Alpha corrected",
            is_deleted=False,
        )
        db.add_all([log_a, log_b])
        db.flush()

        sp_a = SpanStore(
            monitor_id=mon_b.id,
            talkgroup="EMS",
            transcript="Zulu span transcript",
            log_entry_id=log_b.id,
            seq_label="UNIT_TO_DISPATCH",
            seq_score=0.55,
            created_at=t0,
        )
        sp_b = SpanStore(
            monitor_id=mon_a.id,
            talkgroup="FIRE",
            transcript="Alpha span transcript",
            log_entry_id=log_a.id,
            seq_label="INITIAL_DISPATCH",
            seq_score=0.98,
            created_at=t0 + timedelta(minutes=5),
        )
        db.add_all([sp_a, sp_b])
        db.flush()

        db.add_all([
            EntityObservation(
                span_store_id=sp_a.id,
                monitor_id=mon_b.id,
                talkgroup="EMS",
                log_entry_id=log_b.id,
                ts=t0,
                label="UNIT",
                canonical="Medic 1",
                raw="Medic 1",
                confidence=0.70,
            ),
            EntityObservation(
                span_store_id=sp_b.id,
                monitor_id=mon_a.id,
                talkgroup="FIRE",
                log_entry_id=log_a.id,
                ts=t0 + timedelta(minutes=5),
                label="ADDRESS",
                canonical="100 Oak St",
                raw="100 Oak St",
                confidence=0.99,
            ),
            EntityObservation(
                span_store_id=sp_b.id,
                monitor_id=mon_a.id,
                talkgroup="FIRE",
                log_entry_id=log_a.id,
                ts=t0 + timedelta(minutes=6),
                label="EVT_TYPE",
                canonical="fire",
                raw="fire",
                confidence=0.91,
            ),
        ])

        ev1 = Event(
            event_id="evt_z_1",
            monitor_id=mon_b.id,
            status="open",
            event_type="Medical",
            location="South Rd",
            units="Medic 1",
            created_at=t0,
        )
        ev2 = Event(
            event_id="evt_a_2",
            monitor_id=mon_a.id,
            status="closed",
            event_type="Fire",
            location="North Ave",
            units="Engine 9",
            created_at=t0 + timedelta(minutes=5),
        )
        db.add_all([ev1, ev2])
        db.flush()

        db.add_all([
            EventTranscriptLink(event_id=ev1.id, log_entry_id=log_b.id),
            EventTranscriptLink(event_id=ev2.id, log_entry_id=log_a.id),
            EventTranscriptLink(event_id=ev2.id, log_entry_id=log_b.id),
        ])
        db.commit()
    finally:
        db.close()

    client = TestClient(app)

    # 1. /api/logs sort_by + sort_order + legacy values
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "timestamp_asc"}).json()["logs"]] == ["alpha.wav", "zulu.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "duration", "sort_order": "asc"}).json()["logs"]] == ["alpha.wav", "zulu.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "duration", "sort_order": "desc"}).json()["logs"]] == ["zulu.wav", "alpha.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "file_size", "sort_order": "desc"}).json()["logs"]] == ["zulu.wav", "alpha.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "confidence", "sort_order": "asc"}).json()["logs"]] == ["alpha.wav", "zulu.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "transcript", "sort_order": "asc"}).json()["logs"]] == ["zulu.wav", "alpha.wav"]
    assert [r["filename"] for r in client.get("/api/logs", params={"sort_by": "reviewed_transcript", "sort_order": "asc"}).json()["logs"]] == ["zulu.wav", "alpha.wav"]

    # 2. /api/events/span-store new sort keys
    assert [r["talkgroup"] for r in client.get("/api/events/span-store", params={"sort_by": "monitor", "sort_order": "asc"}).json()["items"]] == ["FIRE", "EMS"]
    assert [r["talkgroup"] for r in client.get("/api/events/span-store", params={"sort_by": "ner_count", "sort_order": "desc"}).json()["items"]] == ["FIRE", "EMS"]
    assert [r["talkgroup"] for r in client.get("/api/events/span-store", params={"sort_by": "transcript", "sort_order": "asc"}).json()["items"]] == ["FIRE", "EMS"]
    assert [r["talkgroup"] for r in client.get("/api/events/span-store", params={"sort_by": "linked_events", "sort_order": "desc"}).json()["items"]] == ["EMS", "FIRE"]

    # 3. /api/events/entities new sort keys (including hide_noise=true to guard duplicate SpanStore join)
    r_ent_mon = client.get("/api/events/entities", params={"sort_by": "monitor", "sort_order": "asc"})
    assert r_ent_mon.status_code == 200
    assert r_ent_mon.json()["items"][0]["talkgroup"] == "FIRE"
    assert r_ent_mon.json()["items"][-1]["talkgroup"] == "EMS"

    r_ent_seq = client.get(
        "/api/events/entities",
        params={"sort_by": "seq_score", "sort_order": "desc", "hide_noise": "true"},
    )
    assert r_ent_seq.status_code == 200
    assert r_ent_seq.json()["items"][0]["seq_score"] == pytest.approx(0.98)

    # 4. /api/events new sort keys
    assert [r["event_id"] for r in client.get("/api/events/events", params={"sort_by": "monitor", "sort_order": "asc"}).json()["items"]] == ["evt_a_2", "evt_z_1"]
    assert [r["event_id"] for r in client.get("/api/events/events", params={"sort_by": "units", "sort_order": "asc"}).json()["items"]] == ["evt_a_2", "evt_z_1"]
    assert [r["event_id"] for r in client.get("/api/events/events", params={"sort_by": "spans_attached", "sort_order": "desc"}).json()["items"]] == ["evt_a_2", "evt_z_1"]


def test_logs_talkgroups_scoped_by_date_range_and_excludes_deleted(db_ctx):
    """GET /api/logs/talkgroups respects date_from/date_to and excludes soft-deleted rows."""
    Session, _ = db_ctx
    db = Session()
    try:
        db.add_all(
            [
                LogEntry(
                    filename="d1.wav",
                    timestamp=datetime(2026, 12, 20, 10, 0, 0),
                    log_date="2026-12-20",
                    transcript="Day 1 call",
                    talkgroup="OLD-TG",
                    is_deleted=False,
                ),
                LogEntry(
                    filename="d2.wav",
                    timestamp=datetime(2026, 12, 24, 10, 0, 0),
                    log_date="2026-12-24",
                    transcript="Day 2 call",
                    talkgroup="TODAY-TG",
                    is_deleted=False,
                ),
                LogEntry(
                    filename="d2_del.wav",
                    timestamp=datetime(2026, 12, 24, 11, 0, 0),
                    log_date="2026-12-24",
                    transcript="Deleted call",
                    talkgroup="DELETED-TG",
                    is_deleted=True,
                ),
                LogEntry(
                    filename="d3.wav",
                    timestamp=datetime(2026, 12, 25, 10, 0, 0),
                    log_date="2026-12-25",
                    transcript="Future call",
                    talkgroup="NEXT-TG",
                    is_deleted=False,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    client = TestClient(app)

    # Unscoped returns all non-deleted talkgroups
    r_all = client.get("/api/logs/talkgroups")
    assert r_all.status_code == 200
    assert r_all.json()["talkgroups"] == ["NEXT-TG", "OLD-TG", "TODAY-TG"]

    # Single-day range returns only that day's non-deleted talkgroups
    r_day = client.get("/api/logs/talkgroups", params={"date_from": "2026-12-24", "date_to": "2026-12-24"})
    assert r_day.status_code == 200
    assert r_day.json()["talkgroups"] == ["TODAY-TG"]

    # Multi-day range includes only talkgroups within [date_from, date_to]
    r_range = client.get("/api/logs/talkgroups", params={"date_from": "2026-12-20", "date_to": "2026-12-24"})
    assert r_range.status_code == 200
    assert r_range.json()["talkgroups"] == ["OLD-TG", "TODAY-TG"]

