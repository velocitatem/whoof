from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.time import utc_now
from app.db.models import (
    DailyFeature,
    ModelRegistry,
    Prediction,
    PredictionExplanation,
    RawCalendarEvent,
    RawEmailMetadata,
    RawLoopSnapshot,
    SyncState,
)


def get_sync_state(session: Session, key: str) -> str | None:
    item = session.get(SyncState, key)
    return item.value if item else None


def set_sync_state(session: Session, key: str, value: str) -> None:
    stmt = sqlite_insert(SyncState).values(
        key=key,
        value=value,
        updated_at=utc_now(),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[SyncState.key],
        set_={"value": value, "updated_at": utc_now()},
    )
    session.execute(stmt)


def upsert_loop_snapshots(session: Session, records: list[dict[str, object]]) -> int:
    if not records:
        return 0
    stmt = sqlite_insert(RawLoopSnapshot).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=[RawLoopSnapshot.endpoint, RawLoopSnapshot.source_id],
        set_={
            "observed_at": stmt.excluded.observed_at,
            "payload_json": stmt.excluded.payload_json,
            "ingested_at": utc_now(),
        },
    )
    result = session.execute(stmt)
    return result.rowcount


def upsert_calendar_events(session: Session, records: list[dict[str, object]]) -> int:
    if not records:
        return 0
    stmt = sqlite_insert(RawCalendarEvent).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=[RawCalendarEvent.calendar_id, RawCalendarEvent.event_id],
        set_={
            "status": stmt.excluded.status,
            "summary": stmt.excluded.summary,
            "start_at": stmt.excluded.start_at,
            "end_at": stmt.excluded.end_at,
            "updated_at_provider": stmt.excluded.updated_at_provider,
            "payload_json": stmt.excluded.payload_json,
            "ingested_at": utc_now(),
        },
    )
    result = session.execute(stmt)
    return result.rowcount


def upsert_email_metadata(session: Session, records: list[dict[str, object]]) -> int:
    if not records:
        return 0
    stmt = sqlite_insert(RawEmailMetadata).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=[RawEmailMetadata.message_id],
        set_={
            "thread_id": stmt.excluded.thread_id,
            "history_id": stmt.excluded.history_id,
            "internal_date": stmt.excluded.internal_date,
            "from_address": stmt.excluded.from_address,
            "to_count": stmt.excluded.to_count,
            "cc_count": stmt.excluded.cc_count,
            "label_ids": stmt.excluded.label_ids,
            "payload_json": stmt.excluded.payload_json,
            "ingested_at": utc_now(),
        },
    )
    result = session.execute(stmt)
    return result.rowcount


def upsert_daily_features(session: Session, records: list[dict[str, object]]) -> int:
    if not records:
        return 0
    stmt = sqlite_insert(DailyFeature).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=[DailyFeature.date],
        set_={
            "recovery_score": stmt.excluded.recovery_score,
            "resting_hr": stmt.excluded.resting_hr,
            "hrv_rmssd": stmt.excluded.hrv_rmssd,
            "spo2_percentage": stmt.excluded.spo2_percentage,
            "sleep_duration_hours": stmt.excluded.sleep_duration_hours,
            "sleep_performance": stmt.excluded.sleep_performance,
            "sleep_consistency": stmt.excluded.sleep_consistency,
            "sleep_efficiency": stmt.excluded.sleep_efficiency,
            "respiratory_rate": stmt.excluded.respiratory_rate,
            "workout_count": stmt.excluded.workout_count,
            "workout_strain_sum": stmt.excluded.workout_strain_sum,
            "workout_kj_sum": stmt.excluded.workout_kj_sum,
            "calendar_event_count": stmt.excluded.calendar_event_count,
            "calendar_minutes": stmt.excluded.calendar_minutes,
            "calendar_meetings_before_9": stmt.excluded.calendar_meetings_before_9,
            "calendar_meetings_after_18": stmt.excluded.calendar_meetings_after_18,
            "calendar_longest_free_block_minutes": stmt.excluded.calendar_longest_free_block_minutes,
            "calendar_fragmentation": stmt.excluded.calendar_fragmentation,
            "email_incoming_count": stmt.excluded.email_incoming_count,
            "email_after_hours_count": stmt.excluded.email_after_hours_count,
            "email_thread_count": stmt.excluded.email_thread_count,
            "load_3d_avg": stmt.excluded.load_3d_avg,
            "recovery_7d_slope": stmt.excluded.recovery_7d_slope,
            "updated_at": utc_now(),
        },
    )
    result = session.execute(stmt)
    return result.rowcount


def latest_feature(session: Session) -> DailyFeature | None:
    stmt = select(DailyFeature).order_by(DailyFeature.date.desc()).limit(1)
    return session.scalar(stmt)


def latest_prediction_batch_at(session: Session) -> datetime | None:
    stmt = select(func.max(Prediction.generated_at))
    return session.scalar(stmt)


def predictions_for_latest_batch(session: Session, days: int) -> list[Prediction]:
    batch_at = latest_prediction_batch_at(session)
    if batch_at is None:
        return []
    stmt = (
        select(Prediction)
        .where(Prediction.generated_at == batch_at)
        .order_by(Prediction.target_date.asc(), Prediction.horizon_days.asc())
        .limit(days)
    )
    return list(session.scalars(stmt))


def prediction_for_date(session: Session, target_date: date) -> Prediction | None:
    batch_at = latest_prediction_batch_at(session)
    if batch_at is None:
        return None
    stmt = (
        select(Prediction)
        .where(Prediction.generated_at == batch_at)
        .where(Prediction.target_date == target_date)
        .order_by(Prediction.horizon_days.asc())
        .limit(1)
    )
    return session.scalar(stmt)


def explanations_for_prediction(
    session: Session, prediction_id: int
) -> list[PredictionExplanation]:
    stmt = (
        select(PredictionExplanation)
        .where(PredictionExplanation.prediction_id == prediction_id)
        .order_by(PredictionExplanation.rank.asc())
    )
    return list(session.scalars(stmt))


def deactivate_models(session: Session, model_name: str) -> None:
    stmt = (
        update(ModelRegistry)
        .where(ModelRegistry.model_name == model_name)
        .values(is_active=False)
    )
    session.execute(stmt)


def active_model(session: Session, model_name: str) -> ModelRegistry | None:
    stmt = (
        select(ModelRegistry)
        .where(ModelRegistry.model_name == model_name)
        .where(ModelRegistry.is_active.is_(True))
        .order_by(ModelRegistry.trained_at.desc())
        .limit(1)
    )
    return session.scalar(stmt)


def create_model_registry_row(
    session: Session,
    *,
    model_name: str,
    model_version: str,
    artifact_path: str,
    metrics: dict[str, float],
) -> ModelRegistry:
    deactivate_models(session, model_name)
    row = ModelRegistry(
        model_name=model_name,
        model_version=model_version,
        artifact_path=artifact_path,
        metrics_json=json.dumps(metrics, sort_keys=True),
        is_active=True,
    )
    session.add(row)
    session.flush()
    return row


def replace_prediction_batch(
    session: Session,
    *,
    generated_at: datetime,
    rows: list[Prediction],
) -> None:
    session.execute(delete(Prediction).where(Prediction.generated_at == generated_at))
    for row in rows:
        session.add(row)
