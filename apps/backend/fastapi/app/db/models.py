from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.time import utc_now


class Base(DeclarativeBase):
    pass


class SyncState(Base):
    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class RawLoopSnapshot(Base):
    __tablename__ = "raw_loop_snapshots"
    __table_args__ = (
        UniqueConstraint("endpoint", "source_id", name="uq_loop_endpoint_source"),
        Index("ix_loop_observed_at", "observed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    endpoint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class RawCalendarEvent(Base):
    __tablename__ = "raw_calendar_events"
    __table_args__ = (
        UniqueConstraint("calendar_id", "event_id", name="uq_calendar_event"),
        Index("ix_calendar_start_at", "start_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    calendar_id: Mapped[str] = mapped_column(String(256), nullable=False)
    event_id: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="confirmed", nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at_provider: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class RawEmailMetadata(Base):
    __tablename__ = "raw_email_metadata"
    __table_args__ = (Index("ix_email_internal_date", "internal_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    thread_id: Mapped[str | None] = mapped_column(String(256))
    history_id: Mapped[str | None] = mapped_column(String(128))
    internal_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    from_address: Mapped[str | None] = mapped_column(String(512))
    to_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cc_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    label_ids: Mapped[str | None] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class DailyFeature(Base):
    __tablename__ = "daily_features"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    recovery_score: Mapped[float | None] = mapped_column(Float)
    resting_hr: Mapped[float | None] = mapped_column(Float)
    hrv_rmssd: Mapped[float | None] = mapped_column(Float)
    spo2_percentage: Mapped[float | None] = mapped_column(Float)
    sleep_duration_hours: Mapped[float | None] = mapped_column(Float)
    sleep_performance: Mapped[float | None] = mapped_column(Float)
    sleep_consistency: Mapped[float | None] = mapped_column(Float)
    sleep_efficiency: Mapped[float | None] = mapped_column(Float)
    respiratory_rate: Mapped[float | None] = mapped_column(Float)
    workout_count: Mapped[int | None] = mapped_column(Integer)
    workout_strain_sum: Mapped[float | None] = mapped_column(Float)
    workout_kj_sum: Mapped[float | None] = mapped_column(Float)
    calendar_event_count: Mapped[int | None] = mapped_column(Integer)
    calendar_minutes: Mapped[int | None] = mapped_column(Integer)
    calendar_meetings_before_9: Mapped[int | None] = mapped_column(Integer)
    calendar_meetings_after_18: Mapped[int | None] = mapped_column(Integer)
    calendar_longest_free_block_minutes: Mapped[int | None] = mapped_column(Integer)
    calendar_fragmentation: Mapped[float | None] = mapped_column(Float)
    email_incoming_count: Mapped[int | None] = mapped_column(Integer)
    email_after_hours_count: Mapped[int | None] = mapped_column(Integer)
    email_thread_count: Mapped[int | None] = mapped_column(Integer)
    load_3d_avg: Mapped[float | None] = mapped_column(Float)
    recovery_7d_slope: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ModelRegistry(Base):
    __tablename__ = "model_registry"
    __table_args__ = (
        UniqueConstraint("model_name", "model_version", name="uq_model_name_version"),
        Index("ix_model_active", "model_name", "is_active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(128), nullable=False)
    artifact_path: Mapped[str] = mapped_column(Text, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (Index("ix_prediction_target_date", "target_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str] = mapped_column(String(128), nullable=False)
    predicted_recovery: Mapped[float] = mapped_column(Float, nullable=False)
    valley_risk: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    explanations: Mapped[list[PredictionExplanation]] = relationship(
        back_populates="prediction", cascade="all, delete-orphan"
    )


class PredictionExplanation(Base):
    __tablename__ = "prediction_explanations"
    __table_args__ = (Index("ix_explanation_prediction_rank", "prediction_id", "rank"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prediction_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("predictions.id", ondelete="CASCADE"), nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    feature_name: Mapped[str] = mapped_column(String(256), nullable=False)
    contribution: Mapped[float] = mapped_column(Float, nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)

    prediction: Mapped[Prediction] = relationship(back_populates="explanations")
