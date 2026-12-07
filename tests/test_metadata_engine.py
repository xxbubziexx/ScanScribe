"""Tests for configurable multi-recorder File Metadata & Unit ID extraction engine."""
import csv
import io
import json
import struct
import zipfile
from argparse import Namespace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.cli import cmd_backfill_metadata
from app.config import get_settings
from app.database import Base, get_events_db, get_logs_db
from app.main import app
from app.models.event import Monitor, SpanStore
from app.models.log_entry import LogEntry
from app.models.user import User
from app.routes.auth import get_current_active_user, get_current_user
from app.schemas.metadata import FieldPolicy, MetadataProfile
from app.services.agent_tools import RadioActivityArgs, ToolContext, execute_get_radio_activity
from app.services.events_router_engine import build_user_prompt
from app.services.metadata_engine import (
    build_llm_metadata_context,
    compile_placeholder_template,
    default_metadata_config,
    extract_file_metadata,
    invalidate_metadata_config_cache,
    parse_pros_chunk_bytes,
    save_metadata_config,
)


def _make_pros_wav(fields: dict[str, str], *, title: str = "") -> bytes:
    """Build a minimal valid-enough WAV/LIST/INFO/pros byte buffer for testing."""
    payload = b"".join(f"{k}:{v}\x00".encode("latin-1") for k, v in fields.items())
    if len(payload) % 2 == 1:
        payload += b"\x00"
    pros_chunk = b"pros" + struct.pack("<I", len(payload)) + payload

    info_body = b"INFO"
    if title:
        t_bytes = title.encode("latin-1") + b"\x00"
        if len(t_bytes) % 2 == 1:
            t_bytes += b"\x00"
        info_body += b"INAM" + struct.pack("<I", len(t_bytes)) + t_bytes
    info_body += pros_chunk
    list_chunk = b"LIST" + struct.pack("<I", len(info_body)) + info_body
    riff_body = b"WAVE" + list_chunk + b"fmt " + struct.pack("<I", 16) + b"\x00" * 16 + b"data" + struct.pack("<I", 4) + b"\x00\x00\x00\x00"
    return b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body


@pytest.fixture(autouse=True)
def _clear_meta_cache():
    invalidate_metadata_config_cache()
    yield
    invalidate_metadata_config_cache()


def test_parse_pros_chunk_extracts_backpatched_uid_and_filters_empty_ending_date():
    wav_bytes = _make_pros_wav(
        {
            "Scanner": "BCD436HP",
            "EndingDate": "00000000000000",
            "SystemName": "MOSWIN",
            "DepartmentName": "Fire Dispatch",
            "ChannelName": "County Fire Main",
            "Frequency": "853.5000",
            "Tone": "                        ",
            "TGID": "10401",
            "UID": "Engine 3104".ljust(64),
            "UID#": "704101".ljust(16),
            "DigitalStatus": "P25 Phase 1",
            "DMRSlot": "1",
        }
    )
    parsed = parse_pros_chunk_bytes(wav_bytes)
    assert "EndingDate" not in parsed
    assert "Tone" not in parsed
    assert parsed["SystemName"] == "MOSWIN"
    assert parsed["UID#"] == "704101"
    assert parsed["UID"] == "Engine 3104"

    res = extract_file_metadata(
        None,
        "20261205_120000_County Fire Main.wav",
        config=default_metadata_config(),
        audio_bytes=wav_bytes,
    )
    assert res["matched_profile_id"] == "proscan_uniden"
    preview = res["db_preview"]
    assert preview["radio_id"] == "704101"
    assert preview["radio_alias"] == "Engine 3104"
    assert preview["system_name"] == "MOSWIN"
    assert preview["tgid"] == "10401"
    assert preview["frequency"] == "853.5000"
    assert preview["extra_metadata"]["digital_status"] == "P25 Phase 1"
    assert preview["extra_metadata"]["dmr_slot"] == "1"
    # Field policy defaults keep Scanner/ServiceType off
    assert "scanner_model" not in preview["extra_metadata"]


def test_sdrtrunk_moswin_filename_and_real_pros_fixture_samples():
    res = extract_file_metadata(
        None,
        "20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
        config=default_metadata_config(),
    )
    assert res["matched_profile_id"] == "sdrtrunk"
    preview = res["db_preview"]
    assert preview["system_name"] == "MOSWIN"
    assert preview["tgid"] == "3515"
    assert preview["radio_id"] == "49004"

    # Also inspect a real ProScan fixture in Scanner_Controller if present locally
    real_sample = Path(r"A:\Scanscribe_Projects\Scanner_Controller\fixtures\proscan_samples\7-19-17 PM 09-24-26 EMS 1.mp3")
    if real_sample.is_file():
        real_res = extract_file_metadata(real_sample, real_sample.name, config=default_metadata_config())
        assert real_res["matched_profile_id"] == "proscan_uniden"
        assert real_res["db_preview"]["system_name"] == "St. Francois"
        assert real_res["db_preview"]["frequency"] == "155.1975"
        assert real_res["db_preview"]["talkgroup"] == "EMS 1"


def test_compile_placeholder_template_supports_proscan_and_brace_tokens():
    # ProScan Engine A specifiers + longest-first ordering
    rx_proscan = compile_placeholder_template("%TT %D %DE - %C UID_%U1")
    assert rx_proscan is not None
    m = rx_proscan.match("12-35-43 PM 09-24-26 Central Dispatch - Law 1 UID_99123")
    assert m is not None
    gd = m.groupdict()
    assert gd["department_name"] == "Central Dispatch"
    assert gd["channel_name"] == "Law 1"
    assert gd["radio_id"] == "99123"

    # Custom brace profile + talkgroup override template
    cfg = default_metadata_config()
    cfg.profiles.insert(
        0,
        MetadataProfile(
            id="custom_dispatch",
            name="Custom Dash Profile",
            match_mode="filename_regex",
            match_pattern=r"^CALL_",
            sources=["filename"],
            filename_template="CALL_{system}_{channel}_U{radio_id}_T{tone}",
            talkgroup_template="{system} - {channel}",
        ),
    )
    # Toggle off frequency & tone storage, verify policy is respected
    cfg.fields["tone"] = FieldPolicy(store=False, show_in_ui=False, export_csv=False, send_to_llm=False)
    res = extract_file_metadata(None, "CALL_County_Fire Main_U4021_TNAC293.wav", config=cfg)
    assert res["matched_profile_id"] == "custom_dispatch"
    assert res["db_preview"]["talkgroup"] == "County - Fire Main"
    assert res["db_preview"]["radio_id"] == "4021"
    assert "tone" not in res["db_preview"]["extra_metadata"]


def test_build_llm_metadata_context_respects_send_to_llm_flags():
    cfg = default_metadata_config()
    cfg.fields["frequency"] = FieldPolicy(store=True, show_in_ui=True, export_csv=True, send_to_llm=False)
    cfg.fields["tone"] = FieldPolicy(store=True, show_in_ui=True, export_csv=False, send_to_llm=True)

    entry = LogEntry(
        filename="x.wav",
        talkgroup="Law 1",
        radio_id="49004",
        radio_alias="Troop C Disp",
        system_name="MOSWIN",
        tgid="3515",
        frequency="853.5000",
        extra_metadata=json.dumps({"tone": "NAC293", "digital_status": "P25"}),
    )
    ctx = build_llm_metadata_context(entry, cfg=cfg)
    assert ctx["radio_id"] == "49004"
    assert ctx["radio_alias"] == "Troop C Disp"
    assert ctx["system_name"] == "MOSWIN"
    assert ctx["tgid"] == "3515"
    assert ctx["tone"] == "NAC293"
    assert "frequency" not in ctx
    assert "digital_status" not in ctx


def test_settings_metadata_api_crud_and_live_tester():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @sa_event.listens_for(eng, "connect")
    def _fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_events_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    admin_user = User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)
    app.dependency_overrides[get_events_db] = _override_events_db
    app.dependency_overrides[get_current_user] = lambda: admin_user

    try:
        client = TestClient(app)

        # GET config + catalog
        r_get = client.get("/api/settings/metadata")
        assert r_get.status_code == 200
        body = r_get.json()
        assert len(body["config"]["profiles"]) >= 3
        assert any(f["key"] == "radio_id" and f["core"] for f in body["field_catalog"])

        # GET ui-policy
        r_pol = client.get("/api/settings/metadata/ui-policy")
        assert r_pol.status_code == 200
        assert r_pol.json()["fields"]["radio_id"]["show_in_ui"] is True

        # Live test with filename only (SDRTrunk)
        r_test_fn = client.post(
            "/api/settings/metadata/test",
            data={"filename": "20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3"},
        )
        assert r_test_fn.status_code == 200
        tf = r_test_fn.json()
        assert tf["matched_profile_id"] == "sdrtrunk"
        assert tf["db_preview"]["radio_id"] == "49004"
        assert tf["db_preview"]["tgid"] == "3515"

        # Live test with uploaded WAV containing pros chunk
        wav = _make_pros_wav({"SystemName": "MOSWIN", "TGID": "3515", "UID#": "9201", "UID": "Unit 920"})
        r_test_file = client.post(
            "/api/settings/metadata/test",
            files={"file": ("upload_sample.wav", wav, "audio/wav")},
        )
        assert r_test_file.status_code == 200
        tfile = r_test_file.json()
        assert tfile["matched_profile_id"] == "proscan_uniden"
        assert tfile["db_preview"]["radio_id"] == "9201"
        assert tfile["db_preview"]["radio_alias"] == "Unit 920"

        # PUT custom policy & persist across GET
        updated_cfg = body["config"]
        updated_cfg["fields"]["scanner_model"] = {
            "store": True,
            "show_in_ui": True,
            "export_csv": False,
            "send_to_llm": False,
        }
        r_put = client.put("/api/settings/metadata", json=updated_cfg)
        assert r_put.status_code == 200
        assert r_put.json()["config"]["fields"]["scanner_model"]["store"] is True

        r_get2 = client.get("/api/settings/metadata")
        assert r_get2.json()["config"]["fields"]["scanner_model"]["store"] is True

        # POST reset restores default
        r_reset = client.post("/api/settings/metadata/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["config"]["fields"]["scanner_model"]["store"] is False
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_phase3_logs_insights_spans_export_and_search():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @sa_event.listens_for(eng, "connect")
    def _fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    admin_user = User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)
    app.dependency_overrides[get_events_db] = _override_db
    app.dependency_overrides[get_logs_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin_user
    app.dependency_overrides[get_current_active_user] = lambda: admin_user

    try:
        db = Session()
        now = datetime.utcnow().replace(microsecond=0)
        today_str = now.strftime("%Y-%m-%d")
        e1 = LogEntry(
            filename="20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
            timestamp=now,
            talkgroup="STE.GEN T-A",
            transcript="Unit 42 responding to traffic",
            duration=4.2,
            file_size=1234,
            audio_path="file not saved",
            radio_id="49004",
            radio_alias="Car 42",
            system_name="MOSWIN",
            tgid="3515",
            frequency="853.5000",
            extra_metadata=json.dumps({"tone": "NAC293"}),
            is_deleted=False,
        )
        e2 = LogEntry(
            filename="other.mp3",
            timestamp=now,
            talkgroup="EMS 1",
            transcript="EMS responding",
            duration=3.0,
            file_size=900,
            audio_path="file not saved",
            radio_id="9201",
            system_name="St. Francois",
            is_deleted=False,
        )
        db.add_all([e1, e2])
        db.commit()
        db.refresh(e1)

        mon = Monitor(name="Test Monitor", talkgroup_ids='["STE.GEN T-A"]')
        db.add(mon)
        db.commit()
        db.refresh(mon)

        span = SpanStore(
            monitor_id=mon.id,
            talkgroup="STE.GEN T-A",
            log_entry_id=e1.id,
            transcript="Unit 42 responding to traffic",
            seq_label="UNIT_STATUS",
            seq_score=0.95,
            suppressed_by_noise=False,
        )
        db.add(span)
        db.commit()
        db.close()

        client = TestClient(app)

        # GET /api/logs filtered by radio_id & system_name
        r_logs = client.get("/api/logs", params={"radio_id": "49004", "system_name": "MOSWIN"})
        assert r_logs.status_code == 200
        items = r_logs.json()["logs"]
        assert len(items) == 1
        assert items[0]["radio_id"] == "49004"
        assert items[0]["radio_alias"] == "Car 42"
        assert items[0]["system_name"] == "MOSWIN"
        assert items[0]["tgid"] == "3515"

        # GET /api/logs/export includes radio_id & system_name headers
        r_csv = client.get("/api/logs/export", params={"radio_id": "49004"})
        assert r_csv.status_code == 200
        csv_text = r_csv.text
        assert "radio_id" in csv_text.splitlines()[0]
        assert "system_name" in csv_text.splitlines()[0]
        assert "49004" in csv_text
        assert "9201" not in csv_text

        # GET /api/insights/search filtered by radio_id
        r_search = client.get(
            "/api/insights/search",
            params={"date": today_str, "radio_id": "49004", "system_name": "MOSWIN"},
        )
        assert r_search.status_code == 200
        s_body = r_search.json()
        assert s_body["total"] == 1
        assert s_body["results"][0]["radio_id"] == "49004"
        assert s_body["results"][0]["radio_alias"] == "Car 42"

        # GET /api/events/span-store attaches radio_id & system_name
        r_spans = client.get("/api/events/span-store")
        assert r_spans.status_code == 200
        span_items = r_spans.json()["items"]
        assert len(span_items) == 1
        assert span_items[0]["radio_id"] == "49004"
        assert span_items[0]["radio_alias"] == "Car 42"
        assert span_items[0]["system_name"] == "MOSWIN"
        assert span_items[0]["tgid"] == "3515"
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_phase3_llm_router_prompt_agent_tool_and_cli_backfill(tmp_path):
    invalidate_metadata_config_cache()
    prompt = build_user_prompt(
        monitor_name="County EMS",
        talkgroup="EMS 1",
        transcript="Medic 2 en route to 100 Main St",
        entities=None,
        open_incidents=[],
        radio_metadata={"radio_id": "49004", "system_name": "MOSWIN"},
    )
    assert "Radio Metadata: radio_id=49004 | system_name=MOSWIN" in prompt

    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    try:
        db = Session()
        now = datetime.now().replace(microsecond=0)
        row = LogEntry(
            filename="20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
            timestamp=now,
            talkgroup="STE.GEN T-A",
            transcript="Ten four copy traffic",
            duration=2.5,
            file_size=512,
            audio_path="file not saved",
            radio_id=None,
            is_deleted=False,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        # CLI backfill dry-run should not mutate DB
        dry_args = Namespace(since=None, scan_audio=False, overwrite=False, limit=100, dry_run=True)
        with (
            patch("app.database.init_db", lambda: None),
            patch("app.database.LogsSessionLocal", Session),
            patch("app.config.get_settings", lambda: SimpleNamespace(output_dir=str(tmp_path))),
        ):
            assert cmd_backfill_metadata(dry_args) == 0

        db.refresh(row)
        assert row.radio_id is None

        # CLI backfill live run populates core columns from SDRTrunk filename
        live_args = Namespace(since=None, scan_audio=False, overwrite=False, limit=100, dry_run=False)
        with (
            patch("app.database.init_db", lambda: None),
            patch("app.database.LogsSessionLocal", Session),
            patch("app.config.get_settings", lambda: SimpleNamespace(output_dir=str(tmp_path))),
        ):
            assert cmd_backfill_metadata(live_args) == 0

        db.refresh(row)
        assert row.radio_id == "49004"
        assert row.tgid == "3515"
        assert row.system_name == "MOSWIN"

        # Agent tool get_radio_activity (specific RID timeline + global summary)
        tl = execute_get_radio_activity(db, ToolContext(), RadioActivityArgs(radio_id="49004", hours=24))
        assert tl.count == 1
        assert "RID: 49004" in tl.content

        summary = execute_get_radio_activity(db, ToolContext(), RadioActivityArgs(hours=24))
        assert summary.count == 1
        assert "RID 49004 [MOSWIN]: 1 tx" in summary.content
        db.close()
    finally:
        eng.dispose()


def _make_in_memory_export_ctx():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @sa_event.listens_for(eng, "connect")
    def _fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    admin_user = User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)
    app.dependency_overrides[get_events_db] = _override_db
    app.dependency_overrides[get_logs_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin_user
    app.dependency_overrides[get_current_active_user] = lambda: admin_user
    return eng, Session


def test_export_dataset_persists_radio_metadata_and_deduplicates_filenames(tmp_path):
    invalidate_metadata_config_cache()
    eng, Session = _make_in_memory_export_ctx()
    try:
        db = Session()
        cfg = default_metadata_config()
        cfg.fields["tone"].export_csv = True
        cfg.fields["frequency"].export_csv = False
        save_metadata_config(db, cfg)

        shard1 = tmp_path / "2026" / "12" / "05"
        shard2 = tmp_path / "2026" / "12" / "06"
        shard1.mkdir(parents=True)
        shard2.mkdir(parents=True)
        (shard1 / "clip.wav").write_bytes(b"RIFFclip1")
        (shard2 / "clip.wav").write_bytes(b"RIFFclip2")
        (shard2 / "unreviewed.wav").write_bytes(b"RIFFunreviewed")

        row1 = LogEntry(
            filename="clip.wav",
            timestamp=datetime(2026, 12, 5, 10, 0, 0),
            log_date="2026-12-05",
            talkgroup="FIRE-DISP",
            transcript="Engine 1 responding",
            corrected_transcript="Engine 1 responding to Main St",
            duration=3.2,
            confidence=0.92,
            is_reviewed=True,
            is_deleted=False,
            audio_path="audio_storage/2026/12/05/clip.wav",
            radio_id="10401",
            radio_alias="Engine 1",
            system_name="MOSWIN",
            tgid="3515",
            frequency="154.2800",
            extra_metadata=json.dumps({"tone": "127.3 Hz"}),
        )
        row2 = LogEntry(
            filename="clip.wav",
            timestamp=datetime(2026, 12, 6, 11, 0, 0),
            log_date="2026-12-06",
            talkgroup="EMS-TAC",
            transcript="Medic 2 on scene",
            duration=2.5,
            confidence=0.88,
            is_reviewed=True,
            is_deleted=False,
            audio_path="audio_storage/2026/12/06/clip.wav",
            radio_id="20902",
            radio_alias="Medic 2",
            system_name="MOSWIN",
            tgid="3520",
            frequency="155.1600",
            extra_metadata=json.dumps({"tone": "141.3 Hz"}),
        )
        row3 = LogEntry(
            filename="unreviewed.wav",
            timestamp=datetime(2026, 12, 6, 12, 0, 0),
            log_date="2026-12-06",
            talkgroup="LAW-1",
            transcript="Unreviewed clip",
            is_reviewed=False,
            is_deleted=False,
            audio_path="audio_storage/2026/12/06/unreviewed.wav",
            radio_id="99999",
        )
        db.add_all([row1, row2, row3])
        db.commit()
        db.refresh(row1)
        db.refresh(row2)
        db.close()

        client = TestClient(app)
        settings = get_settings()
        with patch.object(settings, "output_dir", tmp_path):
            res = client.post("/api/logs/export-dataset")

        assert res.status_code == 200
        assert res.headers["x-export-count"] == "2"

        with zipfile.ZipFile(io.BytesIO(res.content), "r") as zf:
            names = zf.namelist()
            assert "metadata.csv" in names
            audio_entries = sorted(n for n in names if n.startswith("audio/"))
            assert len(audio_entries) == 2
            assert audio_entries == sorted(["audio/clip.wav", f"audio/{row2.id}_clip.wav"])
            assert zf.read("audio/clip.wav") == b"RIFFclip1"
            assert zf.read(f"audio/{row2.id}_clip.wav") == b"RIFFclip2"

            reader = csv.DictReader(io.StringIO(zf.read("metadata.csv").decode("utf-8")))
            assert reader.fieldnames == [
                "file_name",
                "transcription",
                "id",
                "timestamp",
                "log_date",
                "talkgroup",
                "duration_seconds",
                "confidence",
                "radio_id",
                "radio_alias",
                "system_name",
                "tgid",
                "tone",
            ]
            rows = list(reader)
            assert len(rows) == 2
            assert rows[0]["transcription"] == "Engine 1 responding to Main St"
            assert rows[0]["radio_id"] == "10401"
            assert rows[0]["radio_alias"] == "Engine 1"
            assert rows[0]["system_name"] == "MOSWIN"
            assert rows[0]["tgid"] == "3515"
            assert rows[0]["tone"] == "127.3 Hz"
            assert rows[1]["file_name"] == f"audio/{row2.id}_clip.wav"
            assert rows[1]["transcription"] == "Medic 2 on scene"
            assert rows[1]["radio_id"] == "20902"
            assert rows[1]["tone"] == "141.3 Hz"
    finally:
        app.dependency_overrides.clear()
        invalidate_metadata_config_cache()
        eng.dispose()


def test_audio_storage_download_zip_includes_metadata_csv(tmp_path):
    invalidate_metadata_config_cache()
    eng, Session = _make_in_memory_export_ctx()
    try:
        db = Session()
        cfg = default_metadata_config()
        cfg.fields["tone"].export_csv = True
        save_metadata_config(db, cfg)

        client = TestClient(app)
        settings = get_settings()

        # Empty directory returns 404
        with patch.object(settings, "output_dir", tmp_path):
            r_empty = client.get("/api/settings/audio-storage/download-zip")
        assert r_empty.status_code == 404

        shard = tmp_path / "2026" / "12" / "06"
        shard.mkdir(parents=True)
        (shard / "dispatch.wav").write_bytes(b"RIFFdispatch")
        (tmp_path / "orphan.wav").write_bytes(b"RIFForphan")

        matched_row = LogEntry(
            filename="dispatch.wav",
            timestamp=datetime(2026, 12, 6, 14, 30, 0),
            log_date="2026-12-06",
            talkgroup="FIRE-DISP",
            transcript="Structure fire on Oak St",
            duration=4.0,
            file_size=12,
            confidence=0.95,
            is_reviewed=True,
            is_deleted=False,
            audio_path="audio_storage/2026/12/06/dispatch.wav",
            radio_id="49004",
            radio_alias="Battalion 1",
            system_name="MOSWIN",
            tgid="3515",
            frequency="853.5000",
            extra_metadata=json.dumps({"tone": "127.3 Hz"}),
        )
        db.add(matched_row)
        db.commit()
        db.close()

        with patch.object(settings, "output_dir", tmp_path):
            res = client.get("/api/settings/audio-storage/download-zip")

        assert res.status_code == 200
        assert res.headers["content-type"] == "application/zip"

        with zipfile.ZipFile(io.BytesIO(res.content), "r") as zf:
            names = zf.namelist()
            assert "2026/12/06/dispatch.wav" in names
            assert "orphan.wav" in names
            assert "metadata.csv" in names

            rows = list(csv.DictReader(io.StringIO(zf.read("metadata.csv").decode("utf-8"))))
            by_file = {r["audio_file"]: r for r in rows}
            assert set(by_file.keys()) == {"2026/12/06/dispatch.wav", "orphan.wav"}
            assert by_file["2026/12/06/dispatch.wav"]["talkgroup"] == "FIRE-DISP"
            assert by_file["2026/12/06/dispatch.wav"]["transcript"] == "Structure fire on Oak St"
            assert by_file["2026/12/06/dispatch.wav"]["radio_id"] == "49004"
            assert by_file["2026/12/06/dispatch.wav"]["system_name"] == "MOSWIN"
            assert by_file["2026/12/06/dispatch.wav"]["tone"] == "127.3 Hz"
            assert by_file["orphan.wav"]["id"] == ""
            assert by_file["orphan.wav"]["filename"] == "orphan.wav"
    finally:
        app.dependency_overrides.clear()
        invalidate_metadata_config_cache()
        eng.dispose()


def test_logs_export_csv_respects_is_reviewed_filter():
    invalidate_metadata_config_cache()
    eng, Session = _make_in_memory_export_ctx()
    try:
        db = Session()
        save_metadata_config(db, default_metadata_config())
        r1 = LogEntry(
            filename="rev.wav",
            timestamp=datetime(2026, 12, 6, 9, 0, 0),
            log_date="2026-12-06",
            talkgroup="FIRE-1",
            transcript="Reviewed transmission",
            is_reviewed=True,
            is_deleted=False,
            audio_path="file not saved",
            radio_id="101",
            system_name="MOSWIN",
        )
        r2 = LogEntry(
            filename="unrev.wav",
            timestamp=datetime(2026, 12, 6, 9, 5, 0),
            log_date="2026-12-06",
            talkgroup="FIRE-1",
            transcript="Unreviewed transmission",
            is_reviewed=False,
            is_deleted=False,
            audio_path="file not saved",
            radio_id="202",
            system_name="MOSWIN",
        )
        db.add_all([r1, r2])
        db.commit()
        db.close()

        client = TestClient(app)
        res = client.get("/api/logs/export", params={"is_reviewed": "true"})
        assert res.status_code == 200
        rows = list(csv.DictReader(io.StringIO(res.text)))
        assert len(rows) == 1
        assert rows[0]["Filename"] == "rev.wav"
        assert rows[0]["radio_id"] == "101"
        assert rows[0]["system_name"] == "MOSWIN"
    finally:
        app.dependency_overrides.clear()
        invalidate_metadata_config_cache()
        eng.dispose()

