"""Unit and integration tests for app.db_backup (SQLite WAL backup, config backup, failsafe restore)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import db_backup


def _init_wal_db(db_path: Path, rows: list[str]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL);")
    for text in rows:
        conn.execute("INSERT INTO notes (body) VALUES (?);", (text,))
    conn.commit()
    conn.close()


def _read_notes(db_path: Path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return [row[0] for row in conn.execute("SELECT body FROM notes ORDER BY id ASC;").fetchall()]
    finally:
        conn.close()


def test_create_backup_captures_wal_frames_and_config_files(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    env_path = tmp_path / ".env"
    cfg_path.write_text("model:\n  name: test-model\n", encoding="utf-8")
    env_path.write_text("SECRET_KEY=supersecret\nOPENROUTER_API_KEY=or-123\n", encoding="utf-8")

    # Keep a second connection open with WAL mode and write uncommitted-to-main-db WAL frames
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA wal_autocheckpoint=0;")
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL);")
    conn.execute("INSERT INTO notes (body) VALUES ('committed-in-wal');")
    conn.commit()

    # Open a read transaction on another connection so checkpoint cannot fold WAL into main db
    reader = sqlite3.connect(str(db_path))
    reader.execute("SELECT COUNT(*) FROM notes;").fetchall()
    conn.execute("INSERT INTO notes (body) VALUES ('second-wal-frame');")
    conn.commit()

    try:
        manifest = db_backup.create_backup(
            reason="update",
            base_dir=tmp_path,
            db_path=db_path,
            config_path=cfg_path,
            env_path=env_path,
            git_sha="abcdef1234567",
            git_branch="main",
            min_free_buffer_bytes=0,
        )
    finally:
        reader.close()
        conn.close()

    assert manifest is not None
    snap_dir = Path(manifest["snapshot_dir"])
    assert (snap_dir / "scanscribe.db").is_file()
    assert (snap_dir / "config.yml").read_text(encoding="utf-8") == "model:\n  name: test-model\n"
    assert (snap_dir / ".env").read_text(encoding="utf-8") == "SECRET_KEY=supersecret\nOPENROUTER_API_KEY=or-123\n"
    assert manifest["files"]["db"]["quick_check"] == "ok"
    assert manifest["files"]["config"]["backed_up"] is True
    assert manifest["files"]["env"]["backed_up"] is True

    # Copy backed-up DB alone to a fresh location (no WAL file) and verify all WAL frames are present
    isolated_db = tmp_path / "isolated.db"
    isolated_db.write_bytes((snap_dir / "scanscribe.db").read_bytes())
    assert _read_notes(isolated_db) == ["committed-in-wal", "second-wal-frame"]


def test_create_backup_returns_none_on_fresh_install(tmp_path: Path):
    res = db_backup.create_backup(
        reason="install",
        base_dir=tmp_path,
        min_free_buffer_bytes=0,
    )
    assert res is None
    assert not (tmp_path / "data" / "backups").exists()


def test_create_backup_aborts_on_insufficient_disk_space(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    _init_wal_db(db_path, ["row1"])

    tiny_usage = SimpleNamespace(total=100_000, used=99_900, free=100)
    with patch("shutil.disk_usage", return_value=tiny_usage):
        with pytest.raises(db_backup.InsufficientDiskSpaceError):
            db_backup.create_backup(base_dir=tmp_path, db_path=db_path)

    backups_dir = tmp_path / "data" / "backups"
    assert list(backups_dir.iterdir()) == []


def test_create_backup_cleans_up_on_corrupt_source_db(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_bytes(b"not a valid sqlite database payload at all")

    with pytest.raises(db_backup.BackupError):
        db_backup.create_backup(base_dir=tmp_path, db_path=db_path, min_free_buffer_bytes=0)

    backups_dir = tmp_path / "data" / "backups"
    assert list(backups_dir.iterdir()) == []


def test_prune_backups_keeps_newest_n_and_ignores_unrelated_dirs(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    _init_wal_db(db_path, ["seed"])
    backup_root = db_path.parent / "backups"
    unrelated = backup_root / "manual-notes"
    unrelated.mkdir(parents=True, exist_ok=True)
    (unrelated / "keep.txt").write_text("do not delete", encoding="utf-8")

    created_ids: list[str] = []
    for idx in range(4):
        m = db_backup.create_backup(
            reason=f"step{idx}",
            base_dir=tmp_path,
            db_path=db_path,
            backup_root=backup_root,
            keep=2,
            min_free_buffer_bytes=0,
        )
        assert m is not None
        created_ids.append(m["snapshot_id"])

    remaining = db_backup.list_backups(backup_root=backup_root, base_dir=tmp_path)
    assert len(remaining) == 2
    assert {item["snapshot_id"] for item in remaining} == set(created_ids[-2:])
    assert (unrelated / "keep.txt").is_file()


def test_restore_removes_stale_wal_sidecars_and_restores_config(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    env_path = tmp_path / ".env"
    _init_wal_db(db_path, ["original-row"])
    cfg_path.write_text("model:\n  name: original\n", encoding="utf-8")
    env_path.write_text("SECRET_KEY=orig\n", encoding="utf-8")

    manifest = db_backup.create_backup(
        reason="update",
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
        env_path=env_path,
        min_free_buffer_bytes=0,
    )
    assert manifest is not None

    # Mutate live DB and capture real WAL/SHM sidecar bytes before closing, then leave them
    # behind as stale sidecars (simulating an unclean shutdown) to verify restore removes them.
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA wal_autocheckpoint=0;")
    conn.execute("INSERT INTO notes (body) VALUES ('bad-post-update-row');")
    conn.commit()
    wal_path = Path(f"{db_path}-wal")
    shm_path = Path(f"{db_path}-shm")
    stale_wal_bytes = wal_path.read_bytes()
    stale_shm_bytes = shm_path.read_bytes() if shm_path.is_file() else b""
    conn.close()

    wal_path.write_bytes(stale_wal_bytes)
    if stale_shm_bytes:
        shm_path.write_bytes(stale_shm_bytes)
    assert wal_path.exists()

    cfg_path.write_text("model:\n  name: broken\n", encoding="utf-8")
    env_path.write_text("SECRET_KEY=broken\n", encoding="utf-8")

    res = db_backup.restore_backup(
        snapshot=manifest["snapshot_id"],
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
        env_path=env_path,
    )

    assert set(res["restored_files"]) == {"scanscribe.db", "config.yml", ".env"}
    assert not Path(f"{db_path}-wal").exists()
    assert not Path(f"{db_path}-shm").exists()
    assert _read_notes(db_path) == ["original-row"]
    assert cfg_path.read_text(encoding="utf-8") == "model:\n  name: original\n"
    assert env_path.read_text(encoding="utf-8") == "SECRET_KEY=orig\n"


def test_restore_rejects_corrupted_backup_before_touching_live_files(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    _init_wal_db(db_path, ["live-intact"])
    cfg_path.write_text("live: true\n", encoding="utf-8")

    manifest = db_backup.create_backup(
        reason="update",
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
        min_free_buffer_bytes=0,
    )
    assert manifest is not None
    snap_dir = Path(manifest["snapshot_dir"])
    (snap_dir / "scanscribe.db").write_bytes(b"corrupted-snapshot-bytes")

    with pytest.raises(db_backup.RestoreError):
        db_backup.restore_backup(
            snapshot=snap_dir,
            base_dir=tmp_path,
            db_path=db_path,
            config_path=cfg_path,
        )

    assert _read_notes(db_path) == ["live-intact"]
    assert cfg_path.read_text(encoding="utf-8") == "live: true\n"


def test_restore_supports_db_only_and_config_only(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    _init_wal_db(db_path, ["v1"])
    cfg_path.write_text("version: 1\n", encoding="utf-8")

    manifest = db_backup.create_backup(
        reason="manual",
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
        min_free_buffer_bytes=0,
    )
    assert manifest is not None

    _init_wal_db(db_path, ["v2"])
    cfg_path.write_text("version: 2\n", encoding="utf-8")

    db_backup.restore_backup(
        latest=True,
        restore_db=True,
        restore_config=False,
        restore_env=False,
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
    )
    assert _read_notes(db_path) == ["v1"]
    assert cfg_path.read_text(encoding="utf-8") == "version: 2\n"

    db_backup.restore_backup(
        latest=True,
        restore_db=False,
        restore_config=True,
        restore_env=False,
        base_dir=tmp_path,
        db_path=db_path,
        config_path=cfg_path,
    )
    assert cfg_path.read_text(encoding="utf-8") == "version: 1\n"


def test_resolve_install_paths_remaps_docker_app_paths_on_host(tmp_path: Path):
    (tmp_path / ".env").write_text(
        "DB_PATH=/app/data/scanscribe.db\nCONFIG_PATH=/app/config.yml\n",
        encoding="utf-8",
    )
    paths = db_backup.resolve_install_paths(tmp_path)
    assert paths["db_path"] == (tmp_path / "data" / "scanscribe.db").resolve()
    assert paths["config_path"] == (tmp_path / "config.yml").resolve()


def test_get_db_migration_state_classifications(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    heads = db_backup._get_head_revisions(repo_root)
    assert heads

    # 1. Non-existent DB -> no_db
    db_path = tmp_path / "scanscribe.db"
    assert db_backup.get_db_migration_state(db_path, repo_root)["state"] == "no_db"

    # 2. Existing tables without alembic_version -> unstamped_legacy
    _init_wal_db(db_path, ["legacy"])
    assert db_backup.get_db_migration_state(db_path, repo_root)["state"] == "unstamped_legacy"

    # 3. Stamped with older revision -> pending
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('a95e5b291054');")
    conn.commit()
    conn.close()
    if heads != ["a95e5b291054"]:
        assert db_backup.get_db_migration_state(db_path, repo_root)["state"] == "pending"

    # 4. Stamped with head revision -> up_to_date
    conn = sqlite3.connect(str(db_path))
    conn.execute("DELETE FROM alembic_version;")
    for h in heads:
        conn.execute("INSERT INTO alembic_version (version_num) VALUES (?);", (h,))
    conn.commit()
    conn.close()
    assert db_backup.get_db_migration_state(db_path, repo_root)["state"] == "up_to_date"


def test_run_safe_migration_skips_unstamped_legacy_without_backup(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    _init_wal_db(db_path, ["legacy-row"])

    with patch.object(db_backup, "_get_head_revisions", return_value=["rev_head"]), \
         patch("subprocess.run") as mock_run:
        rc = db_backup.run_safe_migration(base_dir=tmp_path, db_path=db_path)

    assert rc == 0
    mock_run.assert_not_called()
    assert not (tmp_path / "data" / "backups").exists()


def test_run_safe_migration_backs_up_pending_and_auto_restores_on_failure(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    _init_wal_db(db_path, ["before-migration"])
    cfg_path.write_text("keep: true\n", encoding="utf-8")

    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.execute("INSERT INTO alembic_version (version_num) VALUES ('rev_old');")
    conn.commit()
    conn.close()

    def failing_alembic(*args, **kwargs):
        # Simulate partial migration mutation before failing
        c = sqlite3.connect(str(db_path))
        c.execute("INSERT INTO notes (body) VALUES ('half-migrated-junk');")
        c.commit()
        c.close()
        return SimpleNamespace(returncode=1)

    with patch.object(db_backup, "_get_head_revisions", return_value=["rev_new"]), \
         patch("subprocess.run", side_effect=failing_alembic):
        rc = db_backup.run_safe_migration(base_dir=tmp_path, db_path=db_path, config_path=cfg_path)

    assert rc == 1
    assert _read_notes(db_path) == ["before-migration"]
    backups = db_backup.list_backups(base_dir=tmp_path, backup_root=db_path.parent / "backups")
    assert len(backups) == 1


def test_infer_legacy_alembic_revision_fingerprints_all_versions(tmp_path: Path):
    db_path = tmp_path / "legacy.db"
    assert db_backup.infer_legacy_alembic_revision(db_path) is None

    # Unrecognized schema (no log_entries) -> None
    _init_wal_db(db_path, ["unrelated"])
    assert db_backup.infer_legacy_alembic_revision(db_path) is None

    # Base v2.0 schema (log_entries only) -> a95e5b291054
    base_db = tmp_path / "rev_base.db"
    c = sqlite3.connect(str(base_db))
    c.execute("CREATE TABLE log_entries (id INTEGER PRIMARY KEY, filename TEXT, timestamp TEXT, transcript TEXT);")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "a95e5b291054"

    # + chat_threads / chat_messages -> a0c81eb53031
    c = sqlite3.connect(str(base_db))
    c.execute("CREATE TABLE chat_threads (id INTEGER PRIMARY KEY);")
    c.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, thread_id INTEGER);")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "a0c81eb53031"

    # + thought / tool_calls -> b7d41c9e2a15
    c = sqlite3.connect(str(base_db))
    c.execute("ALTER TABLE chat_messages ADD COLUMN thought TEXT;")
    c.execute("ALTER TABLE chat_messages ADD COLUMN tool_calls TEXT;")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "b7d41c9e2a15"

    # + ModernBERT columns -> c3e8f1a29b41
    c = sqlite3.connect(str(base_db))
    c.execute("CREATE TABLE span_store (id INTEGER PRIMARY KEY, seq_label TEXT, seq_score REAL, suppressed_by_noise INTEGER);")
    c.execute("CREATE TABLE entity_observations (id INTEGER PRIMARY KEY, confidence REAL, start_char INTEGER, end_char INTEGER);")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "c3e8f1a29b41"

    # + File metadata columns -> d4f9a2b81c03
    c = sqlite3.connect(str(base_db))
    for col in ("radio_id", "radio_alias", "system_name", "tgid", "frequency", "extra_metadata"):
        c.execute(f"ALTER TABLE log_entries ADD COLUMN {col} TEXT;")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "d4f9a2b81c03"

    # + Reprocess jobs table -> e5a1b3c79d20
    c = sqlite3.connect(str(base_db))
    c.execute("CREATE TABLE reprocess_jobs (id INTEGER PRIMARY KEY);")
    c.commit()
    c.close()
    assert db_backup.infer_legacy_alembic_revision(base_db) == "e5a1b3c79d20"


def test_run_safe_migration_stamps_and_upgrades_unstamped_v2_1_db(tmp_path: Path):
    """End-to-end: unstamped v2.1.x DB gets backed up, stamped b7d41c9e2a15, and upgraded to head."""
    repo_root = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text("model:\n  name: test\n", encoding="utf-8")

    env = os.environ.copy()
    env["DB_PATH"] = str(db_path)
    env["CONFIG_PATH"] = str(cfg_path)
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "b7d41c9e2a15"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"setup alembic upgrade failed: {res.stderr}\n{res.stdout}"

    # Insert an existing v2.1.x transmission row and remove alembic_version to replicate unstamped DB
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO log_entries (filename, timestamp, transcript, talkgroup) VALUES (?, ?, ?, ?)",
        ("legacy_clip.mp3", "2026-12-01T12:00:00+00:00", "Unit 42 responding", "Dispatch"),
    )
    conn.execute("DROP TABLE alembic_version;")
    conn.commit()
    conn.close()

    pre_state = db_backup.get_db_migration_state(db_path, repo_root)
    assert pre_state["state"] == "unstamped_legacy"
    assert pre_state["inferred_revision"] == "b7d41c9e2a15"

    rc = db_backup.run_safe_migration(
        reason="pre-migration",
        base_dir=repo_root,
        db_path=db_path,
        config_path=cfg_path,
        backup_root=db_path.parent / "backups",
        python_executable=sys.executable,
    )
    assert rc == 0

    backups = db_backup.list_backups(base_dir=repo_root, backup_root=db_path.parent / "backups")
    assert len(backups) == 1

    conn = sqlite3.connect(str(db_path))
    try:
        revs = [r[0] for r in conn.execute("SELECT version_num FROM alembic_version;").fetchall()]
        assert revs == ["e5a1b3c79d20"]

        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert "reprocess_jobs" in tables

        log_cols = {r[1] for r in conn.execute("PRAGMA table_info(log_entries);").fetchall()}
        assert {"radio_id", "radio_alias", "system_name", "tgid", "frequency", "extra_metadata"}.issubset(log_cols)

        span_cols = {r[1] for r in conn.execute("PRAGMA table_info(span_store);").fetchall()}
        assert {"seq_label", "seq_score", "suppressed_by_noise"}.issubset(span_cols)

        obs_cols = {r[1] for r in conn.execute("PRAGMA table_info(entity_observations);").fetchall()}
        assert {"confidence", "start_char", "end_char"}.issubset(obs_cols)

        rows = conn.execute("SELECT filename, transcript, talkgroup FROM log_entries;").fetchall()
        assert rows == [("legacy_clip.mp3", "Unit 42 responding", "Dispatch")]
    finally:
        conn.close()


def test_run_safe_migration_restores_backup_when_upgrade_fails_after_stamp(tmp_path: Path):
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    cfg_path.write_text("keep: true\n", encoding="utf-8")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(db_path))
    c.execute("CREATE TABLE log_entries (id INTEGER PRIMARY KEY, body TEXT);")
    c.execute("INSERT INTO log_entries (body) VALUES ('pre-stamp-data');")
    c.commit()
    c.close()

    def fake_alembic(cmd, **kwargs):
        if "stamp" in cmd:
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
            conn.execute("INSERT INTO alembic_version (version_num) VALUES ('a95e5b291054');")
            conn.commit()
            conn.close()
            return SimpleNamespace(returncode=0)
        # Fail during upgrade after mutating DB
        conn = sqlite3.connect(str(db_path))
        conn.execute("DELETE FROM log_entries;")
        conn.commit()
        conn.close()
        return SimpleNamespace(returncode=1)

    with patch.object(db_backup, "_get_head_revisions", return_value=["d4f9a2b81c03"]), \
         patch("subprocess.run", side_effect=fake_alembic):
        rc = db_backup.run_safe_migration(base_dir=tmp_path, db_path=db_path, config_path=cfg_path)

    assert rc == 1
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()}
        assert "alembic_version" not in tables
        rows = [r[0] for r in conn.execute("SELECT body FROM log_entries;").fetchall()]
        assert rows == ["pre-stamp-data"]
    finally:
        conn.close()


def test_get_db_migration_state_treats_empty_alembic_version_as_unstamped_legacy(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "empty_version.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE log_entries (id INTEGER PRIMARY KEY, filename TEXT, timestamp TEXT, transcript TEXT);")
    conn.execute("CREATE TABLE chat_threads (id INTEGER PRIMARY KEY);")
    conn.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, thought TEXT, tool_calls TEXT);")
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.commit()
    conn.close()

    mig = db_backup.get_db_migration_state(db_path, repo_root)
    assert mig["state"] == "unstamped_legacy"
    assert mig["inferred_revision"] == "b7d41c9e2a15"


def test_plain_alembic_upgrade_head_recovers_empty_alembic_version_v2_1_db(tmp_path: Path):
    """Exact replica of v2.2.0 cmd_update() running plain `alembic upgrade head` against an empty alembic_version DB."""
    repo_root = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text("model:\n  name: test\n", encoding="utf-8")

    env = os.environ.copy()
    env["DB_PATH"] = str(db_path)
    env["CONFIG_PATH"] = str(cfg_path)
    setup_res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "b7d41c9e2a15"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert setup_res.returncode == 0, f"setup failed: {setup_res.stderr}\n{setup_res.stdout}"

    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO log_entries (filename, timestamp, transcript, talkgroup) VALUES (?, ?, ?, ?)",
        ("angus_clip.mp3", "2026-12-13T12:00:00+00:00", "Unit 7 clear", "Fire"),
    )
    # Emulate empty alembic_version left behind by an earlier failed migration attempt
    conn.execute("DELETE FROM alembic_version;")
    conn.commit()
    conn.close()

    upg_res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert upg_res.returncode == 0, f"alembic upgrade head failed: {upg_res.stderr}\n{upg_res.stdout}"

    conn = sqlite3.connect(str(db_path))
    try:
        revs = [r[0] for r in conn.execute("SELECT version_num FROM alembic_version;").fetchall()]
        assert revs == ["e5a1b3c79d20"]

        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert "reprocess_jobs" in tables

        log_cols = {r[1] for r in conn.execute("PRAGMA table_info(log_entries);").fetchall()}
        assert {"radio_id", "radio_alias", "system_name", "tgid", "frequency", "extra_metadata"}.issubset(log_cols)

        span_cols = {r[1] for r in conn.execute("PRAGMA table_info(span_store);").fetchall()}
        assert {"seq_label", "seq_score", "suppressed_by_noise"}.issubset(span_cols)

        obs_cols = {r[1] for r in conn.execute("PRAGMA table_info(entity_observations);").fetchall()}
        assert {"confidence", "start_char", "end_char"}.issubset(obs_cols)

        rows = conn.execute("SELECT filename, transcript, talkgroup FROM log_entries;").fetchall()
        assert rows == [("angus_clip.mp3", "Unit 7 clear", "Fire")]
    finally:
        conn.close()


def test_plain_alembic_current_does_not_mutate_empty_alembic_version(tmp_path: Path):
    repo_root = Path(__file__).resolve().parent.parent
    db_path = tmp_path / "data" / "scanscribe.db"
    cfg_path = tmp_path / "config.yml"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text("model:\n  name: test\n", encoding="utf-8")

    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE log_entries (id INTEGER PRIMARY KEY, filename TEXT, timestamp TEXT, transcript TEXT);")
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);")
    conn.commit()
    conn.close()

    env = os.environ.copy()
    env["DB_PATH"] = str(db_path)
    env["CONFIG_PATH"] = str(cfg_path)
    cur_res = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cur_res.returncode == 0

    conn = sqlite3.connect(str(db_path))
    try:
        revs = conn.execute("SELECT version_num FROM alembic_version;").fetchall()
        assert revs == []
    finally:
        conn.close()
