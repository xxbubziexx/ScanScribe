"""Pre-update/pre-migration backup, verification, and failsafe restore for ScanScribe.

Safely snapshots:
- Unified SQLite database (via sqlite3.Connection.backup() to capture WAL frames cleanly)
- config.yml
- .env

Restores config.yml and .env in-place (shutil.copyfile) so Docker single-file bind
mounts (./config.yml:/app/config.yml) do not raise EBUSY, and removes stale
SQLite -wal / -shm / -journal sidecars when restoring scanscribe.db.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from typing import Any, Callable

try:
    from sqlalchemy import text as sa_text
except ImportError:  # pragma: no cover - optional when running standalone before venv install
    sa_text = None  # type: ignore[assignment]

try:
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory
except ImportError:  # pragma: no cover - optional when running standalone before venv install
    AlembicConfig = None  # type: ignore[assignment]
    ScriptDirectory = None  # type: ignore[assignment]

logger = logging.getLogger("scanscribe.db_backup")

DEFAULT_KEEP_BACKUPS = 5
DEFAULT_MIN_FREE_BUFFER_BYTES = 10 * 1024 * 1024  # 10 MiB safety margin


class BackupError(RuntimeError):
    """Raised when creating or verifying a backup snapshot fails."""


class InsufficientDiskSpaceError(BackupError):
    """Raised when target filesystem lacks enough free space for a safe backup."""


class BackupVerificationError(BackupError):
    """Raised when a SQLite backup or target fails PRAGMA quick_check."""


class RestoreError(RuntimeError):
    """Raised when restoring a backup snapshot fails."""


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Read key=value pairs from a .env file without mutating os.environ."""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        with open(env_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip("'\"")
                if key:
                    values[key] = val
    except OSError as exc:
        logger.warning("Could not read .env file at %s: %s", env_path, exc)
    return values


def _resolve_path_value(raw_val: str | None, base_dir: Path, default_path: Path) -> Path:
    if not raw_val:
        return default_path
    # Docker-generated .env files record container-internal /app/... paths; when running
    # CLI/installer commands on the host (base_dir != /app), map them under base_dir.
    if raw_val.startswith("/app/") and base_dir.as_posix() != "/app":
        return (base_dir / raw_val[len("/app/"):]).resolve()
    candidate = Path(raw_val)
    if not candidate.is_absolute():
        return (base_dir / candidate).resolve()
    return candidate


_DEFAULT_BASE_DIR = Path(__file__).resolve().parent.parent


def resolve_install_paths(base_dir: Path | None = None) -> dict[str, Path]:
    """Resolve install root, DB path, config.yml, .env, and backup directory."""
    root = (base_dir or _DEFAULT_BASE_DIR).resolve()
    env_path = root / ".env"
    env_vars = _parse_env_file(env_path)

    # Only inherit process-wide DB_PATH / CONFIG_PATH when targeting the active install root;
    # explicit --install-dir targets must resolve strictly within their own directory/.env.
    use_process_env = base_dir is None or root == _DEFAULT_BASE_DIR
    raw_db = (os.environ.get("DB_PATH") if use_process_env else None) or env_vars.get("DB_PATH")
    raw_cfg = (os.environ.get("CONFIG_PATH") if use_process_env else None) or env_vars.get("CONFIG_PATH")

    db_path = _resolve_path_value(raw_db, root, root / "data" / "scanscribe.db")
    config_path = _resolve_path_value(raw_cfg, root, root / "config.yml")
    backup_root = db_path.parent / "backups"

    return {
        "base_dir": root,
        "db_path": db_path,
        "config_path": config_path,
        "env_path": env_path,
        "backup_root": backup_root,
    }


def _remove_sqlite_sidecars(db_path: Path) -> None:
    """Remove WAL/SHM/rollback-journal sidecar files adjacent to db_path."""
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(f"{db_path}{suffix}")
        try:
            sidecar.unlink(missing_ok=True)
        except OSError as exc:
            raise RestoreError(f"Failed to remove stale SQLite sidecar {sidecar}: {exc}") from exc


def verify_sqlite_integrity(db_path: Path) -> None:
    """Run PRAGMA quick_check on db_path and raise BackupVerificationError if invalid."""
    if not db_path.is_file():
        raise BackupVerificationError(f"SQLite file does not exist: {db_path}")
    if db_path.stat().st_size == 0:
        raise BackupVerificationError(f"SQLite file is empty (0 bytes): {db_path}")

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        rows = conn.execute("PRAGMA quick_check;").fetchall()
    except sqlite3.Error as exc:
        raise BackupVerificationError(f"SQLite integrity check failed for {db_path}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()

    if rows != [("ok",)]:
        detail = "; ".join(str(r[0]) for r in rows[:5]) if rows else "no rows returned"
        raise BackupVerificationError(f"SQLite PRAGMA quick_check failed for {db_path}: {detail}")


def _get_head_revisions(base_dir: Path) -> list[str]:
    """Return Alembic script head revisions from alembic.ini if available."""
    alembic_ini = base_dir / "alembic.ini"
    if not alembic_ini.is_file() or AlembicConfig is None or ScriptDirectory is None:
        return []
    try:
        cfg = AlembicConfig(str(alembic_ini))
        script_loc = cfg.get_main_option("script_location")
        if script_loc and not Path(script_loc).is_absolute():
            # Ensure relative script_location resolves against base_dir even if CWD differs
            resolved_loc = (base_dir / script_loc).resolve()
            if resolved_loc.exists():
                cfg.set_main_option("script_location", str(resolved_loc))
        script = ScriptDirectory.from_config(cfg)
        return sorted(script.get_heads())
    except Exception as exc:
        logger.warning("Could not resolve Alembic heads from %s: %s", alembic_ini, exc)
        return []


def _infer_legacy_revision_from_schema(
    tables: set[str],
    get_cols: Callable[[str], set[str]],
) -> str | None:
    """Map an existing SQLite table/column snapshot to its historical Alembic revision."""
    if "log_entries" not in tables:
        return None

    rev = "a95e5b291054"

    if {"chat_threads", "chat_messages"}.issubset(tables):
        rev = "a0c81eb53031"
        if {"thought", "tool_calls"}.issubset(get_cols("chat_messages")):
            rev = "b7d41c9e2a15"
            if (
                {"seq_label", "seq_score", "suppressed_by_noise"}.issubset(get_cols("span_store"))
                and {"confidence", "start_char", "end_char"}.issubset(
                    get_cols("entity_observations")
                )
            ):
                rev = "c3e8f1a29b41"
                if {
                    "radio_id",
                    "radio_alias",
                    "system_name",
                    "tgid",
                    "frequency",
                    "extra_metadata",
                }.issubset(get_cols("log_entries")):
                    rev = "d4f9a2b81c03"
                    if "reprocess_jobs" in tables:
                        rev = "e5a1b3c79d20"

    return rev


def infer_legacy_alembic_revision_from_connection(connection: Any) -> str | None:
    """Infer the historical Alembic revision from an open SQLAlchemy Connection."""
    if sa_text is None:
        return None

    tables = {
        str(row[0])
        for row in connection.execute(
            sa_text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';")
        ).fetchall()
    }

    def _cols(table_name: str) -> set[str]:
        if table_name not in tables:
            return set()
        return {
            str(row[1])
            for row in connection.execute(sa_text(f'PRAGMA table_info("{table_name}");')).fetchall()
            if len(row) > 1
        }

    return _infer_legacy_revision_from_schema(tables, _cols)


def infer_legacy_alembic_revision(db_path: Path) -> str | None:
    """Infer the historical Alembic revision of an unstamped ScanScribe SQLite DB.

    Inspects table and column presence read-only without mutating the DB.
    Returns ``None`` if the database does not exist or does not look like a
    ScanScribe schema (e.g. lacks ``log_entries``).
    """
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return None

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        }

        def _cols(table_name: str) -> set[str]:
            if table_name not in tables:
                return set()
            return {
                str(row[1])
                for row in conn.execute(f'PRAGMA table_info("{table_name}");').fetchall()
                if len(row) > 1
            }

        return _infer_legacy_revision_from_schema(tables, _cols)
    except sqlite3.Error as exc:
        logger.warning("Could not fingerprint legacy SQLite schema for %s: %s", db_path, exc)
        return None
    finally:
        if conn is not None:
            conn.close()


def get_db_migration_state(db_path: Path, base_dir: Path) -> dict[str, Any]:
    """Inspect SQLite schema and Alembic version state without modifying the DB."""
    head_revisions = _get_head_revisions(base_dir)
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return {
            "state": "no_db",
            "current_revisions": [],
            "head_revisions": head_revisions,
            "inferred_revision": None,
            "table_count": 0,
        }

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=15.0)
        table_rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
        tables = {row[0] for row in table_rows}

        if not tables:
            return {
                "state": "no_db",
                "current_revisions": [],
                "head_revisions": head_revisions,
                "inferred_revision": None,
                "table_count": 0,
            }

        if "alembic_version" not in tables:
            inferred = infer_legacy_alembic_revision(db_path)
            return {
                "state": "unstamped_legacy",
                "current_revisions": [],
                "head_revisions": head_revisions,
                "inferred_revision": inferred,
                "table_count": len(tables),
            }

        rev_rows = conn.execute("SELECT version_num FROM alembic_version;").fetchall()
        current_revisions = sorted(str(row[0]) for row in rev_rows if row and row[0])
    except sqlite3.Error as exc:
        raise BackupError(f"Failed to inspect migration state of {db_path}: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()

    if not current_revisions:
        inferred = infer_legacy_alembic_revision(db_path)
        return {
            "state": "unstamped_legacy",
            "current_revisions": [],
            "head_revisions": head_revisions,
            "inferred_revision": inferred,
            "table_count": len(tables),
        }

    if head_revisions and set(current_revisions) == set(head_revisions):
        state = "up_to_date"
    else:
        state = "pending"

    return {
        "state": state,
        "current_revisions": current_revisions,
        "head_revisions": head_revisions,
        "inferred_revision": None,
        "table_count": len(tables),
    }


def _sanitize_reason(reason: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (reason or "backup").strip()).strip("-").lower()
    return cleaned or "backup"


def _set_private_permissions(path: Path, is_dir: bool = False) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, 0o700 if is_dir else 0o600)
    except OSError as exc:
        logger.warning("Could not set permissions on %s: %s", path, exc)


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    tmp_path = target.parent / f".{target.name}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp_path, target)


def _sqlite_online_backup(src_db: Path, dst_tmp_db: Path) -> None:
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(src_db), timeout=15.0)
        dst_conn = sqlite3.connect(str(dst_tmp_db), timeout=15.0)
        src_conn.backup(dst_conn)
    except sqlite3.Error as exc:
        raise BackupError(f"SQLite online backup failed for {src_db}: {exc}") from exc
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()


def _format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def list_backups(
    backup_root: Path | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return available backup manifests sorted newest-first."""
    paths = resolve_install_paths(base_dir)
    root = backup_root or paths["backup_root"]
    if not root.is_dir():
        return []

    manifests: list[dict[str, Any]] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        manifest_path = entry / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Skipping unreadable backup manifest %s: %s", manifest_path, exc)
            continue
        if not isinstance(data, dict):
            continue
        data["snapshot_dir"] = str(entry)
        data.setdefault("snapshot_id", entry.name)
        manifests.append(data)

    manifests.sort(
        key=lambda item: (str(item.get("created_at") or ""), str(item.get("snapshot_id") or "")),
        reverse=True,
    )
    return manifests


def prune_backups(backup_root: Path, keep: int = DEFAULT_KEEP_BACKUPS) -> list[str]:
    """Delete oldest valid backup snapshots beyond `keep`, returning removed IDs."""
    if keep <= 0 or not backup_root.is_dir():
        return []

    manifests = list_backups(backup_root=backup_root)
    if len(manifests) <= keep:
        return []

    removed: list[str] = []
    for item in manifests[keep:]:
        snap_dir = Path(item["snapshot_dir"])
        snap_id = str(item.get("snapshot_id") or snap_dir.name)
        try:
            shutil.rmtree(snap_dir)
            removed.append(snap_id)
        except OSError as exc:
            logger.warning("Failed to prune old backup %s: %s", snap_dir, exc)
    return removed


def create_backup(
    *,
    reason: str = "update",
    base_dir: Path | None = None,
    db_path: Path | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
    backup_root: Path | None = None,
    keep: int = DEFAULT_KEEP_BACKUPS,
    git_sha: str | None = None,
    git_branch: str | None = None,
    min_free_buffer_bytes: int = DEFAULT_MIN_FREE_BUFFER_BYTES,
) -> dict[str, Any] | None:
    """Create a verified backup snapshot of scanscribe.db, config.yml, and .env.

    Returns the manifest dict, or None when none of the target files exist yet.
    """
    paths = resolve_install_paths(base_dir)
    resolved_base = paths["base_dir"]
    resolved_db = db_path or paths["db_path"]
    resolved_cfg = config_path or paths["config_path"]
    resolved_env = env_path or paths["env_path"]
    resolved_root = backup_root or (resolved_db.parent / "backups")

    has_db = resolved_db.is_file()
    has_cfg = resolved_cfg.is_file()
    has_env = resolved_env.is_file()

    if not (has_db or has_cfg or has_env):
        return None

    # Pre-flight disk space check
    total_source_bytes = 0
    if has_db:
        total_source_bytes += resolved_db.stat().st_size
        wal_path = Path(f"{resolved_db}-wal")
        if wal_path.is_file():
            total_source_bytes += wal_path.stat().st_size
    if has_cfg:
        total_source_bytes += resolved_cfg.stat().st_size
    if has_env:
        total_source_bytes += resolved_env.stat().st_size

    resolved_root.mkdir(parents=True, exist_ok=True)
    _set_private_permissions(resolved_root, is_dir=True)

    required_bytes = int(total_source_bytes * 1.25) + max(0, int(min_free_buffer_bytes))
    free_bytes = shutil.disk_usage(resolved_root).free
    if free_bytes < required_bytes:
        raise InsufficientDiskSpaceError(
            f"Insufficient free disk space in {resolved_root}: "
            f"{_format_mb(free_bytes)} available, {_format_mb(required_bytes)} required "
            f"(source size {_format_mb(total_source_bytes)})."
        )

    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.strftime("%Y%m%d-%H%M%S")
    short_sha = (git_sha or "").strip()[:7]
    base_name = f"pre-{_sanitize_reason(reason)}-{stamp}"
    if short_sha:
        base_name = f"{base_name}-{short_sha}"

    snapshot_dir = resolved_root / base_name
    counter = 2
    while snapshot_dir.exists():
        snapshot_dir = resolved_root / f"{base_name}-{counter}"
        counter += 1

    snapshot_dir.mkdir(parents=True, exist_ok=False)
    _set_private_permissions(snapshot_dir, is_dir=True)

    try:
        files_meta: dict[str, Any] = {
            "db": {"backed_up": False},
            "config": {"backed_up": False},
            "env": {"backed_up": False},
        }
        alembic_revisions: list[str] = []

        if has_db:
            migration_info = get_db_migration_state(resolved_db, resolved_base)
            alembic_revisions = list(migration_info.get("current_revisions") or [])
            tmp_db = snapshot_dir / "scanscribe.db.tmp"
            final_db = snapshot_dir / "scanscribe.db"
            _sqlite_online_backup(resolved_db, tmp_db)
            verify_sqlite_integrity(tmp_db)
            os.replace(tmp_db, final_db)
            _set_private_permissions(final_db, is_dir=False)
            files_meta["db"] = {
                "backed_up": True,
                "filename": "scanscribe.db",
                "size_bytes": final_db.stat().st_size,
                "quick_check": "ok",
                "migration_state": migration_info.get("state"),
            }

        if has_cfg:
            dst_cfg = snapshot_dir / "config.yml"
            shutil.copy2(resolved_cfg, dst_cfg)
            files_meta["config"] = {
                "backed_up": True,
                "filename": "config.yml",
                "size_bytes": dst_cfg.stat().st_size,
            }

        if has_env:
            dst_env = snapshot_dir / ".env"
            shutil.copy2(resolved_env, dst_env)
            _set_private_permissions(dst_env, is_dir=False)
            files_meta["env"] = {
                "backed_up": True,
                "filename": ".env",
                "size_bytes": dst_env.stat().st_size,
            }

        manifest: dict[str, Any] = {
            "snapshot_id": snapshot_dir.name,
            "snapshot_dir": str(snapshot_dir),
            "created_at": now_utc.isoformat(),
            "reason": reason,
            "git_sha": git_sha,
            "git_branch": git_branch,
            "alembic_revisions": alembic_revisions,
            "db_path": str(resolved_db),
            "config_path": str(resolved_cfg),
            "env_path": str(resolved_env),
            "files": files_meta,
        }
        _atomic_write_json(snapshot_dir / "manifest.json", manifest)
    except Exception:
        shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise

    if keep > 0:
        prune_backups(resolved_root, keep=keep)

    return manifest


def _resolve_snapshot_dir(
    *,
    snapshot: str | Path | None,
    latest: bool,
    backup_root: Path,
) -> Path:
    if latest:
        available = list_backups(backup_root=backup_root)
        if not available:
            raise RestoreError(f"No backups found in {backup_root}.")
        return Path(available[0]["snapshot_dir"])

    if not snapshot:
        raise RestoreError("Provide a snapshot ID/path or pass --latest.")

    candidate = Path(snapshot)
    if candidate.is_dir() and (candidate / "manifest.json").is_file():
        return candidate

    named = backup_root / str(snapshot)
    if named.is_dir() and (named / "manifest.json").is_file():
        return named

    raise RestoreError(f"Backup snapshot not found: {snapshot} (searched in {backup_root}).")


def restore_backup(
    *,
    snapshot: str | Path | None = None,
    latest: bool = False,
    restore_db: bool = True,
    restore_config: bool = True,
    restore_env: bool = True,
    base_dir: Path | None = None,
    db_path: Path | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
    backup_root: Path | None = None,
) -> dict[str, Any]:
    """Restore database, config.yml, and/or .env from a verified snapshot."""
    paths = resolve_install_paths(base_dir)
    resolved_db = db_path or paths["db_path"]
    resolved_cfg = config_path or paths["config_path"]
    resolved_env = env_path or paths["env_path"]
    resolved_root = backup_root or (resolved_db.parent / "backups")

    snap_dir = _resolve_snapshot_dir(snapshot=snapshot, latest=latest, backup_root=resolved_root)
    manifest_path = snap_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RestoreError(f"Could not read manifest in {snap_dir}: {exc}") from exc

    snap_db = snap_dir / "scanscribe.db"
    snap_cfg = snap_dir / "config.yml"
    snap_env = snap_dir / ".env"

    # Validate backed-up SQLite integrity before touching any live files.
    if restore_db and snap_db.is_file():
        try:
            verify_sqlite_integrity(snap_db)
        except BackupVerificationError as exc:
            raise RestoreError(f"Refusing to restore corrupted backup {snap_db}: {exc}") from exc

    restored_files: list[str] = []

    if restore_db and snap_db.is_file():
        resolved_db.parent.mkdir(parents=True, exist_ok=True)
        staged = resolved_db.parent / f".{resolved_db.name}.restore.tmp"
        try:
            shutil.copyfile(snap_db, staged)
            verify_sqlite_integrity(staged)
            _remove_sqlite_sidecars(resolved_db)
            os.replace(staged, resolved_db)
            _remove_sqlite_sidecars(resolved_db)
            verify_sqlite_integrity(resolved_db)
        except Exception as exc:
            staged.unlink(missing_ok=True)
            raise RestoreError(f"Database restore failed for {resolved_db}: {exc}") from exc
        restored_files.append("scanscribe.db")

    # Write config.yml and .env in-place (never os.replace) so single-file Docker bind mounts
    # do not fail with EBUSY.
    if restore_config and snap_cfg.is_file():
        resolved_cfg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(snap_cfg, resolved_cfg)
        restored_files.append("config.yml")

    if restore_env and snap_env.is_file():
        resolved_env.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(snap_env, resolved_env)
        _set_private_permissions(resolved_env, is_dir=False)
        restored_files.append(".env")

    if not restored_files:
        raise RestoreError(
            f"Snapshot {snap_dir.name} contained none of the requested restore targets."
        )

    return {
        "snapshot_id": manifest.get("snapshot_id", snap_dir.name),
        "snapshot_dir": str(snap_dir),
        "restored_files": restored_files,
        "manifest": manifest,
    }


def run_safe_migration(
    *,
    reason: str = "pre-migration",
    keep: int = DEFAULT_KEEP_BACKUPS,
    base_dir: Path | None = None,
    db_path: Path | None = None,
    config_path: Path | None = None,
    env_path: Path | None = None,
    backup_root: Path | None = None,
    python_executable: str | None = None,
) -> int:
    """Run Alembic upgrade head with pre-migration backup and fail-closed restore."""
    paths = resolve_install_paths(base_dir)
    resolved_base = paths["base_dir"]
    resolved_db = db_path or paths["db_path"]
    resolved_cfg = config_path or paths["config_path"]
    resolved_env = env_path or paths["env_path"]
    resolved_root = backup_root or (resolved_db.parent / "backups")

    try:
        mig = get_db_migration_state(resolved_db, resolved_base)
    except BackupError as exc:
        print(f"[X] Could not inspect database migration state: {exc}", file=sys.stderr)
        return 1

    def _restore_on_migration_failure(bak_snapshot: dict[str, Any] | None) -> None:
        if bak_snapshot is None:
            return
        print(
            f"[*] Failsafe: restoring database from {bak_snapshot['snapshot_dir']}...",
            file=sys.stderr,
        )
        try:
            restore_backup(
                snapshot=bak_snapshot["snapshot_dir"],
                restore_db=True,
                restore_config=False,
                restore_env=False,
                base_dir=resolved_base,
                db_path=resolved_db,
                config_path=resolved_cfg,
                env_path=resolved_env,
                backup_root=resolved_root,
            )
            print("[✓] Database restored cleanly to pre-migration state.", file=sys.stderr)
        except RestoreError as exc:
            print(f"[X] CRITICAL: Failsafe database restore failed: {exc}", file=sys.stderr)

    state = mig["state"]
    if state == "up_to_date":
        heads = ", ".join(mig["head_revisions"]) or "head"
        print(f"[✓] Database schema is already at head ({heads}); skipping migration backup.")
        return 0

    py_exe = python_executable or sys.executable
    env = os.environ.copy()
    env["DB_PATH"] = str(resolved_db)
    env["CONFIG_PATH"] = str(resolved_cfg)

    snapshot: dict[str, Any] | None = None
    if state == "unstamped_legacy":
        inferred_rev = mig.get("inferred_revision")
        if not inferred_rev:
            print(
                "[!] Database has existing tables without an alembic_version table and does not match "
                "a known ScanScribe schema.\n"
                "[!] Skipping automatic 'alembic upgrade head' to avoid colliding with existing tables.\n"
                f"[!] Back up {resolved_db} and inspect schema revisions manually before running Alembic."
            )
            return 0

        print(
            f"[*] Unstamped legacy ScanScribe database detected (inferred revision: {inferred_rev}). "
            "Creating pre-migration backup..."
        )
        try:
            snapshot = create_backup(
                reason=reason,
                base_dir=resolved_base,
                db_path=resolved_db,
                config_path=resolved_cfg,
                env_path=resolved_env,
                backup_root=resolved_root,
                keep=keep,
            )
        except BackupError as exc:
            print(f"[X] Pre-migration backup failed; aborting migration: {exc}", file=sys.stderr)
            return 1
        if snapshot is not None:
            print(f"[✓] Backup created: {snapshot['snapshot_dir']}")

        print(f"[*] Stamping database revision '{inferred_rev}'...")
        try:
            stamp_result = subprocess.run(
                [py_exe, "-m", "alembic", "stamp", inferred_rev],
                cwd=str(resolved_base),
                env=env,
                check=False,
            )
        except OSError as exc:
            print(f"[X] Failed to launch Alembic stamp: {exc}", file=sys.stderr)
            stamp_result = None

        if stamp_result is None or stamp_result.returncode != 0:
            rc = stamp_result.returncode if stamp_result is not None else 1
            print(f"[X] Alembic stamp failed (exit code {rc}).", file=sys.stderr)
            _restore_on_migration_failure(snapshot)
            return 1

        if mig["head_revisions"] == [inferred_rev]:
            print(f"[✓] Legacy database stamped cleanly at head ({inferred_rev}).")
            return 0

    elif state == "pending":
        print(
            f"[*] Pending database migration detected ({mig['current_revisions']} -> {mig['head_revisions']}). "
            "Creating pre-migration backup..."
        )
        try:
            snapshot = create_backup(
                reason=reason,
                base_dir=resolved_base,
                db_path=resolved_db,
                config_path=resolved_cfg,
                env_path=resolved_env,
                backup_root=resolved_root,
                keep=keep,
            )
        except BackupError as exc:
            print(f"[X] Pre-migration backup failed; aborting migration: {exc}", file=sys.stderr)
            return 1
        if snapshot is not None:
            print(f"[✓] Backup created: {snapshot['snapshot_dir']}")

    print("[*] Applying database migrations (alembic upgrade head)...")
    try:
        result = subprocess.run(
            [py_exe, "-m", "alembic", "upgrade", "head"],
            cwd=str(resolved_base),
            env=env,
            check=False,
        )
    except OSError as exc:
        print(f"[X] Failed to launch Alembic: {exc}", file=sys.stderr)
        result = None

    if result is not None and result.returncode == 0:
        print("[✓] Database migrations applied successfully.")
        return 0

    rc = result.returncode if result is not None else 1
    print(f"[X] Database migration failed (exit code {rc}).", file=sys.stderr)
    _restore_on_migration_failure(snapshot)
    return 1


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.db_backup",
        description="ScanScribe database and configuration backup/restore tool",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_bak = sub.add_parser("backup", help="Create a verified backup of scanscribe.db, config.yml, and .env")
    p_bak.add_argument("--reason", default="manual", help="Label for backup directory name")
    p_bak.add_argument("--keep", type=int, default=DEFAULT_KEEP_BACKUPS, help="Number of snapshots to retain")
    p_bak.add_argument("--install-dir", type=Path, default=None, help="ScanScribe root directory")
    p_bak.add_argument("--json", action="store_true", dest="as_json", help="Print manifest JSON")

    p_list = sub.add_parser("list", help="List available backup snapshots")
    p_list.add_argument("--install-dir", type=Path, default=None, help="ScanScribe root directory")
    p_list.add_argument("--json", action="store_true", dest="as_json", help="Print JSON list")

    p_res = sub.add_parser("restore", help="Restore database and/or configuration from a snapshot")
    p_res.add_argument("snapshot", nargs="?", default=None, help="Snapshot ID or directory path")
    p_res.add_argument("--latest", action="store_true", help="Restore the newest snapshot")
    mode = p_res.add_mutually_exclusive_group()
    mode.add_argument("--db-only", action="store_true", help="Restore scanscribe.db only")
    mode.add_argument("--config-only", action="store_true", help="Restore config.yml and .env only")
    p_res.add_argument("--install-dir", type=Path, default=None, help="ScanScribe root directory")

    p_mig = sub.add_parser("safe-migrate", help="Back up DB if migrations pending, run alembic upgrade head, and auto-restore on failure")
    p_mig.add_argument("--reason", default="pre-migration", help="Label for backup directory name")
    p_mig.add_argument("--keep", type=int, default=DEFAULT_KEEP_BACKUPS, help="Number of snapshots to retain")
    p_mig.add_argument("--install-dir", type=Path, default=None, help="ScanScribe root directory")

    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _build_cli_parser().parse_args(argv)

    if args.command == "backup":
        try:
            manifest = create_backup(
                reason=args.reason,
                base_dir=args.install_dir,
                keep=args.keep,
            )
        except BackupError as exc:
            print(f"[X] Backup failed: {exc}", file=sys.stderr)
            return 1
        if manifest is None:
            if args.as_json:
                print("null")
            else:
                print("[i] No database or config files found to back up.")
            return 0
        if args.as_json:
            print(json.dumps(manifest))
        else:
            print(f"[✓] Backup created: {manifest['snapshot_dir']}")
        return 0

    if args.command == "list":
        items = list_backups(base_dir=args.install_dir)
        if args.as_json:
            print(json.dumps(items, indent=2))
            return 0
        if not items:
            print("[i] No backups found.")
            return 0
        for item in items:
            files = item.get("files") or {}
            present = [k for k in ("db", "config", "env") if files.get(k, {}).get("backed_up")]
            print(
                f"{item.get('snapshot_id')}  created={item.get('created_at')}  "
                f"reason={item.get('reason')}  files={','.join(present)}"
            )
        return 0

    if args.command == "restore":
        try:
            res = restore_backup(
                snapshot=args.snapshot,
                latest=args.latest,
                restore_db=not args.config_only,
                restore_config=not args.db_only,
                restore_env=not args.db_only,
                base_dir=args.install_dir,
            )
        except RestoreError as exc:
            print(f"[X] Restore failed: {exc}", file=sys.stderr)
            return 1
        print(f"[✓] Restored {', '.join(res['restored_files'])} from {res['snapshot_id']}")
        return 0

    if args.command == "safe-migrate":
        return run_safe_migration(
            reason=args.reason,
            keep=args.keep,
            base_dir=args.install_dir,
        )

    return 1


if __name__ == "__main__":
    sys.exit(main())
