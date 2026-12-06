"""Span persistence and entity observation extraction."""
from collections import defaultdict, deque
from datetime import datetime, timezone
import json
import logging
from typing import Any, Deque, Dict, List, Optional, Tuple

from ...models.event import EntityObservation, SpanStore
from ..entity_normalize import supported_labels as _entity_supported_labels

logger = logging.getLogger(__name__)
_OUTER_STRIP_CHARS = ".,;:\"'()"


def _normalize_raw_entity_label(raw_label: str) -> str:
    """Normalize BIO/raw label string to canonical uppercase entity label."""
    s = str(raw_label or "").strip().upper()
    if s.startswith("B-") or s.startswith("I-"):
        s = s[2:]
    return s


def _build_ner_to_transcript_index_map(transcript: str, strip_commas: bool) -> List[int]:
    """Map character offsets in normalize_span_for_ner(transcript, strip_commas).strip() back to transcript."""
    if not transcript:
        return []
    pairs: List[Tuple[int, str]] = [
        (idx, ch)
        for idx, ch in enumerate(transcript)
        if not (strip_commas and ch == ",")
    ]
    start = 0
    end = len(pairs)
    while start < end and pairs[start][1].isspace():
        start += 1
    while end > start and pairs[end - 1][1].isspace():
        end -= 1
    return [idx for idx, _ in pairs[start:end]]


def _map_ner_span_to_transcript(
    transcript: str,
    start: Optional[int],
    end: Optional[int],
    index_map: List[int],
) -> Tuple[Optional[int], Optional[int]]:
    """Convert half-open character offsets [start, end) in cleaned NER text into transcript offsets."""
    if start is None or end is None or not index_map:
        return None, None
    try:
        s_idx = int(start)
        e_idx = int(end)
    except (TypeError, ValueError):
        return None, None
    if s_idx < 0 or e_idx <= s_idx or e_idx > len(index_map):
        return None, None
    orig_start = index_map[s_idx]
    orig_end = index_map[e_idx - 1] + 1
    if 0 <= orig_start < orig_end <= len(transcript):
        return orig_start, orig_end
    return None, None


def comma_join_parts(parts: List[str]) -> Optional[str]:
    out = [((p or "").strip()) for p in parts if (p or "").strip()]
    return ", ".join(out) if out else None


def entities_json(entities: Dict[str, List[str]]) -> Optional[str]:
    if not entities:
        return None
    try:
        return json.dumps(entities)
    except (TypeError, ValueError):
        return None


def span_store_from_entities(
    monitor_id: int,
    talkgroup: str,
    transcript: str,
    log_entry_id: int,
    entities: Dict[str, List[str]],
    *,
    seq_label: Optional[str] = None,
    seq_score: Optional[float] = None,
    suppressed_by_noise: bool = False,
) -> SpanStore:
    return SpanStore(
        monitor_id=monitor_id,
        talkgroup=talkgroup or None,
        transcript=transcript,
        evt_type=comma_join_parts(entities.get("EVT_TYPE", [])),
        units=comma_join_parts(entities.get("UNIT", [])),
        locations=comma_join_parts(entities.get("LOC", [])),
        addresses=comma_join_parts(entities.get("ADDRESS", [])),
        status=comma_join_parts(entities.get("STATUS", [])),
        time_mentions=comma_join_parts(entities.get("TIME", [])),
        log_entry_id=log_entry_id,
        seq_label=(seq_label.strip().upper() if seq_label and seq_label.strip() else None),
        seq_score=(float(seq_score) if seq_score is not None else None),
        suppressed_by_noise=bool(suppressed_by_noise),
    )


def _index_raw_output(
    raw_output: Optional[List[Dict[str, Any]]],
) -> Dict[Tuple[str, str], Deque[Dict[str, Any]]]:
    """Build ordered FIFO buckets keyed by (LABEL, lowercase text) for score/offset lookup."""
    buckets: Dict[Tuple[str, str], Deque[Dict[str, Any]]] = defaultdict(deque)
    if not raw_output:
        return buckets
    for item in raw_output:
        if not isinstance(item, dict):
            continue
        lbl = _normalize_raw_entity_label(item.get("entity_group") or item.get("entity") or "")
        if not lbl:
            continue
        word_raw = str(item.get("word") or "").strip()
        word_stripped = word_raw.strip(_OUTER_STRIP_CHARS)
        if not word_raw and not word_stripped:
            continue
        if word_stripped:
            buckets[(lbl, word_stripped.lower())].append(item)
        elif word_raw:
            buckets[(lbl, word_raw.lower())].append(item)
    return buckets


def entity_observations_from_entities(
    span_store_id: int,
    monitor_id: int,
    talkgroup: str,
    log_entry_id: int,
    entities: Dict[str, List[str]],
    ts: Optional[datetime] = None,
    *,
    raw_output: Optional[List[Dict[str, Any]]] = None,
    transcript: Optional[str] = None,
    strip_commas: bool = False,
) -> List[EntityObservation]:
    """One EntityObservation row per (label, raw entity) with optional confidence and transcript offsets."""
    out: List[EntityObservation] = []
    supported = _entity_supported_labels()
    raw_buckets = _index_raw_output(raw_output)
    index_map = (
        _build_ner_to_transcript_index_map(transcript, strip_commas)
        if (transcript and raw_output)
        else []
    )
    for label, values in entities.items():
        if not values or label not in supported:
            continue
        for raw in values:
            if not raw:
                continue
            cleaned_span = raw.strip().strip(_OUTER_STRIP_CHARS)
            if not cleaned_span or not any(c.isalnum() for c in cleaned_span):
                continue

            confidence: Optional[float] = None
            start_char: Optional[int] = None
            end_char: Optional[int] = None
            bucket = raw_buckets.get((label, cleaned_span.lower()))
            if bucket:
                match = bucket.popleft()
                raw_score = match.get("score")
                if raw_score is not None:
                    try:
                        confidence = float(raw_score)
                    except (TypeError, ValueError):
                        confidence = None
                if transcript and index_map:
                    start_char, end_char = _map_ner_span_to_transcript(
                        transcript,
                        match.get("start"),
                        match.get("end"),
                        index_map,
                    )

            out.append(
                EntityObservation(
                    span_store_id=span_store_id,
                    monitor_id=monitor_id,
                    talkgroup=talkgroup or None,
                    log_entry_id=log_entry_id,
                    ts=ts or datetime.now(timezone.utc),
                    label=label,
                    canonical=cleaned_span[:500],
                    raw=cleaned_span[:500],
                    confidence=confidence,
                    start_char=start_char,
                    end_char=end_char,
                )
            )
    return out


# Aliases for backward compatibility
_comma_join_parts = comma_join_parts
_entities_json = entities_json
_span_store_from_entities = span_store_from_entities
_entity_observations_from_entities = entity_observations_from_entities
