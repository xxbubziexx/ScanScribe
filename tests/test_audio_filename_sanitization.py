"""Unit and FastAPI integration tests for audio filename sanitization and safe storage."""
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.routes import upload as upload_route
from app.routes.auth import get_current_active_user
from app.schemas.metadata import MetadataProfile
from app.services.metadata_engine import (
    default_metadata_config,
    extract_file_metadata,
    invalidate_metadata_config_cache,
)
from app.services.queue_processor import parse_timestamp_from_filename
from app.utils.audio_paths import (
    resolve_audio_file,
    sanitize_audio_filename,
    shard_target,
    unique_shard_target,
)


def _make_pros_wav(fields: dict[str, str]) -> bytes:
    """Build a minimal WAV/LIST/INFO/pros byte buffer for ProScan metadata parity checks."""
    payload = b"".join(f"{k}:{v}\x00".encode("latin-1") for k, v in fields.items())
    if len(payload) % 2 == 1:
        payload += b"\x00"
    pros_chunk = b"pros" + struct.pack("<I", len(payload)) + payload
    info_body = b"INFO" + pros_chunk
    list_chunk = b"LIST" + struct.pack("<I", len(info_body)) + info_body
    riff_body = (
        b"WAVE"
        + list_chunk
        + b"fmt "
        + struct.pack("<I", 16)
        + b"\x00" * 16
        + b"data"
        + struct.pack("<I", 4)
        + b"\x00\x00\x00\x00"
    )
    return b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body


@pytest.fixture(scope="module")
def _module_client():
    """Start FastAPI TestClient once per module so lifespan drain only runs once."""
    fake_user = SimpleNamespace(
        id=1,
        username="sanitizer_tester",
        is_active=True,
        is_admin=True,
    )
    app.dependency_overrides[get_current_active_user] = lambda: fake_user
    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_current_active_user, None)
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def upload_client(_module_client, tmp_path, monkeypatch):
    """Point the shared TestClient at an isolated per-test ingest directory."""
    settings = get_settings()
    ingest_dir = tmp_path / "ingest"
    ingest_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "ingest_dir", ingest_dir)
    return _module_client, ingest_dir


# ---------------------------------------------------------------------------
# 1. sanitize_audio_filename() unit tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        # Unix, Windows, and mixed path traversal / absolute paths
        ("../../evil.wav", "evil.wav"),
        (r"..\..\evil.wav", "evil.wav"),
        (r"../..\nested/dir\clip.MP3", "clip.mp3"),
        ("/etc/passwd/evil.wav", "evil.wav"),
        (r"C:\Windows\System32\radio_clip.wav", "radio_clip.wav"),
        # Control chars stripped
        ("clip\x00name\x07\x1f\x7f.wav", "clipname.wav"),
        ("clip\r\n\t_1.mp3", "clip_1.mp3"),
        # Filesystem / URL unsafe chars replaced with '_'
        ('a<b>c:d"e|f?g*h#i%j.wav', "a_b_c_d_e_f_g_h_i_j.wav"),
        # Leading and trailing dots / spaces stripped on stem
        (".hidden.wav", "hidden.wav"),
        ("..hidden.. .wav", "hidden.wav"),
        ("  padded clip . .WAV", "padded clip.wav"),
        # Windows reserved device names (case-insensitive)
        ("CON.wav", "_CON.wav"),
        ("nul.mp3", "_nul.mp3"),
        ("COM1.wav", "_COM1.wav"),
        ("prn.mp3", "_prn.mp3"),
        ("aux.wav", "_aux.wav"),
        ("LPT9.WAV", "_LPT9.wav"),
        ("cOn.mp3", "_cOn.mp3"),
        # Recorder delimiter preservation: '_', '-', '.', spaces, '()', '[]'
        (
            "20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
            "20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
        ),
        (
            "7-19-17 PM 09-24-26 EMS 1.mp3",
            "7-19-17 PM 09-24-26 EMS 1.mp3",
        ),
        (
            "20261205_120000_MOSWIN - County Fire (Main) [Ch 1].wav",
            "20261205_120000_MOSWIN - County Fire (Main) [Ch 1].wav",
        ),
        (
            "10401-1700000000_853.5000-Fire Dispatch (Main) [Site-1].wav",
            "10401-1700000000_853.5000-Fire Dispatch (Main) [Site-1].wav",
        ),
    ],
)
def test_sanitize_audio_filename_cases(raw_name: str, expected: str):
    assert sanitize_audio_filename(raw_name) == expected


@pytest.mark.parametrize(
    "raw_name",
    [
        "",
        "   ",
        "...",
        "....wav",
        "... .mp3",
        "\x00\x01\x1f\x7f",
        "\x00\x07....wav",
        "../../",
        r"..\..\\",
        "/",
        "\\",
    ],
)
def test_sanitize_audio_filename_empty_or_dots_only_returns_empty(raw_name: str):
    assert sanitize_audio_filename(raw_name) == ""


def test_sanitize_audio_filename_truncates_long_stem_preserving_extension():
    long_stem = "A" * 210
    result = sanitize_audio_filename(f"{long_stem}.WAV")
    assert result.endswith(".wav")
    assert len(Path(result).stem) == 180
    assert result == f"{'A' * 180}.wav"

    # Custom max_stem_length and trailing dot/space trimming after truncation
    tricky = ("X" * 8) + "...Y"
    assert sanitize_audio_filename(f"{tricky}.mp3", max_stem_length=10) == f"{'X' * 8}.mp3"
    assert sanitize_audio_filename("...abc.wav", max_stem_length=0) == ""


# ---------------------------------------------------------------------------
# 2. shard_target(), unique_shard_target(), resolve_audio_file() round-trips
# ---------------------------------------------------------------------------


def test_shard_target_sanitizes_and_rejects_empty(tmp_path):
    output_dir = tmp_path / "audio_storage"

    dest, stored = shard_target(output_dir, "2026-12-13", r"..\..\evil<1>#?.WAV")
    assert dest == output_dir / "2026" / "12" / "13" / "evil_1___.wav"
    assert stored == "audio_storage/2026/12/13/evil_1___.wav"

    flat_dest, flat_stored = shard_target(output_dir, None, "../../CON.mp3")
    assert flat_dest == output_dir / "_CON.mp3"
    assert flat_stored == "audio_storage/_CON.mp3"

    for bad_name in ("", "   ", "....wav", "../../"):
        with pytest.raises(ValueError):
            shard_target(output_dir, "2026-12-13", bad_name)


def test_unique_shard_target_and_resolve_audio_file_roundtrip(tmp_path):
    output_dir = tmp_path / "audio_storage"
    output_dir.mkdir(parents=True, exist_ok=True)
    outside_secret = tmp_path / "secret.wav"
    outside_secret.write_bytes(b"RIFFsecret")

    # Sharded collision chain: base -> _1 -> _2
    dest0, stored0 = unique_shard_target(output_dir, "2026-12-13", "../../clip#1.wav")
    assert dest0 == output_dir / "2026" / "12" / "13" / "clip_1.wav"
    assert stored0 == "audio_storage/2026/12/13/clip_1.wav"
    dest0.parent.mkdir(parents=True, exist_ok=True)
    dest0.write_bytes(b"payload-0")

    dest1, stored1 = unique_shard_target(output_dir, "2026-12-13", "clip?1.wav")
    assert dest1 == output_dir / "2026" / "12" / "13" / "clip_1_1.wav"
    assert stored1 == "audio_storage/2026/12/13/clip_1_1.wav"
    dest1.write_bytes(b"payload-1")

    dest2, stored2 = unique_shard_target(output_dir, "2026-12-13", "clip*1.WAV")
    assert dest2 == output_dir / "2026" / "12" / "13" / "clip_1_2.wav"
    assert stored2 == "audio_storage/2026/12/13/clip_1_2.wav"
    dest2.write_bytes(b"payload-2")

    assert resolve_audio_file(stored0, output_dir) == dest0.resolve()
    assert resolve_audio_file(stored1, output_dir) == dest1.resolve()
    assert resolve_audio_file(stored2, output_dir) == dest2.resolve()

    # Flat layout collision chain
    fdest0, fstored0 = unique_shard_target(output_dir, "bad-date", "flat.mp3")
    assert fdest0 == output_dir / "flat.mp3"
    fdest0.write_bytes(b"flat-0")
    fdest1, fstored1 = unique_shard_target(output_dir, "bad-date", "flat.mp3")
    assert fdest1 == output_dir / "flat_1.mp3"
    fdest1.write_bytes(b"flat-1")
    assert resolve_audio_file(fstored0, output_dir) == fdest0.resolve()
    assert resolve_audio_file(fstored1, output_dir) == fdest1.resolve()

    # Path traversal containment on resolve_audio_file
    assert resolve_audio_file("../secret.wav", output_dir) is None
    assert resolve_audio_file("audio_storage/../../secret.wav", output_dir) is None
    assert resolve_audio_file(str(outside_secret), output_dir) is None


# ---------------------------------------------------------------------------
# 3. POST /api/upload/audio FastAPI integration tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "expected_statuses"),
    [
        ("", (400, 422)),
        ("   ", (400,)),
        ("....wav", (400,)),
        ("../../", (400,)),
        (r"..\..\\", (400,)),
        (".wav", (400,)),
        ("evil.exe", (400,)),
        ("../../payload.sh", (400,)),
        ("transcript.txt", (400,)),
    ],
)
def test_upload_audio_rejects_invalid_and_disallowed_filenames(
    upload_client, filename: str, expected_statuses: tuple[int, ...]
):
    client, ingest_dir = upload_client
    resp = client.post(
        "/api/upload/audio",
        files={"file": (filename, b"RIFFdata", "audio/wav")},
    )
    assert resp.status_code in expected_statuses
    queue_dir = ingest_dir / "queue"
    if queue_dir.exists():
        assert list(queue_dir.iterdir()) == []


def test_upload_audio_sanitizes_traversal_and_handles_duplicates(upload_client):
    client, ingest_dir = upload_client
    queue_dir = ingest_dir / "queue"

    # First upload with Unix + Windows traversal and unsafe chars
    r1 = client.post(
        "/api/upload/audio",
        files={"file": (r"../../sub\dir/dispatch<1>#2?.WAV", b"audio-bytes-1", "audio/wav")},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["filename"] == "dispatch_1__2_.wav"
    p1 = Path(d1["path"]).resolve()
    assert p1.parent == queue_dir.resolve()
    assert p1.read_bytes() == b"audio-bytes-1"

    # Second upload colliding to the same sanitized name -> _1
    r2 = client.post(
        "/api/upload/audio",
        files={"file": ("dispatch:1>*2%.wav", b"audio-bytes-2", "audio/wav")},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["filename"] == "dispatch_1__2__1.wav"
    p2 = Path(d2["path"]).resolve()
    assert p2.parent == queue_dir.resolve()
    assert p2.read_bytes() == b"audio-bytes-2"
    assert p1.read_bytes() == b"audio-bytes-1"

    # Third upload colliding again -> _2
    r2b = client.post(
        "/api/upload/audio",
        files={"file": ("dispatch_1__2_.wav", b"audio-bytes-2b", "audio/wav")},
    )
    assert r2b.status_code == 200
    d2b = r2b.json()
    assert d2b["filename"] == "dispatch_1__2__2.wav"
    p2b = Path(d2b["path"]).resolve()
    assert p2b.parent == queue_dir.resolve()
    assert p2b.read_bytes() == b"audio-bytes-2b"

    # Windows reserved device name normalized cleanly
    r3 = client.post(
        "/api/upload/audio",
        files={"file": ("CON.MP3", b"audio-bytes-3", "audio/mpeg")},
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["filename"] == "_CON.mp3"
    assert (queue_dir / "_CON.mp3").read_bytes() == b"audio-bytes-3"

    # Ensure nothing escaped above ingest_dir
    assert not (ingest_dir.parent / "dispatch_1__2_.wav").exists()


def test_upload_status_endpoint_succeeds(upload_client):
    client, ingest_dir = upload_client
    resp = client.get("/api/upload/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["online"] is True
    assert body["ingest_directory"] == str(ingest_dir)
    assert ".wav" in body["allowed_extensions"]
    assert ".mp3" in body["allowed_extensions"]


# ---------------------------------------------------------------------------
# 4. extract_file_metadata() parity across sanitized vs raw recorder filenames
# ---------------------------------------------------------------------------


def test_metadata_extraction_parity_across_recorder_profiles():
    invalidate_metadata_config_cache()
    cfg = default_metadata_config()
    cfg.profiles.insert(
        2,
        MetadataProfile(
            id="trunk_recorder_sample",
            name="Trunk Recorder Sample",
            enabled=True,
            builtin=False,
            match_mode="filename_regex",
            match_pattern=r"^\d+-\d+_",
            sources=["filename"],
            filename_template="{tgid}-{ignore}_{frequency}-{department_name} ({channel_name}) [{site_name}]",
            talkgroup_template="{department_name} - {channel_name}",
        ),
    )

    proscan_wav = _make_pros_wav(
        {
            "SystemName": "MOSWIN",
            "DepartmentName": "Fire Dispatch",
            "ChannelName": "County Fire (Main)",
            "Frequency": "853.5000",
            "TGID": "10401",
            "UID#": "704101",
            "UID": "Engine 3104",
        }
    )

    samples = [
        # SDRTrunk
        (
            "20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3",
            None,
            "sdrtrunk",
        ),
        # ProScan timestamp + channel with parens & brackets
        (
            "7-19-17 PM 09-24-26 EMS 1.mp3",
            None,
            "generic_fallback",
        ),
        # ProScan WAV with pros chunk + parens/brackets
        (
            "20261205_120000_MOSWIN - County Fire (Main) [Ch 1].wav",
            proscan_wav,
            "proscan_uniden",
        ),
        # Trunk Recorder preserving '_', '-', '.', spaces, '()', '[]'
        (
            "10401-1700000000_853.5000-Fire Dispatch (Main) [Site-1].wav",
            None,
            "trunk_recorder_sample",
        ),
    ]

    for raw_name, audio_bytes, expected_profile in samples:
        sanitized_name = sanitize_audio_filename(raw_name)
        assert sanitized_name == raw_name

        raw_res = extract_file_metadata(None, raw_name, config=cfg, audio_bytes=audio_bytes)
        san_res = extract_file_metadata(None, sanitized_name, config=cfg, audio_bytes=audio_bytes)

        assert raw_res["matched_profile_id"] == expected_profile
        assert san_res["matched_profile_id"] == raw_res["matched_profile_id"]
        assert san_res["db_preview"] == raw_res["db_preview"]
        assert parse_timestamp_from_filename(sanitized_name) == parse_timestamp_from_filename(raw_name)


def test_non_strict_sanitization_preserves_custom_chars_while_blocking_traversal(
    upload_client, monkeypatch
):
    # Direct unit checks when strict=False
    assert sanitize_audio_filename("../../sub/dispatch#1%raw.wav", strict=False) == "dispatch#1%raw.wav"
    assert sanitize_audio_filename("..\\evil\x00clip#2.MP3", strict=False) == "evilclip#2.MP3"
    assert sanitize_audio_filename("../../..", strict=False) == ""
    assert sanitize_audio_filename("..", strict=False) == ""

    client, ingest_dir = upload_client
    orig_get_settings = upload_route.get_settings

    def _non_strict_settings():
        s = orig_get_settings()
        return SimpleNamespace(
            ingest_dir=s.ingest_dir,
            config=SimpleNamespace(
                watchdog_client=s.config.watchdog_client,
                storage=SimpleNamespace(sanitize_audio_filenames=False),
            ),
        )

    monkeypatch.setattr(upload_route, "get_settings", _non_strict_settings)

    r_keep = client.post(
        "/api/upload/audio",
        files={"file": ("../../talkgroup#12%unit.wav", b"audio-bytes", "audio/wav")},
    )
    assert r_keep.status_code == 200
    assert r_keep.json()["filename"] == "talkgroup#12%unit.wav"
    assert (ingest_dir / "queue" / "talkgroup#12%unit.wav").read_bytes() == b"audio-bytes"

    # Dot-dot / traversal remains blocked even with strict sanitization disabled
    r_bad = client.post(
        "/api/upload/audio",
        files={"file": ("../../..", b"bad", "audio/wav")},
    )
    assert r_bad.status_code == 400
