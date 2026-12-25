"""Database model for queued/completed audio reprocessing jobs."""
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text

from ..database import Base, utcnow


class ReprocessJob(Base):
    """Persistent idle-priority Whisper reprocessing job tied to a LogEntry."""

    __tablename__ = "reprocess_jobs"

    id = Column(Integer, primary_key=True, index=True)
    log_entry_id = Column(
        Integer,
        ForeignKey("log_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = Column(String(20), nullable=False, default="queued", index=True)
    refresh_ner = Column(Boolean, nullable=False, default=True)
    requested_by = Column(String(100), nullable=True)
    error = Column(Text, nullable=True)
    previous_transcript = Column(Text, nullable=True)
    previous_confidence = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("idx_reprocess_jobs_status_created", "status", "created_at"),
        Index("idx_reprocess_jobs_log_status", "log_entry_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<ReprocessJob(id={self.id}, log_entry_id={self.log_entry_id}, status='{self.status}')>"
