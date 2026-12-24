"""Spans and entity observations sub-router."""
import csv
import io
import re
from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ...database import get_events_db
from ...models.event import EntityObservation, Event, EventTranscriptLink, Monitor, SpanStore
from ...models.log_entry import LogEntry
from ...models.user import User
from ...schemas.event import (
    EntityCsvExportRequest,
    EntityObservationItem,
    EntityObservationListResponse,
    SpanEntityHighlight,
    SpanStoreItem,
    SpanStoreListResponse,
)
from ..auth import get_current_active_user
from .common import iso_utc

router = APIRouter()


def _apply_span_seq_filters(qry, seq_label: Optional[str], hide_noise: bool):
    """Apply ModernBERT sequence classification and noise-exclusion filters on SpanStore."""
    clean_seq = seq_label.strip().upper() if seq_label and seq_label.strip() else None
    if clean_seq == "UNCLASSIFIED":
        qry = qry.filter(SpanStore.seq_label.is_(None))
    elif clean_seq:
        qry = qry.filter(SpanStore.seq_label == clean_seq)
    if hide_noise:
        qry = qry.filter(
            or_(SpanStore.seq_label.is_(None), SpanStore.seq_label != "NOISE_OR_GARBLED"),
            SpanStore.suppressed_by_noise.is_not(True),
        )
    return qry


@router.get("/span-store", response_model=SpanStoreListResponse)
@router.get("/spans", response_model=SpanStoreListResponse)
async def list_span_store(
    monitor_id: Optional[int] = Query(None, ge=1),
    talkgroup: Optional[str] = Query(None, max_length=255),
    log_entry_id: Optional[int] = Query(None, ge=1),
    seq_label: Optional[str] = Query(None, max_length=32),
    hide_noise: bool = Query(False),
    entity_label: Optional[str] = Query(None, max_length=32),
    q: Optional[str] = Query(None, max_length=500, description="Substring search in transcript"),
    date_from: Optional[str] = Query(None, description="Start date (YYYY-MM-DD) inclusive"),
    date_to: Optional[str] = Query(None, description="End date (YYYY-MM-DD) inclusive"),
    sort_by: Optional[str] = Query(
        "id",
        pattern="^(id|created_at|talkgroup|log_entry_id|status|evt_type|seq_label|seq_score|monitor|transcript|ner_count|linked_events)$",
    ),
    sort_order: Optional[str] = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_events_db),
):
    """Browse span_store rows (ModernBERT classification + NER + transcript per ingest)."""
    qry = db.query(SpanStore)
    if monitor_id is not None:
        qry = qry.filter(SpanStore.monitor_id == monitor_id)
    if talkgroup and talkgroup.strip():
        qry = qry.filter(SpanStore.talkgroup.ilike(f"%{talkgroup.strip()}%"))
    if log_entry_id is not None:
        qry = qry.filter(SpanStore.log_entry_id == log_entry_id)
    qry = _apply_span_seq_filters(qry, seq_label, hide_noise)
    if entity_label and entity_label.strip():
        qry = qry.filter(
            SpanStore.id.in_(
                db.query(EntityObservation.span_store_id).filter(
                    EntityObservation.label == entity_label.strip().upper()
                )
            )
        )
    if date_from and date_from.strip():
        qry = qry.filter(SpanStore.created_at >= f"{date_from.strip()} 00:00:00")
    if date_to and date_to.strip():
        qry = qry.filter(SpanStore.created_at <= f"{date_to.strip()} 23:59:59.999999")
    if q and q.strip():
        qry = qry.filter(SpanStore.transcript.ilike(f"%{q.strip()}%"))
    total = qry.count()

    is_asc = (sort_order or "desc").lower() == "asc"
    sort_key = sort_by or "id"
    if sort_key == "monitor":
        qry = qry.outerjoin(Monitor, SpanStore.monitor_id == Monitor.id)
        col = func.coalesce(Monitor.name, "")
    elif sort_key == "ner_count":
        col = (
            db.query(func.count(EntityObservation.id))
            .filter(EntityObservation.span_store_id == SpanStore.id)
            .correlate(SpanStore)
            .scalar_subquery()
        )
    elif sort_key == "linked_events":
        col = (
            db.query(func.count(func.distinct(EventTranscriptLink.event_id)))
            .filter(EventTranscriptLink.log_entry_id == SpanStore.log_entry_id)
            .correlate(SpanStore)
            .scalar_subquery()
        )
    else:
        col = getattr(SpanStore, sort_key, SpanStore.id)

    if sort_key == "id":
        qry = qry.order_by(SpanStore.id.asc() if is_asc else SpanStore.id.desc())
    elif is_asc:
        qry = qry.order_by(col.asc().nullslast(), SpanStore.id.asc())
    else:
        qry = qry.order_by(col.desc().nullslast(), SpanStore.id.desc())

    rows = qry.offset(offset).limit(limit).all()
    log_ids = sorted({r.log_entry_id for r in rows if r.log_entry_id is not None})
    span_ids = [r.id for r in rows]
    attached_by_log: Dict[int, List[str]] = defaultdict(list)
    if log_ids:
        for lid, eid in (
            db.query(EventTranscriptLink.log_entry_id, Event.event_id)
            .join(Event, Event.id == EventTranscriptLink.event_id)
            .filter(EventTranscriptLink.log_entry_id.in_(log_ids))
            .all()
        ):
            if lid is not None and eid:
                attached_by_log[int(lid)].append(eid)

    obs_by_span: Dict[int, List[SpanEntityHighlight]] = defaultdict(list)
    if span_ids:
        for obs in (
            db.query(EntityObservation)
            .filter(EntityObservation.span_store_id.in_(span_ids))
            .order_by(EntityObservation.start_char.asc().nullslast(), EntityObservation.id.asc())
            .all()
        ):
            obs_by_span[obs.span_store_id].append(
                SpanEntityHighlight(
                    id=obs.id,
                    label=obs.label,
                    raw=obs.raw,
                    canonical=obs.canonical,
                    confidence=obs.confidence,
                    start_char=obs.start_char,
                    end_char=obs.end_char,
                )
            )

    radio_by_log: Dict[int, tuple] = {}
    if log_ids:
        for lid, rid, ralias, sname, tgid in (
            db.query(
                LogEntry.id,
                LogEntry.radio_id,
                LogEntry.radio_alias,
                LogEntry.system_name,
                LogEntry.tgid,
            )
            .filter(LogEntry.id.in_(log_ids))
            .all()
        ):
            radio_by_log[int(lid)] = (rid, ralias, sname, tgid)

    items: List[SpanStoreItem] = []
    for r in rows:
        lid = r.log_entry_id
        rid, ralias, sname, tgid = radio_by_log.get(lid, (None, None, None, None)) if lid else (None, None, None, None)
        items.append(
            SpanStoreItem(
                id=r.id,
                monitor_id=r.monitor_id,
                talkgroup=r.talkgroup,
                log_entry_id=lid,
                transcript=r.transcript,
                evt_type=r.evt_type,
                units=r.units,
                locations=r.locations,
                addresses=r.addresses,
                status=r.status,
                time_mentions=r.time_mentions,
                seq_label=r.seq_label,
                seq_score=r.seq_score,
                suppressed_by_noise=bool(r.suppressed_by_noise),
                radio_id=rid,
                radio_alias=ralias,
                system_name=sname,
                tgid=tgid,
                created_at=iso_utc(r.created_at, assume_utc=True),
                attached_event_ids=sorted(set(attached_by_log.get(lid, []))) if lid else [],
                observations=obs_by_span.get(r.id, []),
            )
        )
    return SpanStoreListResponse(items=items, total=total)


@router.get("/entities", response_model=EntityObservationListResponse)
async def list_entities(
    monitor_id: Optional[int] = Query(None, ge=1),
    label: Optional[str] = Query(None, max_length=32),
    talkgroup: Optional[str] = Query(None, max_length=255),
    log_entry_id: Optional[int] = Query(None, ge=1),
    span_store_id: Optional[int] = Query(None, ge=1),
    seq_label: Optional[str] = Query(None, max_length=32),
    hide_noise: bool = Query(False),
    max_confidence: Optional[float] = Query(None, ge=0.0, le=1.0),
    q: Optional[str] = Query(None, max_length=500, description="Search canonical or raw text"),
    date_from: Optional[str] = Query(None, description="Start date (YYYY-MM-DD) inclusive"),
    date_to: Optional[str] = Query(None, description="End date (YYYY-MM-DD) inclusive"),
    sort_by: Optional[str] = Query(
        "id",
        pattern="^(id|ts|label|canonical|raw|talkgroup|log_entry_id|span_store_id|confidence|monitor|seq_label|seq_score)$",
    ),
    sort_order: Optional[str] = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_events_db),
):
    """Browse entity_observations rows with filtering, sorting, and pagination."""
    qry = _apply_entity_filters(
        db.query(EntityObservation),
        labels=[label.strip().upper()] if label and label.strip() else [],
        ids=None,
        monitor_id=monitor_id,
        talkgroup=talkgroup,
        log_entry_id=log_entry_id,
        span_store_id=span_store_id,
        seq_label=seq_label,
        hide_noise=hide_noise,
        max_confidence=max_confidence,
        q=q,
        date_from=date_from,
        date_to=date_to,
        span_already_joined=False,
    )
    total = qry.count()

    is_asc = (sort_order or "desc").lower() == "asc"
    sort_key = sort_by or "id"
    if sort_key == "monitor":
        qry = qry.outerjoin(Monitor, EntityObservation.monitor_id == Monitor.id)
        col = func.coalesce(Monitor.name, "")
    elif sort_key in ("seq_label", "seq_score"):
        span_already_joined_by_filter = bool((seq_label and seq_label.strip()) or hide_noise)
        if not span_already_joined_by_filter:
            qry = qry.outerjoin(SpanStore, EntityObservation.span_store_id == SpanStore.id)
        col = getattr(SpanStore, sort_key)
    else:
        col = getattr(EntityObservation, sort_key, EntityObservation.id)

    if sort_key == "id":
        qry = qry.order_by(EntityObservation.id.asc() if is_asc else EntityObservation.id.desc())
    elif is_asc:
        qry = qry.order_by(col.asc().nullslast(), EntityObservation.id.asc())
    else:
        qry = qry.order_by(col.desc().nullslast(), EntityObservation.id.desc())

    rows = qry.offset(offset).limit(limit).all()
    span_ids = sorted({r.span_store_id for r in rows if r.span_store_id is not None})
    span_meta: Dict[int, tuple] = {}
    if span_ids:
        for sid, slbl, sscore in (
            db.query(SpanStore.id, SpanStore.seq_label, SpanStore.seq_score)
            .filter(SpanStore.id.in_(span_ids))
            .all()
        ):
            span_meta[int(sid)] = (slbl, sscore)

    items = []
    for r in rows:
        slbl, sscore = span_meta.get(r.span_store_id, (None, None))
        items.append(
            EntityObservationItem(
                id=r.id,
                span_store_id=r.span_store_id,
                monitor_id=r.monitor_id,
                talkgroup=r.talkgroup,
                log_entry_id=r.log_entry_id,
                ts=iso_utc(r.ts, assume_utc=True),
                label=r.label,
                canonical=r.canonical,
                raw=r.raw,
                confidence=r.confidence,
                start_char=r.start_char,
                end_char=r.end_char,
                seq_label=slbl,
                seq_score=sscore,
            )
        )
    return EntityObservationListResponse(items=items, total=total)


def _apply_entity_filters(
    qry,
    *,
    labels: List[str],
    ids: Optional[List[int]],
    monitor_id: Optional[int],
    talkgroup: Optional[str],
    log_entry_id: Optional[int],
    span_store_id: Optional[int],
    seq_label: Optional[str] = None,
    hide_noise: bool = False,
    max_confidence: Optional[float] = None,
    q: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    span_already_joined: bool = False,
):
    """Apply shared entity observation filters cleanly across browse and export."""
    if ids:
        qry = qry.filter(EntityObservation.id.in_(ids))
    if labels:
        qry = qry.filter(EntityObservation.label.in_(labels))
    if monitor_id is not None:
        qry = qry.filter(EntityObservation.monitor_id == monitor_id)
    if talkgroup and talkgroup.strip():
        qry = qry.filter(EntityObservation.talkgroup.ilike(f"%{talkgroup.strip()}%"))
    if log_entry_id is not None:
        qry = qry.filter(EntityObservation.log_entry_id == log_entry_id)
    if span_store_id is not None:
        qry = qry.filter(EntityObservation.span_store_id == span_store_id)
    if max_confidence is not None:
        qry = qry.filter(
            EntityObservation.confidence.isnot(None),
            EntityObservation.confidence <= float(max_confidence),
        )
    if (seq_label and seq_label.strip()) or hide_noise:
        if not span_already_joined:
            qry = qry.outerjoin(SpanStore, EntityObservation.span_store_id == SpanStore.id)
        qry = _apply_span_seq_filters(qry, seq_label, hide_noise)
    if date_from and date_from.strip():
        qry = qry.filter(EntityObservation.ts >= f"{date_from.strip()} 00:00:00")
    if date_to and date_to.strip():
        qry = qry.filter(EntityObservation.ts <= f"{date_to.strip()} 23:59:59.999999")
    if q and q.strip():
        term = f"%{q.strip()}%"
        qry = qry.filter(
            (EntityObservation.canonical.ilike(term)) | (EntityObservation.raw.ilike(term))
        )
    return qry


def _slug_for_labels(labels: List[str]) -> str:
    """Build a safe lowercase filename slug representing selected NER labels."""
    if not labels:
        return "all"
    joined = "_".join(re.sub(r"[^a-z0-9]+", "", lbl.lower()) for lbl in labels[:3] if lbl)
    if len(labels) > 3:
        joined = f"{joined}_plus"
    return joined or "all"


@router.post("/entities/export-csv")
def export_entities_csv(
    payload: EntityCsvExportRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_events_db),
):
    """Export raw NER entity values (with optional deduplication and context) as CSV."""
    labels = list(dict.fromkeys(lbl.strip().upper() for lbl in payload.labels if lbl and lbl.strip()))
    ids = list(dict.fromkeys(payload.ids)) if payload.ids else None
    single_label = len(labels) == 1

    buf = io.StringIO()
    writer = csv.writer(buf)
    row_count = 0

    if not payload.include_context and not payload.deduplicate:
        writer.writerow(["raw"] if single_label else ["label", "raw"])
        qry = _apply_entity_filters(
            db.query(EntityObservation.label, EntityObservation.raw),
            labels=labels,
            ids=ids,
            monitor_id=payload.monitor_id,
            talkgroup=payload.talkgroup,
            log_entry_id=payload.log_entry_id,
            span_store_id=payload.span_store_id,
            seq_label=payload.seq_label,
            hide_noise=payload.hide_noise,
            max_confidence=payload.max_confidence,
            q=payload.q,
            date_from=payload.date_from,
            date_to=payload.date_to,
        )
        rows = qry.order_by(EntityObservation.id.desc()).limit(payload.limit).all()
        for lbl, raw in rows:
            writer.writerow([raw] if single_label else [lbl, raw])
            row_count += 1

    elif not payload.include_context and payload.deduplicate:
        header = (["raw", "count"] if payload.include_counts else ["raw"]) if single_label else (
            ["label", "raw", "count"] if payload.include_counts else ["label", "raw"]
        )
        writer.writerow(header)
        count_expr = func.count(EntityObservation.id)
        qry = _apply_entity_filters(
            db.query(EntityObservation.label, EntityObservation.raw, count_expr),
            labels=labels,
            ids=ids,
            monitor_id=payload.monitor_id,
            talkgroup=payload.talkgroup,
            log_entry_id=payload.log_entry_id,
            span_store_id=payload.span_store_id,
            seq_label=payload.seq_label,
            hide_noise=payload.hide_noise,
            max_confidence=payload.max_confidence,
            q=payload.q,
            date_from=payload.date_from,
            date_to=payload.date_to,
        )
        rows = (
            qry.group_by(EntityObservation.label, EntityObservation.raw)
            .order_by(count_expr.desc(), EntityObservation.raw.asc())
            .limit(payload.limit)
            .all()
        )
        for lbl, raw, cnt in rows:
            if single_label:
                writer.writerow([raw, int(cnt)] if payload.include_counts else [raw])
            else:
                writer.writerow([lbl, raw, int(cnt)] if payload.include_counts else [lbl, raw])
            row_count += 1

    elif payload.include_context and not payload.deduplicate:
        writer.writerow([
            "id",
            "timestamp",
            "label",
            "raw",
            "canonical",
            "confidence",
            "seq_label",
            "seq_score",
            "talkgroup",
            "monitor_id",
            "span_store_id",
            "log_entry_id",
            "transcript",
        ])
        qry = _apply_entity_filters(
            db.query(
                EntityObservation,
                SpanStore.transcript,
                SpanStore.seq_label,
                SpanStore.seq_score,
            ).outerjoin(SpanStore, EntityObservation.span_store_id == SpanStore.id),
            labels=labels,
            ids=ids,
            monitor_id=payload.monitor_id,
            talkgroup=payload.talkgroup,
            log_entry_id=payload.log_entry_id,
            span_store_id=payload.span_store_id,
            seq_label=payload.seq_label,
            hide_noise=payload.hide_noise,
            max_confidence=payload.max_confidence,
            q=payload.q,
            date_from=payload.date_from,
            date_to=payload.date_to,
            span_already_joined=True,
        )
        rows = qry.order_by(EntityObservation.id.desc()).limit(payload.limit).all()
        for obs, transcript, span_seq_label, span_seq_score in rows:
            writer.writerow([
                obs.id,
                iso_utc(obs.ts, assume_utc=True) or "",
                obs.label,
                obs.raw,
                obs.canonical,
                f"{obs.confidence:.4f}" if obs.confidence is not None else "",
                span_seq_label or "",
                f"{span_seq_score:.4f}" if span_seq_score is not None else "",
                obs.talkgroup or "",
                obs.monitor_id,
                obs.span_store_id,
                obs.log_entry_id if obs.log_entry_id is not None else "",
                transcript or "",
            ])
            row_count += 1

    else:
        writer.writerow([
            "label",
            "raw",
            "count",
            "avg_confidence",
            "talkgroups",
            "first_seen",
            "last_seen",
        ])
        count_expr = func.count(EntityObservation.id)
        avg_conf_expr = func.avg(EntityObservation.confidence)
        qry = _apply_entity_filters(
            db.query(
                EntityObservation.label,
                EntityObservation.raw,
                count_expr,
                avg_conf_expr,
                func.group_concat(EntityObservation.talkgroup, "\x1f"),
                func.min(EntityObservation.ts),
                func.max(EntityObservation.ts),
            ),
            labels=labels,
            ids=ids,
            monitor_id=payload.monitor_id,
            talkgroup=payload.talkgroup,
            log_entry_id=payload.log_entry_id,
            span_store_id=payload.span_store_id,
            seq_label=payload.seq_label,
            hide_noise=payload.hide_noise,
            max_confidence=payload.max_confidence,
            q=payload.q,
            date_from=payload.date_from,
            date_to=payload.date_to,
        )
        rows = (
            qry.group_by(EntityObservation.label, EntityObservation.raw)
            .order_by(count_expr.desc(), EntityObservation.raw.asc())
            .limit(payload.limit)
            .all()
        )
        for lbl, raw, cnt, avg_conf, tg_concat, first_ts, last_ts in rows:
            distinct_tgs = sorted({t.strip() for t in (tg_concat or "").split("\x1f") if t and t.strip()})
            writer.writerow([
                lbl,
                raw,
                int(cnt),
                f"{float(avg_conf):.4f}" if avg_conf is not None else "",
                " | ".join(distinct_tgs),
                iso_utc(first_ts, assume_utc=True) or "",
                iso_utc(last_ts, assume_utc=True) or "",
            ])
            row_count += 1

    csv_bytes = buf.getvalue().encode("utf-8")
    filename = f"scanscribe_ner_{_slug_for_labels(labels)}_{date.today().isoformat()}.csv"
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Content-Length": str(len(csv_bytes)),
            "X-Row-Count": str(row_count),
        },
    )
