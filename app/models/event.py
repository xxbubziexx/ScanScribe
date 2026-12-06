"""Events pipeline models (Worker/Master LLM per monitor) bound to unified Base."""
import json
from typing import List
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Boolean, Float, Index, text
from sqlalchemy.orm import relationship

from ..database import Base, utcnow

# Backward compatibility alias
EventsBase = Base


class Monitor(Base):
    """One department/monitor: talkgroups for NER events pipeline."""
    __tablename__ = "monitors"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    enabled = Column(Boolean, default=True, index=True)
    # Geo region / default jurisdiction (e.g. "Cook County, IL" or "Springfield, IL")
    geo_region = Column(String(255), nullable=True)
    # JSON list of talkgroup names (strip + case-insensitive match to log_entry.talkgroup)
    talkgroup_ids = Column(Text, nullable=False, default="[]")
    # JSON list of NER labels that trigger event creation (e.g. ["EVT_TYPE"]). Stored in keyword_config.
    keyword_config = Column(Text, nullable=False, default='["EVT_TYPE"]')
    known_units = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Event(Base):
    """One event: draft header from Worker, enriched by Master. Closed when Master decides."""
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(64), nullable=False, unique=True, index=True)  # Unique ID for Worker/Master
    monitor_id = Column(Integer, ForeignKey("monitors.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(20), default="open", index=True)  # open, closed
    # EVENT HEADER (Worker draft, Master updates)
    event_type = Column(String(255), nullable=True)
    # Worker tool classify_broadcast: storm_warning | cni_drivers | road_debris | attempt_to_locate
    broadcast_type = Column(String(64), nullable=True)
    location = Column(String(500), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    resolved_address = Column(String(500), nullable=True)
    units = Column(Text, nullable=True, default="[]")  # Stored strictly as JSON string representing List[str]
    status_detail = Column(String(255), nullable=True)  # e.g. "en route", "on scene"
    original_transcription = Column(Text, nullable=True)  # Trigger transcript (always set by Worker)
    summary = Column(Text, nullable=True)
    close_recommendation = Column(Boolean, nullable=True)  # legacy; no longer set by pipeline
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    # Master run: last time Master updated this event (for min_transcripts trigger)
    master_last_run_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    monitor = relationship("Monitor")
    transcript_links = relationship("EventTranscriptLink", back_populates="event", cascade="all, delete-orphan")

    @property
    def units_list(self) -> List[str]:
        """Guaranteed List[str] accessor."""
        if not self.units:
            return []
        try:
            val = json.loads(self.units)
            return val if isinstance(val, list) else [str(val)]
        except Exception:
            return [u.strip() for u in self.units.split(",") if u.strip()]


class EventTranscriptLink(Base):
    """Link a log_entry (transcript) to an event. Worker attaches on trigger/dedupe."""
    __tablename__ = "event_transcript_links"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(Integer, ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    log_entry_id = Column(Integer, ForeignKey("log_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    entities_json = Column(Text, nullable=True)  # NER output: {"EVT_TYPE": [...], "UNIT": [...], ...}
    # Routing / pipeline note: LLM reason, auto_attach, etc. (optional)
    llm_reason = Column(Text, nullable=True)
    linked_at = Column(DateTime(timezone=True), default=utcnow)

    # Relationships
    event = relationship("Event", back_populates="transcript_links")
    log_entry = relationship("LogEntry")


class PipelineDebugLog(Base):
    """Append-only debug rows for Events UI (NER / LLM routing). Shared across API workers via SQLite."""

    __tablename__ = "pipeline_debug_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, index=True)
    payload_json = Column(Text, nullable=False)


class SpanStore(Base):
    """Per-span NER extract + transcript. Worker reads rows with evt_type for triage; Master uses recent rows for context.

    Labels mirror the NER model set: UNIT, LOC, EVT_TYPE, ADDRESS, STATUS, TIME.
    Comma-joined raw NER strings for fast tool reads; canonical/normalized values live in entity_observations.
    """

    __tablename__ = "span_store"

    id = Column(Integer, primary_key=True, index=True)
    monitor_id = Column(Integer, ForeignKey("monitors.id", ondelete="CASCADE"), nullable=False, index=True)
    talkgroup = Column(String(255), nullable=True, index=True)
    transcript = Column(Text, nullable=True)
    evt_type = Column(Text, nullable=True)
    units = Column(Text, nullable=True)
    locations = Column(Text, nullable=True)
    addresses = Column(Text, nullable=True)
    status = Column(Text, nullable=True)
    time_mentions = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    log_entry_id = Column(Integer, ForeignKey("log_entries.id", ondelete="SET NULL"), nullable=True, index=True)
    seq_label = Column(String(32), nullable=True, index=True)
    seq_score = Column(Float, nullable=True)
    suppressed_by_noise = Column(Boolean, nullable=False, default=False, server_default=text("0"))

    monitor = relationship("Monitor")
    log_entry = relationship("LogEntry")


class EntityObservation(Base):
    """One canonicalized NER entity occurrence. Written synchronously with SpanStore.

    Source of truth for entity-level analytics (top-N by label, time series, by talkgroup).
    canonical is the normalize_entity() output; raw preserves the original NER span.
    """

    __tablename__ = "entity_observations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    span_store_id = Column(Integer, ForeignKey("span_store.id", ondelete="CASCADE"), nullable=False, index=True)
    monitor_id = Column(Integer, ForeignKey("monitors.id", ondelete="CASCADE"), nullable=False, index=True)
    talkgroup = Column(String(255), nullable=True, index=True)
    log_entry_id = Column(Integer, ForeignKey("log_entries.id", ondelete="SET NULL"), nullable=True, index=True)
    ts = Column(DateTime(timezone=True), default=utcnow, index=True)
    label = Column(String(32), nullable=False, index=True)
    canonical = Column(String(500), nullable=False, index=True)
    raw = Column(String(500), nullable=False)
    confidence = Column(Float, nullable=True)
    start_char = Column(Integer, nullable=True)
    end_char = Column(Integer, nullable=True)

    span_store = relationship("SpanStore")
    monitor = relationship("Monitor")
    log_entry = relationship("LogEntry")

    __table_args__ = (
        Index("idx_entobs_label_ts", "label", "ts"),
        Index("idx_entobs_monitor_label_ts", "monitor_id", "label", "ts"),
        Index("idx_entobs_canonical_label", "canonical", "label"),
    )


class SystemSetting(Base):
    """Global key-value system settings for the Events pipeline (e.g. global prompt rules, 10-codes)."""
    __tablename__ = "system_settings"

    key = Column(String(128), primary_key=True, index=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
