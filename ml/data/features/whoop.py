from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from alveslib.db.models import RawLoopSnapshot
from alveslib.time import local_date, parse_datetime


@dataclass(slots=True)
class WhoopFeatures:
    recovery_score: float | None = None
    sleep_performance: float | None = None
    sleep_hours: float | None = None
    workout_strain: float = 0.0
    workout_count: int = 0
    resting_hr: float | None = None
    hrv_rmssd: float | None = None


class WhoopFeatProvider:
    def build(self, session: Session, timezone_name: str) -> dict[date, WhoopFeatures]:
        stmt = select(RawLoopSnapshot).where(
            RawLoopSnapshot.endpoint.in_(["recovery", "sleep", "workout"])
        )
        rows = list(session.scalars(stmt))
        return self.get_features(rows, timezone_name)

    def get_features(
        self,
        raw_data: list[RawLoopSnapshot],
        timezone_name: str,
    ) -> dict[date, WhoopFeatures]:
        features_by_day: dict[date, WhoopFeatures] = {}

        for snapshot in raw_data:
            payload = _parse_payload(snapshot.payload_json)
            endpoint = snapshot.endpoint
            target_day = _target_day(snapshot, payload, timezone_name)
            if target_day is None:
                continue

            day_features = features_by_day.setdefault(target_day, WhoopFeatures())

            if endpoint == "recovery":
                score = payload.get("score", {})
                day_features.recovery_score = _to_float(score.get("recovery_score"))
                day_features.resting_hr = _to_float(score.get("resting_heart_rate"))
                day_features.hrv_rmssd = _to_float(score.get("hrv_rmssd_milli"))
                continue

            if endpoint == "sleep":
                score = payload.get("score", {})
                stage_summary = score.get("stage_summary", {})
                in_bed = _to_float(stage_summary.get("total_in_bed_time_milli"))
                awake = _to_float(stage_summary.get("total_awake_time_milli")) or 0.0
                no_data = (
                    _to_float(stage_summary.get("total_no_data_time_milli")) or 0.0
                )
                if in_bed is not None:
                    sleep_milli = max(in_bed - awake - no_data, 0.0)
                    day_features.sleep_hours = sleep_milli / 3_600_000
                day_features.sleep_performance = _to_float(
                    score.get("sleep_performance_percentage")
                )
                continue

            if endpoint == "workout":
                score = payload.get("score", {})
                day_features.workout_count += 1
                day_features.workout_strain += _to_float(score.get("strain")) or 0.0

        return features_by_day


def _target_day(
    snapshot: RawLoopSnapshot,
    payload: dict[str, Any],
    timezone_name: str,
) -> date | None:
    observed_at = None
    if snapshot.endpoint == "recovery":
        observed_at = parse_datetime(payload.get("created_at"))
    elif snapshot.endpoint == "sleep":
        observed_at = parse_datetime(payload.get("end"))
    elif snapshot.endpoint == "workout":
        observed_at = parse_datetime(payload.get("start"))
    if observed_at is None:
        observed_at = snapshot.observed_at
    if observed_at is None:
        return None
    return local_date(observed_at, timezone_name)


def _parse_payload(payload_json: str) -> dict[str, Any]:
    try:
        payload = json.loads(payload_json)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _to_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
