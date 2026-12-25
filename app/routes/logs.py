"""Logs routes."""
import logging
import re
import zipfile
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import io
import csv

from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from ..config import get_settings
from ..database import get_logs_db, utcnow
from ..models.user import User
from ..models.event import SpanStore
from ..models.log_entry import LogEntry
from ..models.reprocess_job import ReprocessJob
from ..services.metadata_engine import (
    extract_log_export_values,
    get_export_csv_field_items,
    get_metadata_config,
    serialize_log_radio_metadata,
)
from ..services.queue_processor import get_processor
from ..services.redaction_service import redact_ssn
from ..services.retention import delete_log_entry_dependents
from ..utils.audio_paths import NOT_SAVED, is_saved, resolve_audio_file
from .auth import get_current_active_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/logs", tags=["logs"])


def _apply_talkgroup_filter(query, talkgroups: Optional[List[str]]):
    """Apply multi-talkgroup SQLAlchemy filter, mapping 'N/A' to null/empty/N/A."""
    cleaned = [tg.strip() for tg in (talkgroups or []) if tg and tg.strip()]
    if not cleaned:
        return query
    has_na = "N/A" in cleaned
    others = [tg for tg in cleaned if tg != "N/A"]
    na_expr = or_(
        LogEntry.talkgroup.is_(None),
        LogEntry.talkgroup == "",
        LogEntry.talkgroup == "N/A",
    )
    if has_na and others:
        return query.filter(or_(LogEntry.talkgroup.in_(others), na_expr))
    if has_na:
        return query.filter(na_expr)
    if len(others) == 1:
        return query.filter(LogEntry.talkgroup == others[0])
    return query.filter(LogEntry.talkgroup.in_(others))


def _split_csv_entities(raw: Optional[str]) -> List[str]:
    return [part.strip() for part in (raw or "").split(",") if part and part.strip()]


def _serialize_log_classification(span: Optional[SpanStore]) -> Optional[dict]:
    """Serialize compact SpanStore ModernBERT classification + NER entities for a LogEntry."""
    if span is None:
        return None
    raw_groups = (
        ("EVT_TYPE", span.evt_type),
        ("UNIT", span.units),
        ("ADDRESS", span.addresses),
        ("LOC", span.locations),
        ("STATUS", span.status),
        ("TIME", span.time_mentions),
    )
    entities = {lbl: parts for lbl, raw in raw_groups if (parts := _split_csv_entities(raw))}
    return {
        "span_id": span.id,
        "seq_label": span.seq_label,
        "seq_score": span.seq_score,
        "suppressed_by_noise": bool(span.suppressed_by_noise),
        "entities": entities,
    }


def _apply_radio_and_system_filters(
    query,
    *,
    radio_id: Optional[str] = None,
    system_name: Optional[str] = None,
):
    """Apply optional radio_id/radio_alias and system_name filters to LogEntry queries."""
    if radio_id and radio_id.strip():
        pat = f"%{radio_id.strip()}%"
        query = query.filter(
            or_(LogEntry.radio_id.ilike(pat), LogEntry.radio_alias.ilike(pat))
        )
    if system_name and system_name.strip():
        query = query.filter(LogEntry.system_name.ilike(f"%{system_name.strip()}%"))
    return query


def _apply_log_sort(query, sort_by: str, sort_order: Optional[str]):
    """Apply deterministic sorting to LogEntry queries while preserving timestamp index usage."""
    norm_by = (sort_by or "timestamp_desc").strip()
    norm_order = sort_order.lower() if sort_order else None

    if norm_by == "timestamp_desc" or (norm_by == "timestamp" and norm_order != "asc"):
        return query.order_by(LogEntry.timestamp.desc())
    if norm_by == "timestamp_asc" or (norm_by == "timestamp" and norm_order == "asc"):
        return query.order_by(LogEntry.timestamp.asc())

    sort_map = {
        "talkgroup": (LogEntry.talkgroup, "asc"),
        "filename": (LogEntry.filename, "asc"),
        "transcript": (LogEntry.transcript, "asc"),
        "reviewed_transcript": (
            func.coalesce(func.nullif(LogEntry.corrected_transcript, ""), LogEntry.transcript),
            "asc",
        ),
        "duration": (LogEntry.duration, "desc"),
        "file_size": (LogEntry.file_size, "desc"),
        "confidence": (LogEntry.confidence, "desc"),
    }
    entry = sort_map.get(norm_by)
    if entry is None:
        return query.order_by(LogEntry.timestamp.desc())

    col, default_dir = entry
    direction = norm_order or default_dir
    if direction == "asc":
        return query.order_by(col.asc().nullslast(), LogEntry.id.asc())
    return query.order_by(col.desc().nullslast(), LogEntry.id.desc())


@router.get("")
async def get_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    search: Optional[str] = None,
    talkgroup: Optional[List[str]] = Query(None),
    radio_id: Optional[str] = None,
    system_name: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    is_reviewed: Optional[bool] = None,
    sort_by: str = Query("timestamp_desc"),
    sort_order: Optional[str] = Query(None, pattern="^(asc|desc)$"),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Get transcription logs with pagination and filtering."""
    # Build query (exclude soft-deleted entries with IS NOT 1 to preserve idx_timestamp)
    query = db.query(LogEntry).filter(LogEntry.is_deleted.is_not(True))
    
    # Apply search filter
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                LogEntry.transcript.like(search_pattern),
                LogEntry.filename.like(search_pattern),
                LogEntry.talkgroup.like(search_pattern)
            )
        )
    query = _apply_talkgroup_filter(query, talkgroup)
    query = _apply_radio_and_system_filters(query, radio_id=radio_id, system_name=system_name)
    # Apply date filters
    if date_from:
        query = query.filter(LogEntry.log_date >= date_from.isoformat())
    if date_to:
        query = query.filter(LogEntry.log_date <= date_to.isoformat())
    if is_reviewed is not None:
        query = query.filter(LogEntry.is_reviewed == is_reviewed)

    
    # Apply sorting
    query = _apply_log_sort(query, sort_by, sort_order)
    
    # Get total count
    total = query.count()
    
    # Apply pagination
    offset = (page - 1) * page_size
    logs = query.offset(offset).limit(page_size).all()
    meta_cfg = get_metadata_config(db)

    # Batch-fetch latest SpanStore classification per visible log_entry_id
    span_by_log: dict[int, SpanStore] = {}
    page_log_ids = [log.id for log in logs]
    if page_log_ids:
        for sp in (
            db.query(SpanStore)
            .filter(SpanStore.log_entry_id.in_(page_log_ids))
            .order_by(SpanStore.id.desc())
            .all()
        ):
            if sp.log_entry_id is not None and sp.log_entry_id not in span_by_log:
                span_by_log[sp.log_entry_id] = sp

    # Format results
    logs_data = []
    for log in logs:
        logs_data.append({
            "id": log.id,
            "timestamp": log.timestamp,
            "filename": log.filename,
            "talkgroup": log.talkgroup,
            "transcript": log.transcript,
            "duration": log.duration,
            "file_size": log.file_size,
            "confidence": log.confidence,
            "audio_path": log.audio_path,
            "log_date": log.log_date,
            "is_reviewed": log.is_reviewed,
            "corrected_transcript": log.corrected_transcript,
            "created_at": log.created_at.isoformat() if log.created_at else None,
            "classification": _serialize_log_classification(span_by_log.get(log.id)),
            **serialize_log_radio_metadata(log, ui_only=True, cfg=meta_cfg),
        })
    
    return {
        "logs": logs_data,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size
    }


@router.get("/active-dates")
async def get_active_dates(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Get all dates that have log entries."""
    # Query distinct log_date values
    results = db.query(LogEntry.log_date).distinct().filter(LogEntry.log_date.isnot(None)).all()
    
    dates = [row[0] for row in results if row[0]]
    
    return {"dates": sorted(dates)}


@router.get("/talkgroups")
async def get_talkgroups(
    today: bool = Query(False, description="If true, only talkgroups that appear in today's log entries"),
    date_from: Optional[date] = Query(None, description="Only talkgroups present on or after this YYYY-MM-DD log_date"),
    date_to: Optional[date] = Query(None, description="Only talkgroups present on or before this YYYY-MM-DD log_date"),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Get distinct talkgroups from non-deleted log entries (scoped to date_from/date_to or today=1)."""
    query = (
        db.query(LogEntry.talkgroup)
        .distinct()
        .filter(
            LogEntry.is_deleted.is_not(True),
            LogEntry.talkgroup.isnot(None),
        )
    )
    if date_from or date_to:
        if date_from:
            query = query.filter(LogEntry.log_date >= date_from.isoformat())
        if date_to:
            query = query.filter(LogEntry.log_date <= date_to.isoformat())
    elif today:
        today_str = date.today().isoformat()
        query = query.filter(LogEntry.log_date == today_str)
    rows = query.order_by(LogEntry.talkgroup).all()
    talkgroups = [r[0] if r[0] and str(r[0]).strip() else "N/A" for r in rows]
    # Dedupe and sort (N/A at end)
    seen = set()
    out = []
    for tg in talkgroups:
        if tg not in seen:
            seen.add(tg)
            out.append(tg)
    out.sort(key=lambda x: (x == "N/A", x))
    return {"talkgroups": out}


@router.get("/export")
async def export_logs_csv(
    search: Optional[str] = None,
    talkgroup: Optional[List[str]] = Query(None),
    radio_id: Optional[str] = None,
    system_name: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    is_reviewed: Optional[bool] = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Export logs as CSV."""
    # Build query (exclude soft-deleted entries with IS NOT 1)
    query = db.query(LogEntry).filter(LogEntry.is_deleted.is_not(True))
    
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(
            or_(
                LogEntry.transcript.like(search_pattern),
                LogEntry.filename.like(search_pattern),
                LogEntry.talkgroup.like(search_pattern)
            )
        )
    query = _apply_talkgroup_filter(query, talkgroup)
    query = _apply_radio_and_system_filters(query, radio_id=radio_id, system_name=system_name)
    
    if date_from:
        query = query.filter(LogEntry.log_date >= date_from.isoformat())
    if date_to:
        query = query.filter(LogEntry.log_date <= date_to.isoformat())
    if is_reviewed is not None:
        query = query.filter(LogEntry.is_reviewed == is_reviewed)
    
    query = query.order_by(LogEntry.timestamp.desc())
    logs = query.all()
    export_fields = get_export_csv_field_items(get_metadata_config(db))
    
    # Create CSV in memory
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Write header (keep legacy leading 7 columns in exact order)
    writer.writerow(
        ['Timestamp', 'Filename', 'Talkgroup', 'Transcript', 'Duration', 'File Size', 'Log Date']
        + [f.key for f in export_fields]
    )
    
    # Write data
    for log in logs:
        writer.writerow(
            [
                log.timestamp,
                log.filename,
                log.talkgroup,
                log.transcript,
                log.duration,
                log.file_size,
                log.log_date,
            ]
            + extract_log_export_values(log, export_fields)
        )
    
    # Create response
    csv_bytes = output.getvalue().encode("utf-8")
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=scanscribe_logs.csv",
            "Content-Length": str(len(csv_bytes)),
            "X-Export-Count": str(len(logs)),
        },
    )


@router.delete("/reviewed")
async def clear_reviewed_dataset(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Unreview all logs in the fine-tuning dataset (sets is_reviewed = False)."""
    updated_count = db.query(LogEntry).filter(LogEntry.is_reviewed == True).update(
        {LogEntry.is_reviewed: False},
        synchronize_session=False
    )
    db.commit()
    return {"success": True, "count": updated_count, "message": f"Cleared {updated_count} spans from dataset"}


class ReprocessLogsRequest(BaseModel):
    ids: List[int] = Field(..., min_length=1, max_length=500)
    refresh_ner: bool = True
    skip_reviewed: bool = True


class ReprocessEnqueueResponse(BaseModel):
    queued: int
    queued_ids: List[int]
    already_queued: int
    skipped_no_audio: int
    skipped_reviewed: int
    skipped_missing: int


class ReprocessJobSummary(BaseModel):
    id: int
    log_entry_id: int
    filename: Optional[str] = None
    talkgroup: Optional[str] = None
    status: str
    refresh_ner: bool
    error: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class ReprocessStatusResponse(BaseModel):
    queued: int
    running: int
    completed_recent: int
    failed_recent: int
    live_queue_count: int
    processor_running: bool
    processor_paused: bool
    active_job: Optional[ReprocessJobSummary] = None
    queued_log_ids: List[int]
    recent_failures: List[ReprocessJobSummary]


class ReprocessCancelRequest(BaseModel):
    log_ids: Optional[List[int]] = None


def _serialize_reprocess_job(job: ReprocessJob, log: Optional[LogEntry]) -> ReprocessJobSummary:
    return ReprocessJobSummary(
        id=int(job.id),
        log_entry_id=int(job.log_entry_id),
        filename=(log.filename if log else None),
        talkgroup=(log.talkgroup if log else None),
        status=str(job.status),
        refresh_ner=bool(job.refresh_ner),
        error=job.error,
        created_at=(job.created_at.isoformat() if job.created_at else None),
        started_at=(job.started_at.isoformat() if job.started_at else None),
        completed_at=(job.completed_at.isoformat() if job.completed_at else None),
    )


@router.post("/reprocess", response_model=ReprocessEnqueueResponse)
async def enqueue_reprocess_logs(
    request: ReprocessLogsRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db),
):
    """Queue archived log entries for idle-priority Whisper reprocessing. Admin only."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    unique_ids = list(dict.fromkeys(int(i) for i in request.ids if i is not None))
    output_dir = Path(get_settings().output_dir)

    logs_by_id = {
        int(row.id): row
        for row in db.query(LogEntry)
        .filter(LogEntry.id.in_(unique_ids), LogEntry.is_deleted.is_not(True))
        .all()
    }
    active_log_ids = {
        int(row[0])
        for row in db.query(ReprocessJob.log_entry_id)
        .filter(
            ReprocessJob.log_entry_id.in_(unique_ids),
            ReprocessJob.status.in_(["queued", "running"]),
        )
        .all()
    }

    queued_ids: List[int] = []
    already_queued = 0
    skipped_no_audio = 0
    skipped_reviewed = 0
    skipped_missing = 0

    for log_id in unique_ids:
        log = logs_by_id.get(log_id)
        if not log:
            skipped_missing += 1
            continue
        if log_id in active_log_ids:
            already_queued += 1
            continue
        if request.skip_reviewed and bool(log.is_reviewed):
            skipped_reviewed += 1
            continue
        if not is_saved(log.audio_path):
            skipped_no_audio += 1
            continue
        resolved = resolve_audio_file(log.audio_path, output_dir)
        if not resolved or not resolved.is_file():
            skipped_no_audio += 1
            continue

        db.add(
            ReprocessJob(
                log_entry_id=log_id,
                status="queued",
                refresh_ner=bool(request.refresh_ner),
                requested_by=current_user.username,
            )
        )
        queued_ids.append(log_id)
        active_log_ids.add(log_id)

    if queued_ids:
        db.commit()

    return ReprocessEnqueueResponse(
        queued=len(queued_ids),
        queued_ids=queued_ids,
        already_queued=already_queued,
        skipped_no_audio=skipped_no_audio,
        skipped_reviewed=skipped_reviewed,
        skipped_missing=skipped_missing,
    )


@router.get("/reprocess/status", response_model=ReprocessStatusResponse)
async def get_reprocess_status(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db),
):
    """Return idle-priority reprocessing queue status and active/recent jobs."""
    recent_cutoff = datetime.now(timezone.utc) - timedelta(minutes=10)

    queued_rows = (
        db.query(ReprocessJob.log_entry_id, ReprocessJob.status)
        .filter(ReprocessJob.status.in_(["queued", "running"]))
        .all()
    )
    queued_count = sum(1 for _, st in queued_rows if st == "queued")
    running_count = sum(1 for _, st in queued_rows if st == "running")
    queued_log_ids = list(dict.fromkeys(int(lid) for lid, _ in queued_rows))

    completed_recent = (
        db.query(func.count(ReprocessJob.id))
        .filter(
            ReprocessJob.status == "completed",
            ReprocessJob.completed_at.is_not(None),
            ReprocessJob.completed_at >= recent_cutoff,
        )
        .scalar()
        or 0
    )
    failed_recent = (
        db.query(func.count(ReprocessJob.id))
        .filter(
            ReprocessJob.status == "failed",
            ReprocessJob.completed_at.is_not(None),
            ReprocessJob.completed_at >= recent_cutoff,
        )
        .scalar()
        or 0
    )

    active_row = (
        db.query(ReprocessJob)
        .filter(ReprocessJob.status == "running")
        .order_by(ReprocessJob.started_at.asc(), ReprocessJob.id.asc())
        .first()
    )
    failure_rows = (
        db.query(ReprocessJob)
        .filter(
            ReprocessJob.status == "failed",
            ReprocessJob.completed_at.is_not(None),
            ReprocessJob.completed_at >= recent_cutoff,
        )
        .order_by(ReprocessJob.completed_at.desc(), ReprocessJob.id.desc())
        .limit(5)
        .all()
    )

    lookup_ids = {int(j.log_entry_id) for j in failure_rows}
    if active_row is not None:
        lookup_ids.add(int(active_row.log_entry_id))
    logs_map = (
        {
            int(row.id): row
            for row in db.query(LogEntry).filter(LogEntry.id.in_(list(lookup_ids))).all()
        }
        if lookup_ids
        else {}
    )

    processor = get_processor()
    live_queue_count = 0
    try:
        live_queue_count = int(processor.get_queue_count())
    except OSError:
        live_queue_count = 0

    return ReprocessStatusResponse(
        queued=queued_count,
        running=running_count,
        completed_recent=int(completed_recent),
        failed_recent=int(failed_recent),
        live_queue_count=live_queue_count,
        processor_running=bool(getattr(processor, "running", False)),
        processor_paused=bool(getattr(processor, "paused", False)),
        active_job=(
            _serialize_reprocess_job(active_row, logs_map.get(int(active_row.log_entry_id)))
            if active_row is not None
            else None
        ),
        queued_log_ids=queued_log_ids,
        recent_failures=[
            _serialize_reprocess_job(j, logs_map.get(int(j.log_entry_id))) for j in failure_rows
        ],
    )


@router.post("/reprocess/cancel")
async def cancel_reprocess_jobs(
    request: Optional[ReprocessCancelRequest] = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db),
):
    """Cancel queued reprocessing jobs (all queued if log_ids omitted). Admin only."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    query = db.query(ReprocessJob).filter(ReprocessJob.status == "queued")
    if request and request.log_ids:
        query = query.filter(ReprocessJob.log_entry_id.in_(list(dict.fromkeys(request.log_ids))))
    cancelled = query.update(
        {ReprocessJob.status: "cancelled", ReprocessJob.completed_at: utcnow()},
        synchronize_session=False,
    )
    db.commit()
    return {"cancelled": int(cancelled or 0)}


@router.delete("/{log_id}")
async def delete_log(
    log_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Delete a single log entry. Requires admin privileges."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    log = db.query(LogEntry).filter(LogEntry.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Log entry not found")
    
    # Delete associated audio file first so unlink failure never orphans a file on disk
    if is_saved(log.audio_path):
        settings = get_settings()
        audio_file = resolve_audio_file(log.audio_path, Path(settings.output_dir))
        if audio_file:
            try:
                audio_file.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                logger.warning("could not delete audio %s: %s", audio_file, exc)
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to delete associated audio file: {exc}",
                )

    delete_log_entry_dependents(db, [log.id])
    db.delete(log)
    db.commit()

    return {"success": True, "message": "Entry deleted"}


class BulkDeleteRequest(BaseModel):
    ids: List[int]


@router.post("/bulk-delete")
async def bulk_delete_logs(
    request: BulkDeleteRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Delete multiple log entries. Requires admin privileges."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    if not request.ids:
        raise HTTPException(status_code=400, detail="No IDs provided")
    
    settings = get_settings()
    output_dir = Path(settings.output_dir)
    unique_ids = list(dict.fromkeys(request.ids))
    deletable_logs: List[LogEntry] = []
    deletable_ids: List[int] = []
    skipped_count = 0

    for log_id in unique_ids:
        log = db.query(LogEntry).filter(LogEntry.id == log_id).first()
        if not log:
            continue
        if is_saved(log.audio_path):
            audio_file = resolve_audio_file(log.audio_path, output_dir)
            if audio_file:
                try:
                    audio_file.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    logger.warning(
                        "could not delete audio %s (skipping log_id=%s): %s",
                        audio_file,
                        log.id,
                        exc,
                    )
                    skipped_count += 1
                    continue
        deletable_logs.append(log)
        deletable_ids.append(int(log.id))

    delete_log_entry_dependents(db, deletable_ids)
    for log in deletable_logs:
        db.delete(log)

    db.commit()

    return {"success": True, "deleted": len(deletable_logs), "skipped": skipped_count}


class BulkDownloadRequest(BaseModel):
    ids: List[int] = Field(..., min_length=1, max_length=1000)


def _safe_zip_name(name: str, max_len: int = 100) -> str:
    """Sanitize a filename for use inside a zip (no path separators, safe chars)."""
    base = Path(name).name if name else "file"
    stem = Path(base).stem or base
    safe = re.sub(r"[^\w\-.]", "_", stem)[:max_len]
    return safe.strip("_") or "file"


@router.post("/bulk-download")
def bulk_download_logs(
    request: BulkDownloadRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db),
):
    """Download selected log entries as a ZIP containing audio/ files and metadata.csv."""
    unique_ids = list(dict.fromkeys(request.ids))
    if not unique_ids:
        raise HTTPException(status_code=400, detail="No IDs provided")

    logs = (
        db.query(LogEntry)
        .filter(LogEntry.id.in_(unique_ids), LogEntry.is_deleted.is_not(True))
        .order_by(LogEntry.timestamp.asc())
        .all()
    )
    if not logs:
        raise HTTPException(status_code=404, detail="No matching log entries found")

    settings = get_settings()
    output_dir = Path(settings.output_dir)
    buf = io.BytesIO()
    audio_count = 0

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    export_fields = get_export_csv_field_items(get_metadata_config(db))
    writer.writerow([
        "id",
        "timestamp",
        "log_date",
        "talkgroup",
        "filename",
        "duration_seconds",
        "file_size_bytes",
        "confidence",
        "is_reviewed",
        "transcript",
        "corrected_transcript",
        "audio_file",
        "audio_included",
    ] + [f.key for f in export_fields])

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for log in logs:
            base = _safe_zip_name(log.filename or f"log_{log.id}")
            audio_arcname = ""
            audio_included = False
            if is_saved(log.audio_path):
                audio_path = resolve_audio_file(log.audio_path, output_dir)
                if audio_path:
                    audio_arcname = f"audio/{log.id}_{base}{audio_path.suffix}"
                    zf.write(audio_path, audio_arcname)
                    audio_included = True
                    audio_count += 1

            writer.writerow([
                log.id,
                log.timestamp.isoformat() if log.timestamp else "",
                log.log_date or "",
                log.talkgroup or "",
                log.filename or "",
                log.duration if log.duration is not None else "",
                log.file_size if log.file_size is not None else "",
                log.confidence if log.confidence is not None else "",
                bool(log.is_reviewed),
                log.transcript or "",
                log.corrected_transcript or "",
                audio_arcname,
                audio_included,
            ] + extract_log_export_values(log, export_fields))

        zf.writestr("metadata.csv", csv_buf.getvalue().encode("utf-8"))

    content_length = buf.getbuffer().nbytes
    buf.seek(0)
    filename = f"scanscribe_audio_bulk_{date.today().isoformat()}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Content-Length": str(content_length),
            "X-Export-Count": str(len(logs)),
            "X-Audio-Count": str(audio_count),
        },
    )


class ExportDatasetRequest(BaseModel):
    log_ids: Optional[List[int]] = None

class LogReviewRequest(BaseModel):
    corrected_transcript: str


@router.patch("/{log_id}")
async def review_log(
    log_id: int,
    request: LogReviewRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Update corrected transcript and mark as reviewed."""
    log = db.query(LogEntry).filter(LogEntry.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Log entry not found")
    
    log.corrected_transcript = redact_ssn(request.corrected_transcript)
    log.is_reviewed = True
    
    db.commit()
    
    return {"success": True, "log_id": log.id, "is_reviewed": True, "corrected_transcript": log.corrected_transcript}



@router.patch("/{log_id}/unreview")
async def unreview_log(
    log_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Remove log from reviewed dataset."""
    log = db.query(LogEntry).filter(LogEntry.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Log entry not found")
    
    log.is_reviewed = False
    
    db.commit()
    
    return {"success": True, "log_id": log.id, "is_reviewed": False}

@router.post("/export-dataset")
def export_dataset(
    request: ExportDatasetRequest = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_logs_db)
):
    """Export a Whisper fine-tuning dataset (audio files + metadata.csv)."""
    settings = get_settings()
    output_dir = Path(settings.output_dir)

    query = db.query(LogEntry).filter(
        LogEntry.is_deleted.is_not(True),
        LogEntry.is_reviewed == True
    )
    if request and request.log_ids:
        query = query.filter(LogEntry.id.in_(request.log_ids))
    logs = query.order_by(LogEntry.timestamp.asc(), LogEntry.id.asc()).all()

    export_fields = get_export_csv_field_items(get_metadata_config(db))
    fieldnames = [
        "file_name",
        "transcription",
        "id",
        "timestamp",
        "log_date",
        "talkgroup",
        "duration_seconds",
        "confidence",
    ] + [f.key for f in export_fields]

    buf = io.BytesIO()
    used_arcnames: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        metadata: List[Dict[str, Any]] = []
        for log in logs:
            if is_saved(log.audio_path):
                audio_file = resolve_audio_file(log.audio_path, output_dir)
                if audio_file:
                    arcname = f"audio/{audio_file.name}"
                    if arcname in used_arcnames:
                        arcname = f"audio/{log.id}_{audio_file.name}"
                    used_arcnames.add(arcname)
                    zf.write(audio_file, arcname)

                    transcript = log.corrected_transcript if log.corrected_transcript is not None else log.transcript
                    row_dict: Dict[str, Any] = {
                        "file_name": arcname,
                        "transcription": transcript or "",
                        "id": log.id,
                        "timestamp": log.timestamp.isoformat() if log.timestamp else "",
                        "log_date": log.log_date or "",
                        "talkgroup": log.talkgroup or "",
                        "duration_seconds": log.duration if log.duration is not None else "",
                        "confidence": log.confidence if log.confidence is not None else "",
                    }
                    extra_vals = extract_log_export_values(log, export_fields)
                    for field_item, val in zip(export_fields, extra_vals):
                        row_dict[field_item.key] = val
                    metadata.append(row_dict)

        metadata_csv = io.StringIO()
        writer = csv.DictWriter(metadata_csv, fieldnames=fieldnames)
        writer.writeheader()
        for row in metadata:
            writer.writerow(row)

        zf.writestr("metadata.csv", metadata_csv.getvalue().encode("utf-8"))

    content_length = buf.getbuffer().nbytes
    buf.seek(0)
    filename = f"whisper_dataset_{date.today().isoformat()}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Content-Length": str(content_length),
            "X-Export-Count": str(len(metadata)),
        },
    )
