"""ScanScribe data retention — full, date-driven purge.

Replaces the per-row purge that previously lived in ``routes/maintenance.py``, which had
four defects:

1. It reported ``deleted_count``/``audio_files_deleted`` derived from ORM rows only, so
   "Removed 0 entries and 0 audio files" was unverifiable against the disk.
2. It resolved audio as ``output_dir / Path(audio_path).name``, throwing away any
   directory component — fine only while ``audio_storage/`` is flat, fatal once sharded.
3. It deleted the DB row even when the audio file could not be removed, silently
   manufacturing orphan files that no later purge can ever see.
4. It never reclaimed SQLite pages, so deleting rows freed nothing.

Retention semantics
-------------------
* A row expires when ``log_entries.log_date < cutoff`` (cutoff = today - retention_days).
* Audio files are unlinked BEFORE removing their DB rows; if unlinking fails with an OS
  error (other than missing file), the DB row is preserved so no silent orphan is created.
* Dependents are removed completely, never nulled. ``span_store.log_entry_id`` and
  ``entity_observations.log_entry_id`` are declared ``ON DELETE SET NULL``, so deleting
  log entries alone would only blank the link; those rows are deleted explicitly, and any
  legacy nulled-FK rows older than the cutoff are swept as well.
* ``events`` are purged by ``created_at`` date after deleting their ``event_transcript_links``;
  events still marked ``open`` are skipped.
* ``hour_summaries`` and ``pipeline_debug_log`` older than cutoff are purged completely.
* Orphaned audio files on disk older than the cutoff are swept, and empty directories are
  pruned.
* ``VACUUM`` is optional, runs outside a transaction, and takes an exclusive lock — never
  invoke it while ingest is active.

NEVER touched (the /intel surface plus application state):
    users, monitors, system_settings, chat_threads, chat_messages

Usage
-----
    python -m app.services.retention --days 30                 # dry run (default)
    python -m app.services.retention --days 30 --apply         # execute
    python -m app.services.retention --days 30 --apply --vacuum
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator, Optional

from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import SessionLocal, engine
from ..utils.audio_paths import is_saved, normalize_stored, resolve_audio_file

logger = logging.getLogger(__name__)

CHUNK = 500
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".flac"}

_purge_lock = threading.Lock()

# Tables that must survive every retention run.
PROTECTED_TABLES = (
    "users",
    "monitors",
    "system_settings",
    "chat_threads",
    "chat_messages",
)


def try_acquire_purge_lock() -> bool:
    """Attempt to acquire the process-wide purge lock without blocking."""
    return _purge_lock.acquire(blocking=False)


def release_purge_lock() -> None:
    """Release the process-wide purge lock if currently held."""
    try:
        _purge_lock.release()
    except RuntimeError:
        pass


@dataclass
class RetentionReport:
    cutoff_date: str = ""
    dry_run: bool = True
    log_entries: int = 0
    audio_files_deleted: int = 0
    audio_bytes_freed: int = 0
    audio_files_missing: int = 0
    audio_files_failed: int = 0
    orphan_files_deleted: int = 0
    orphan_bytes_freed: int = 0
    span_store: int = 0
    entity_observations: int = 0
    event_links: int = 0
    events: int = 0
    events_skipped_open: int = 0
    hour_summaries: int = 0
    pipeline_debug_logs: int = 0
    empty_dirs_removed: int = 0
    vacuumed: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def file_date(name: str, mtime: float) -> Optional[str]:
    """Best-effort YYYY-MM-DD for an audio file: from its name, else its mtime."""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})_", name)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"^\d{1,2}-\d{2}-\d{2} [AP]M (\d{2})-(\d{2})-(\d{2})", name)
    if m:
        mm, dd, yy = m.groups()
        return f"20{yy}-{mm}-{dd}"
    try:
        return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
    except (OSError, ValueError, OverflowError):
        return None


def prune_empty_dirs(root: Path) -> int:
    """Remove empty subdirectories under ``root`` bottom-up and return the count removed."""
    if not root.is_dir():
        return 0
    removed = 0
    root_resolved = root.resolve()
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False):
        current = Path(dirpath)
        if current.resolve() == root_resolved:
            continue
        try:
            current.rmdir()
            removed += 1
        except OSError as exc:
            logger.debug("kept non-empty directory %s: %s", dirpath, exc)
    return removed


def _chunks(items: Iterable[int]) -> Iterator[list[int]]:
    buf: list[int] = []
    for item in items:
        buf.append(item)
        if len(buf) >= CHUNK:
            yield buf
            buf = []
    if buf:
        yield buf


def _select_ids_in(session: Session, table: str, id_col: str, filter_col: str, ids: list[int]) -> list[int]:
    if not ids:
        return []
    stmt = text(f"SELECT {id_col} FROM {table} WHERE {filter_col} IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    return [int(r[0]) for r in session.execute(stmt, {"ids": ids}).fetchall()]


def _delete_in(session: Session, table: str, column: str, ids: list[int]) -> int:
    if not ids:
        return 0
    stmt = text(f"DELETE FROM {table} WHERE {column} IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    return session.execute(stmt, {"ids": ids}).rowcount or 0


def _count_in(session: Session, table: str, column: str, ids: list[int]) -> int:
    if not ids:
        return 0
    stmt = text(f"SELECT COUNT(*) FROM {table} WHERE {column} IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    return int(session.execute(stmt, {"ids": ids}).scalar_one())


def _scalar(session: Session, sql: str, params: dict) -> int:
    return int(session.execute(text(sql), params).scalar_one())


def delete_log_entry_dependents(
    session: Session,
    log_ids: list[int],
    *,
    dry_run: bool = False,
) -> tuple[int, int, int]:
    """Count or hard-delete all dependents of ``log_ids`` (never nulling FKs).

    Returns ``(entity_observations_count, event_links_count, span_store_count)``.
    """
    unique_ids = list(dict.fromkeys(int(i) for i in log_ids if i is not None))
    if not unique_ids:
        return 0, 0, 0

    obs_total = 0
    links_total = 0
    spans_total = 0

    for chunk in _chunks(unique_ids):
        span_ids = _select_ids_in(session, "span_store", "id", "log_entry_id", chunk)

        if dry_run:
            if span_ids:
                stmt = text(
                    "SELECT COUNT(*) FROM entity_observations "
                    "WHERE log_entry_id IN :lids OR span_store_id IN :sids"
                ).bindparams(
                    bindparam("lids", expanding=True),
                    bindparam("sids", expanding=True),
                )
                obs_total += int(
                    session.execute(stmt, {"lids": chunk, "sids": span_ids}).scalar_one()
                )
            else:
                obs_total += _count_in(session, "entity_observations", "log_entry_id", chunk)

            links_total += _count_in(session, "event_transcript_links", "log_entry_id", chunk)
            spans_total += len(span_ids)
        else:
            if span_ids:
                stmt = text(
                    "DELETE FROM entity_observations "
                    "WHERE log_entry_id IN :lids OR span_store_id IN :sids"
                ).bindparams(
                    bindparam("lids", expanding=True),
                    bindparam("sids", expanding=True),
                )
                obs_total += session.execute(stmt, {"lids": chunk, "sids": span_ids}).rowcount or 0
            else:
                obs_total += _delete_in(session, "entity_observations", "log_entry_id", chunk)

            links_total += _delete_in(session, "event_transcript_links", "log_entry_id", chunk)
            spans_total += _delete_in(session, "span_store", "log_entry_id", chunk)
            has_reprocess_table = bool(
                session.execute(
                    text(
                        "SELECT 1 FROM sqlite_master "
                        "WHERE type='table' AND name='reprocess_jobs' LIMIT 1"
                    )
                ).scalar()
            )
            if has_reprocess_table:
                _delete_in(session, "reprocess_jobs", "log_entry_id", chunk)

    return obs_total, links_total, spans_total


def run_retention(
    days: int,
    *,
    dry_run: bool = True,
    vacuum: bool = False,
    sweep_orphans: bool = True,
    session: Optional[Session] = None,
    output_dir: Optional[str] = None,
) -> RetentionReport:
    """Purge transmissions and derived records older than ``days``. ``dry_run`` performs no writes."""
    if days <= 0:
        raise ValueError("days must be > 0")

    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    report = RetentionReport(cutoff_date=cutoff, dry_run=dry_run)

    settings = get_settings()
    out_dir = Path(output_dir or settings.output_dir)
    own_session = session is None
    db = session or SessionLocal()

    logger.info(
        "retention start cutoff=%s dry_run=%s audio_dir=%s", cutoff, dry_run, out_dir
    )

    try:
        # ---- phase 1: unlink audio files first so failed unlinks never orphan files ----
        deletable_ids: list[int] = []
        last = 0
        while True:
            rows = db.execute(
                text(
                    "SELECT id, audio_path FROM log_entries "
                    "WHERE log_date < :cutoff AND id > :last ORDER BY id LIMIT :n"
                ),
                {"cutoff": cutoff, "last": last, "n": CHUNK},
            ).fetchall()
            if not rows:
                break
            for row_id, audio_path in rows:
                if not is_saved(audio_path):
                    deletable_ids.append(int(row_id))
                    continue

                target = resolve_audio_file(audio_path, out_dir)
                if target is None:
                    report.audio_files_missing += 1
                    deletable_ids.append(int(row_id))
                    continue

                try:
                    size = target.stat().st_size
                except OSError as exc:
                    logger.warning("cannot stat %s: %s", target, exc)
                    size = 0

                if dry_run:
                    report.audio_files_deleted += 1
                    report.audio_bytes_freed += size
                    deletable_ids.append(int(row_id))
                    continue

                try:
                    target.unlink()
                    report.audio_files_deleted += 1
                    report.audio_bytes_freed += size
                    deletable_ids.append(int(row_id))
                except FileNotFoundError:
                    report.audio_files_missing += 1
                    deletable_ids.append(int(row_id))
                except OSError as exc:
                    report.audio_files_failed += 1
                    logger.warning(
                        "could not remove %s (keeping log_entry_id=%s): %s",
                        target,
                        row_id,
                        exc,
                    )
            last = rows[-1][0]

        report.log_entries = len(deletable_ids)
        logger.info(
            "audio: removed=%d (%.1f MB) missing=%d failed=%d deletable_logs=%d",
            report.audio_files_deleted,
            report.audio_bytes_freed / 1e6,
            report.audio_files_missing,
            report.audio_files_failed,
            report.log_entries,
        )

        # ---- phase 2: delete dependents + log_entries + legacy nulled-FK sweep ----
        deletable_set = set(deletable_ids)
        if dry_run:
            obs_c, link_c, span_c = delete_log_entry_dependents(
                db, deletable_ids, dry_run=True
            )
            report.entity_observations += obs_c
            report.event_links += link_c
            report.span_store += span_c
        else:
            for chunk in _chunks(deletable_ids):
                obs_c, link_c, span_c = delete_log_entry_dependents(
                    db, chunk, dry_run=False
                )
                report.entity_observations += obs_c
                report.event_links += link_c
                report.span_store += span_c
                _delete_in(db, "log_entries", "id", chunk)
                db.commit()

        # Sweep legacy/orphaned rows whose log_entry_id FK was previously nulled
        orphan_span_ids = [
            int(r[0])
            for r in db.execute(
                text(
                    "SELECT id FROM span_store "
                    "WHERE log_entry_id IS NULL AND substr(created_at, 1, 10) < :cutoff"
                ),
                {"cutoff": cutoff},
            ).fetchall()
        ]
        for s_chunk in _chunks(orphan_span_ids):
            if dry_run:
                report.entity_observations += _count_in(
                    db, "entity_observations", "span_store_id", s_chunk
                )
                report.span_store += len(s_chunk)
            else:
                report.entity_observations += _delete_in(
                    db, "entity_observations", "span_store_id", s_chunk
                )
                report.span_store += _delete_in(db, "span_store", "id", s_chunk)

        if dry_run:
            report.entity_observations += _scalar(
                db,
                "SELECT COUNT(*) FROM entity_observations "
                "WHERE log_entry_id IS NULL AND substr(ts, 1, 10) < :cutoff",
                {"cutoff": cutoff},
            )
        else:
            report.entity_observations += (
                db.execute(
                    text(
                        "DELETE FROM entity_observations "
                        "WHERE log_entry_id IS NULL AND substr(ts, 1, 10) < :cutoff"
                    ),
                    {"cutoff": cutoff},
                ).rowcount
                or 0
            )
            db.commit()

        logger.info(
            "dependents: entity_observations=%d event_transcript_links=%d span_store=%d",
            report.entity_observations,
            report.event_links,
            report.span_store,
        )

        # ---- phase 3: events (by created_at; never while still open) ----
        report.events_skipped_open = _scalar(
            db,
            "SELECT COUNT(*) FROM events "
            "WHERE substr(created_at, 1, 10) < :cutoff AND status = 'open'",
            {"cutoff": cutoff},
        )
        expired_event_ids = [
            int(r[0])
            for r in db.execute(
                text(
                    "SELECT id FROM events "
                    "WHERE substr(created_at, 1, 10) < :cutoff "
                    "AND (status IS NULL OR status != 'open')"
                ),
                {"cutoff": cutoff},
            ).fetchall()
        ]
        for e_chunk in _chunks(expired_event_ids):
            if dry_run:
                # Exclude links already counted in Phase 2 for deletable_ids so dry-run doesn't double-count
                if deletable_ids:
                    stmt = text(
                        "SELECT COUNT(*) FROM event_transcript_links "
                        "WHERE event_id IN :eids AND (log_entry_id IS NULL OR log_entry_id NOT IN :lids)"
                    ).bindparams(
                        bindparam("eids", expanding=True),
                        bindparam("lids", expanding=True),
                    )
                    # Note: _chunks on deletable_ids isn't needed for SQLite unless >999; check safely via Python set if large
                    if len(deletable_ids) <= CHUNK:
                        report.event_links += int(
                            db.execute(stmt, {"eids": e_chunk, "lids": deletable_ids}).scalar_one()
                        )
                    else:
                        rows_lids = db.execute(
                            text(
                                "SELECT log_entry_id FROM event_transcript_links WHERE event_id IN :eids"
                            ).bindparams(bindparam("eids", expanding=True)),
                            {"eids": e_chunk},
                        ).fetchall()
                        report.event_links += sum(
                            1 for (lid,) in rows_lids if lid is None or int(lid) not in deletable_set
                        )
                else:
                    report.event_links += _count_in(
                        db, "event_transcript_links", "event_id", e_chunk
                    )
                report.events += len(e_chunk)
            else:
                report.event_links += _delete_in(
                    db, "event_transcript_links", "event_id", e_chunk
                )
                report.events += _delete_in(db, "events", "id", e_chunk)
                db.commit()
        logger.info(
            "events: purged=%d skipped_open=%d", report.events, report.events_skipped_open
        )

        # ---- phase 4: hour summaries ----
        report.hour_summaries = _scalar(
            db,
            "SELECT COUNT(*) FROM hour_summaries WHERE summary_date < :cutoff",
            {"cutoff": cutoff},
        )
        if not dry_run and report.hour_summaries:
            db.execute(
                text("DELETE FROM hour_summaries WHERE summary_date < :cutoff"),
                {"cutoff": cutoff},
            )
            db.commit()
        logger.info("hour_summaries: purged=%d", report.hour_summaries)

        # ---- phase 5: pipeline_debug_log ----
        report.pipeline_debug_logs = _scalar(
            db,
            "SELECT COUNT(*) FROM pipeline_debug_log WHERE substr(created_at, 1, 10) < :cutoff",
            {"cutoff": cutoff},
        )
        if not dry_run and report.pipeline_debug_logs:
            db.execute(
                text("DELETE FROM pipeline_debug_log WHERE substr(created_at, 1, 10) < :cutoff"),
                {"cutoff": cutoff},
            )
            db.commit()
        logger.info("pipeline_debug_log: purged=%d", report.pipeline_debug_logs)

        # ---- phase 6: orphaned audio (on disk, no live row) + empty dirs ----
        if sweep_orphans and out_dir.is_dir():
            skip_ids = deletable_set if dry_run else set()
            known_rel: set[str] = set()
            known_names: set[str] = set()
            for row_id, audio_path in db.execute(text("SELECT id, audio_path FROM log_entries")):
                if int(row_id) in skip_ids or not is_saved(audio_path):
                    continue
                norm = normalize_stored(audio_path)
                if norm:
                    known_rel.add(norm)
                    known_names.add(Path(norm).name)

            for dirpath, _dirnames, filenames in os.walk(out_dir):
                for name in filenames:
                    if Path(name).suffix.lower() not in AUDIO_SUFFIXES:
                        continue
                    entry = Path(dirpath) / name
                    try:
                        rel_posix = entry.relative_to(out_dir).as_posix()
                    except ValueError:
                        rel_posix = name
                    if rel_posix in known_rel or name in known_names:
                        continue
                    try:
                        st = entry.stat()
                    except OSError as exc:
                        logger.warning("cannot stat %s: %s", entry, exc)
                        continue
                    fdate = file_date(name, st.st_mtime)
                    if not fdate or fdate >= cutoff:
                        continue
                    if dry_run:
                        report.orphan_files_deleted += 1
                        report.orphan_bytes_freed += st.st_size
                        continue
                    try:
                        entry.unlink()
                        report.orphan_files_deleted += 1
                        report.orphan_bytes_freed += st.st_size
                    except OSError as exc:
                        logger.warning("could not remove orphan %s: %s", entry, exc)

            if not dry_run:
                report.empty_dirs_removed = prune_empty_dirs(out_dir)

            logger.info(
                "orphans: removed=%d (%.1f MB) empty_dirs=%d",
                report.orphan_files_deleted,
                report.orphan_bytes_freed / 1e6,
                report.empty_dirs_removed,
            )

        # ---- phase 7: reclaim (exclusive lock; never while ingest is busy) ----
        if vacuum and not dry_run:
            target_engine = db.get_bind() or engine
            if own_session:
                db.close()
                db = None
            else:
                db.commit()
            try:
                with target_engine.connect() as conn:
                    conn = conn.execution_options(isolation_level="AUTOCOMMIT")
                    conn.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
                    conn.execute(text("VACUUM"))
                report.vacuumed = True
                logger.info("vacuum: complete")
            except SQLAlchemyError as exc:
                logger.error("vacuum failed", exc_info=exc)
                report.vacuumed = False

    finally:
        if own_session and db is not None:
            try:
                db.commit()
            except SQLAlchemyError as exc:
                logger.error("final commit failed", exc_info=exc)
                db.rollback()
            db.close()

    logger.info("retention done: %s", report.as_dict())
    return report


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ScanScribe data retention purge")
    parser.add_argument("--days", type=int, required=True, help="retention window in days")
    parser.add_argument(
        "--apply", action="store_true", help="actually delete (default is a dry run)"
    )
    parser.add_argument("--vacuum", action="store_true", help="VACUUM + truncate WAL afterwards")
    parser.add_argument(
        "--no-orphan-sweep", action="store_true", help="skip deleting orphaned audio files"
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s"
    )

    report = run_retention(
        args.days,
        dry_run=not args.apply,
        vacuum=args.vacuum,
        sweep_orphans=not args.no_orphan_sweep,
    )

    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
        return 0

    verb = "WOULD DELETE" if report.dry_run else "DELETED"
    print(f"\ncutoff {report.cutoff_date}  ({'DRY RUN' if report.dry_run else 'APPLIED'})")
    print(f"  transmissions          {verb}: {report.log_entries:,}")
    print(
        f"  audio files            {verb}: {report.audio_files_deleted:,} "
        f"({report.audio_bytes_freed / 1e6:,.1f} MB)"
    )
    print(f"  audio already gone          : {report.audio_files_missing:,}")
    print(f"  audio failed                : {report.audio_files_failed:,}")
    print(
        f"  orphan files           {verb}: {report.orphan_files_deleted:,} "
        f"({report.orphan_bytes_freed / 1e6:,.1f} MB)"
    )
    print(f"  empty dirs removed          : {report.empty_dirs_removed:,}")
    print(f"  span_store             {verb}: {report.span_store:,}")
    print(f"  entity_observations    {verb}: {report.entity_observations:,}")
    print(f"  event_transcript_links {verb}: {report.event_links:,}")
    print(
        f"  events                 {verb}: {report.events:,} "
        f"(skipped open: {report.events_skipped_open:,})"
    )
    print(f"  hour_summaries         {verb}: {report.hour_summaries:,}")
    print(f"  pipeline_debug_log     {verb}: {report.pipeline_debug_logs:,}")
    print(f"  vacuum                      : {'done' if report.vacuumed else 'not run'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
