"""Pydantic schemas for Event and Span entities."""
from typing import List, Optional
from pydantic import BaseModel, Field, ConfigDict


class SpanEntityHighlight(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    raw: str
    canonical: str
    confidence: Optional[float] = None
    start_char: Optional[int] = None
    end_char: Optional[int] = None


class SpanStoreItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    monitor_id: int
    talkgroup: Optional[str] = None
    log_entry_id: Optional[int] = None
    transcript: Optional[str] = None
    evt_type: Optional[str] = None
    units: Optional[str] = None
    locations: Optional[str] = None
    addresses: Optional[str] = None
    status: Optional[str] = None
    time_mentions: Optional[str] = None
    seq_label: Optional[str] = None
    seq_score: Optional[float] = None
    suppressed_by_noise: bool = False
    radio_id: Optional[str] = None
    radio_alias: Optional[str] = None
    system_name: Optional[str] = None
    tgid: Optional[str] = None
    created_at: Optional[str] = None
    attached_event_ids: List[str] = Field(default_factory=list)
    observations: List[SpanEntityHighlight] = Field(default_factory=list)


class SpanStoreListResponse(BaseModel):
    items: List[SpanStoreItem]
    total: int


class EntityObservationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    span_store_id: int
    monitor_id: int
    talkgroup: Optional[str] = None
    log_entry_id: Optional[int] = None
    ts: Optional[str] = None
    label: str
    canonical: str
    raw: str
    confidence: Optional[float] = None
    start_char: Optional[int] = None
    end_char: Optional[int] = None
    seq_label: Optional[str] = None
    seq_score: Optional[float] = None


class EntityObservationListResponse(BaseModel):
    items: List[EntityObservationItem]
    total: int


class EntityCsvExportRequest(BaseModel):
    """Request payload for NER raw-values CSV export."""
    labels: List[str] = Field(default_factory=list)
    ids: Optional[List[int]] = None
    deduplicate: bool = False
    include_counts: bool = True
    include_context: bool = False
    monitor_id: Optional[int] = Field(default=None, ge=1)
    talkgroup: Optional[str] = Field(default=None, max_length=255)
    log_entry_id: Optional[int] = Field(default=None, ge=1)
    span_store_id: Optional[int] = Field(default=None, ge=1)
    seq_label: Optional[str] = Field(default=None, max_length=32)
    hide_noise: bool = False
    max_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    q: Optional[str] = Field(default=None, max_length=500)
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    limit: int = Field(default=100_000, ge=1, le=250_000)


class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: str
    monitor_id: int
    status: str
    event_type: Optional[str] = None
    broadcast_type: Optional[str] = None
    location: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    resolved_address: Optional[str] = None
    units: Optional[str] = None
    status_detail: Optional[str] = None
    original_transcription: Optional[str] = None
    summary: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    incident_at: Optional[str] = None
    last_span_at: Optional[str] = None
    closed_at: Optional[str] = None
    spans_attached: int = 0
    talkgroup: str = ""
    audio_path: Optional[str] = None
