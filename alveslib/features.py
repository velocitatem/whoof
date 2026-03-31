from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any
from datetime import date, datetime, time as dt_time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from alveslib.db.models import RawCalendarEvent, RawEmailMetadata, RawLoopSnapshot
from alveslib.db.repository import upsert_daily_features
from alveslib.time import local_date, parse_datetime

STRESS_TERMS = frozenset(
    {
        "urgent",
        "deadline",
        "asap",
        "critical",
        "emergency",
        "stress",
        "worried",
        "anxious",
        "overdue",
        "escalate",
        "blocker",
        "severe",
        "crisis",
    }
)
SOCIAL_TERMS = frozenset(
    {
        "thanks",
        "lunch",
        "coffee",
        "party",
        "weekend",
        "celebrate",
        "congrats",
        "happy",
        "fun",
        "dinner",
        "birthday",
        "invite",
    }
)


def assemble_daily_features(session: Session, settings: Any) -> int:
    recovery = _build_recovery_frame(session, settings)
    sleep = _build_sleep_frame(session, settings)
    workout = _build_workout_frame(session, settings)
    calendar = _build_calendar_frame(session, settings)
    email = _build_email_frame(session, settings)
    tfidf = _build_email_tfidf_frame(session, settings)

    frames = [
        frame
        for frame in [recovery, sleep, workout, calendar, email, tfidf]
        if not frame.empty
    ]
    if not frames:
        return 0

    daily = frames[0]
    for frame in frames[1:]:
        daily = daily.merge(frame, on="date", how="outer")

    daily = daily.sort_values("date").reset_index(drop=True)

    count_columns = [
        "workout_count",
        "calendar_event_count",
        "calendar_minutes",
        "calendar_meetings_before_9",
        "calendar_meetings_after_18",
        "calendar_longest_free_block_minutes",
        "calendar_back_to_back_count",
        "email_incoming_count",
        "email_after_hours_count",
        "email_thread_count",
    ]
    for column in count_columns:
        if column in daily.columns:
            daily[column] = daily[column].fillna(0)

    workload_proxy = (
        _series_or_zeros(daily, "workout_strain_sum")
        + _series_or_zeros(daily, "calendar_minutes") / 60.0
        + _series_or_zeros(daily, "email_incoming_count") / 25.0
        + _series_or_zeros(daily, "email_after_hours_count") / 10.0
    )
    daily["load_3d_avg"] = workload_proxy.rolling(3, min_periods=1).mean()

    if "recovery_score" in daily.columns:
        daily["recovery_7d_slope"] = (
            daily["recovery_score"]
            .rolling(7, min_periods=3)
            .apply(_rolling_slope, raw=True)
        )
    else:
        daily["recovery_7d_slope"] = np.nan

    records: list[dict[str, object]] = []
    for item in daily.to_dict(orient="records"):
        row = {key: _clean_value(value) for key, value in item.items()}
        if not isinstance(row.get("date"), date):
            continue
        row.setdefault("created_at", datetime.now(timezone.utc))
        row.setdefault("updated_at", datetime.now(timezone.utc))
        records.append(row)

    return upsert_daily_features(session, records)


def _build_recovery_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawLoopSnapshot).where(RawLoopSnapshot.endpoint == "recovery")
    snapshots = list(session.scalars(stmt))
    rows: list[dict[str, object]] = []

    for snapshot in snapshots:
        payload = _parse_payload(snapshot.payload_json)
        score = payload.get("score", {}) if isinstance(payload, dict) else {}
        observed_at = parse_datetime(payload.get("created_at"))
        if observed_at is None:
            observed_at = snapshot.observed_at
        target_date = local_date(observed_at, settings.timezone)
        if target_date is None:
            continue
        rows.append(
            {
                "date": target_date,
                "observed_at": observed_at,
                "recovery_score": _to_float(score.get("recovery_score")),
                "resting_hr": _to_float(score.get("resting_heart_rate")),
                "hrv_rmssd": _to_float(score.get("hrv_rmssd_milli")),
                "spo2_percentage": _to_float(score.get("spo2_percentage")),
            }
        )

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    frame = frame.sort_values("observed_at").drop_duplicates("date", keep="last")
    return frame.drop(columns=["observed_at"])


def _build_sleep_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawLoopSnapshot).where(RawLoopSnapshot.endpoint == "sleep")
    snapshots = list(session.scalars(stmt))
    rows: list[dict[str, object]] = []

    for snapshot in snapshots:
        payload = _parse_payload(snapshot.payload_json)
        score = payload.get("score", {}) if isinstance(payload, dict) else {}
        stage_summary = (
            score.get("stage_summary", {}) if isinstance(score, dict) else {}
        )
        observed_at = parse_datetime(payload.get("end"))
        if observed_at is None:
            observed_at = snapshot.observed_at
        target_date = local_date(observed_at, settings.timezone)
        if target_date is None:
            continue

        in_bed = _to_float(stage_summary.get("total_in_bed_time_milli"))
        awake = _to_float(stage_summary.get("total_awake_time_milli"))
        no_data = _to_float(stage_summary.get("total_no_data_time_milli"))
        if in_bed is None:
            sleep_hours = None
        else:
            sleep_milli = in_bed - (awake or 0.0) - (no_data or 0.0)
            sleep_hours = max(sleep_milli, 0.0) / 3_600_000

        rows.append(
            {
                "date": target_date,
                "sleep_duration_hours": sleep_hours,
                "sleep_performance": _to_float(
                    score.get("sleep_performance_percentage")
                ),
                "sleep_consistency": _to_float(
                    score.get("sleep_consistency_percentage")
                ),
                "sleep_efficiency": _to_float(score.get("sleep_efficiency_percentage")),
                "respiratory_rate": _to_float(score.get("respiratory_rate")),
            }
        )

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    return frame.groupby("date", as_index=False).mean(numeric_only=True)


def _build_workout_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawLoopSnapshot).where(RawLoopSnapshot.endpoint == "workout")
    snapshots = list(session.scalars(stmt))
    rows: list[dict[str, object]] = []

    for snapshot in snapshots:
        payload = _parse_payload(snapshot.payload_json)
        score = payload.get("score", {}) if isinstance(payload, dict) else {}
        observed_at = parse_datetime(payload.get("start"))
        if observed_at is None:
            observed_at = snapshot.observed_at
        target_date = local_date(observed_at, settings.timezone)
        if target_date is None:
            continue
        rows.append(
            {
                "date": target_date,
                "workout_count": 1,
                "workout_strain_sum": _to_float(score.get("strain")) or 0.0,
                "workout_kj_sum": _to_float(score.get("kilojoule")) or 0.0,
            }
        )

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    return frame.groupby("date", as_index=False).sum(numeric_only=True)


def _build_calendar_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawCalendarEvent).where(RawCalendarEvent.start_at.is_not(None))
    events = [item for item in session.scalars(stmt) if item.status != "cancelled"]
    if not events:
        return pd.DataFrame()

    rows: list[dict[str, object]] = []
    for event in events:
        start_at = event.start_at
        end_at = event.end_at
        if start_at is None:
            continue
        if end_at is None or end_at <= start_at:
            end_at = start_at + timedelta(minutes=30)

        target_date = local_date(start_at, settings.timezone)
        if target_date is None:
            continue

        start_local = _to_local(start_at, settings.timezone)
        end_local = _to_local(end_at, settings.timezone)

        duration = max(int((end_local - start_local).total_seconds() // 60), 0)
        rows.append(
            {
                "date": target_date,
                "start_local": start_local,
                "end_local": end_local,
                "calendar_event_count": 1,
                "calendar_minutes": duration,
                "calendar_meetings_before_9": 1 if start_local.hour < 9 else 0,
                "calendar_meetings_after_18": 1 if start_local.hour >= 18 else 0,
            }
        )

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    agg = (
        frame.groupby("date", as_index=False)
        .agg(
            {
                "calendar_event_count": "sum",
                "calendar_minutes": "sum",
                "calendar_meetings_before_9": "sum",
                "calendar_meetings_after_18": "sum",
            }
        )
        .copy()
    )

    longest_free_blocks: list[int] = []
    fragmentation: list[float] = []
    back_to_backs: list[int] = []
    for day in agg["date"]:
        day_rows = frame[frame["date"] == day]
        longest_free_blocks.append(_longest_free_block(day_rows, settings.timezone))
        minutes = int(day_rows["calendar_minutes"].sum())
        event_count = int(day_rows["calendar_event_count"].sum())
        fragmentation.append(event_count / max(minutes / 60.0, 1.0))
        back_to_backs.append(_count_back_to_back(day_rows))

    agg["calendar_longest_free_block_minutes"] = longest_free_blocks
    agg["calendar_fragmentation"] = fragmentation
    agg["calendar_back_to_back_count"] = back_to_backs
    return agg


def _count_back_to_back(day_rows: pd.DataFrame) -> int:
    if day_rows.empty or len(day_rows) < 2:
        return 0
    df = day_rows.sort_values("start_local")
    starts = df["start_local"].tolist()
    ends = df["end_local"].tolist()
    count = 0
    gap_threshold = timedelta(minutes=15)
    for i in range(len(starts) - 1):
        gap = starts[i + 1] - ends[i]
        if timedelta(0) <= gap <= gap_threshold:
            count += 1
    return count


def _build_email_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawEmailMetadata).where(RawEmailMetadata.internal_date.is_not(None))
    items = list(session.scalars(stmt))
    if not items:
        return pd.DataFrame()

    rows: list[dict[str, object]] = []
    for item in items:
        internal = item.internal_date
        if internal is None:
            continue
        local_dt = _to_local(internal, settings.timezone)
        rows.append(
            {
                "date": local_dt.date(),
                "thread_id": item.thread_id,
                "email_incoming_count": 1,
                "email_after_hours_count": 1
                if local_dt.hour >= 20 or local_dt.hour < 7
                else 0,
            }
        )

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    grouped = (
        frame.groupby("date", as_index=False)
        .agg(
            {
                "email_incoming_count": "sum",
                "email_after_hours_count": "sum",
                "thread_id": pd.Series.nunique,
            }
        )
        .rename(columns={"thread_id": "email_thread_count"})
    )
    return grouped


def _build_email_tfidf_frame(session: Session, settings: Any) -> pd.DataFrame:
    stmt = select(RawEmailMetadata).where(RawEmailMetadata.internal_date.is_not(None))
    items = list(session.scalars(stmt))
    if not items:
        return pd.DataFrame()

    texts_by_date: dict[date, list[str]] = defaultdict(list)
    for item in items:
        internal = item.internal_date
        if internal is None:
            continue
        local_dt = _to_local(internal, settings.timezone)
        d = local_dt.date()
        subject = ""
        try:
            payload = json.loads(item.payload_json)
            headers = payload.get("payload", {}).get("headers", [])
            for h in headers:
                if str(h.get("name", "")).lower() == "subject":
                    subject = str(h.get("value", ""))
                    break
        except (json.JSONDecodeError, TypeError):
            pass
        blob = re.sub(r"[^\w\s]", " ", subject.lower())
        if blob.strip():
            texts_by_date[d].append(blob)

    if not texts_by_date:
        return pd.DataFrame()

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
    except ImportError:
        out = []
        for d, texts in texts_by_date.items():
            blob = " ".join(texts)
            tokens = blob.split()
            if not tokens:
                out.append(
                    {
                        "date": d,
                        "email_tfidf_stress": 0.0,
                        "email_tfidf_social": 0.0,
                    }
                )
                continue
            stress_hits = sum(1 for t in tokens if t in STRESS_TERMS)
            social_hits = sum(1 for t in tokens if t in SOCIAL_TERMS)
            out.append(
                {
                    "date": d,
                    "email_tfidf_stress": stress_hits / len(tokens),
                    "email_tfidf_social": social_hits / len(tokens),
                }
            )
        return pd.DataFrame(out)

    dates_sorted = sorted(texts_by_date.keys())
    corpus = [" ".join(texts_by_date[d]) for d in dates_sorted]
    if len(corpus) < 2:
        return pd.DataFrame(
            [
                {
                    "date": dates_sorted[0],
                    "email_tfidf_stress": 0.0,
                    "email_tfidf_social": 0.0,
                }
            ]
        )

    vectorizer = TfidfVectorizer(max_features=200, stop_words="english")
    X = vectorizer.fit_transform(corpus)
    vocab = vectorizer.get_feature_names_out()
    stress_mask = np.array([1.0 if t in STRESS_TERMS else 0.0 for t in vocab])
    social_mask = np.array([1.0 if t in SOCIAL_TERMS else 0.0 for t in vocab])
    Xd = X.toarray()
    stress_scores = (Xd * stress_mask).sum(axis=1)
    social_scores = (Xd * social_mask).sum(axis=1)
    return pd.DataFrame(
        {
            "date": dates_sorted,
            "email_tfidf_stress": stress_scores,
            "email_tfidf_social": social_scores,
        }
    )


def _longest_free_block(day_rows: pd.DataFrame, timezone_name: str) -> int:
    if day_rows.empty:
        return 12 * 60

    day = day_rows.iloc[0]["date"]
    tz = _zone(timezone_name)
    window_start = datetime.combine(day, dt_time(hour=8), tzinfo=tz)
    window_end = datetime.combine(day, dt_time(hour=20), tzinfo=tz)

    intervals: list[tuple[datetime, datetime]] = []
    for row in day_rows.itertuples(index=False):
        start_local = row.start_local
        end_local = row.end_local
        if end_local <= window_start or start_local >= window_end:
            continue
        intervals.append((max(start_local, window_start), min(end_local, window_end)))

    if not intervals:
        return 12 * 60

    intervals.sort(key=lambda item: item[0])
    merged: list[tuple[datetime, datetime]] = [intervals[0]]
    for start_at, end_at in intervals[1:]:
        last_start, last_end = merged[-1]
        if start_at <= last_end:
            merged[-1] = (last_start, max(last_end, end_at))
        else:
            merged.append((start_at, end_at))

    free_blocks: list[int] = []
    cursor = window_start
    for start_at, end_at in merged:
        free_blocks.append(max(int((start_at - cursor).total_seconds() // 60), 0))
        cursor = max(cursor, end_at)
    free_blocks.append(max(int((window_end - cursor).total_seconds() // 60), 0))

    return max(free_blocks) if free_blocks else 0


def _to_local(value: datetime, timezone_name: str) -> datetime:
    tz = _zone(timezone_name)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(tz)


def _zone(timezone_name: str):
    try:
        return ZoneInfo(timezone_name)
    except Exception:
        return timezone.utc


def _parse_payload(payload_json: str) -> dict[str, object]:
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


def _rolling_slope(window: np.ndarray) -> float:
    values = np.asarray(window, dtype=float)
    valid_idx = np.where(~np.isnan(values))[0]
    if len(valid_idx) < 2:
        return float("nan")
    y = values[valid_idx]
    x = np.arange(len(y), dtype=float)
    slope, _ = np.polyfit(x, y, 1)
    return float(slope)


def _clean_value(value: object) -> object:
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        if np.isnan(value):
            return None
        return float(value)
    if isinstance(value, float) and np.isnan(value):
        return None
    return value


def _series_or_zeros(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(np.zeros(len(frame)), index=frame.index, dtype=float)
    return pd.to_numeric(frame[column], errors="coerce").fillna(0.0)
