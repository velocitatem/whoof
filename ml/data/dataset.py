from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

import pandas as pd
from sqlalchemy.orm import Session

from ml.data.features import (
    CalendarFeatProvider,
    CalendarFeatures,
    GmailFeatProvider,
    GmailFeatures,
    WhoopFeatProvider,
    WhoopFeatures,
)


@dataclass(slots=True)
class DailyModelRecord:
    date: date
    recovery_score: float | None = None
    sleep_performance: float | None = None
    sleep_hours: float | None = None
    workout_strain: float = 0.0
    workout_count: int = 0
    resting_hr: float | None = None
    hrv_rmssd: float | None = None
    calendar_minutes: int = 0
    calendar_late_meetings: int = 0
    calendar_early_meetings: int = 0
    calendar_back_to_back_count: int = 0
    calendar_focus_block_minutes: int = 12 * 60
    calendar_meeting_count: int = 0
    email_critical_count: int = 0
    email_average_sent: int = 0
    email_incoming_count: int = 0
    email_after_hours_count: int = 0
    email_thread_count: int = 0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def build_daily_records(session: Session, timezone_name: str) -> list[DailyModelRecord]:
    whoop = WhoopFeatProvider().build(session, timezone_name)
    calendar = CalendarFeatProvider().build(session, timezone_name)
    gmail = GmailFeatProvider().build(session, timezone_name)

    all_dates = sorted(set(whoop) | set(calendar) | set(gmail))
    records: list[DailyModelRecord] = []

    for day in all_dates:
        whoop_features = whoop.get(day, WhoopFeatures())
        calendar_features = calendar.get(day, CalendarFeatures())
        gmail_features = gmail.get(day, GmailFeatures())
        records.append(
            DailyModelRecord(
                date=day,
                recovery_score=whoop_features.recovery_score,
                sleep_performance=whoop_features.sleep_performance,
                sleep_hours=whoop_features.sleep_hours,
                workout_strain=whoop_features.workout_strain,
                workout_count=whoop_features.workout_count,
                resting_hr=whoop_features.resting_hr,
                hrv_rmssd=whoop_features.hrv_rmssd,
                calendar_minutes=calendar_features.calendar_minutes,
                calendar_late_meetings=calendar_features.late_meetings,
                calendar_early_meetings=calendar_features.early_meetings,
                calendar_back_to_back_count=calendar_features.back_to_back_count,
                calendar_focus_block_minutes=calendar_features.longest_focus_block_minutes,
                calendar_meeting_count=calendar_features.meeting_count,
                email_critical_count=gmail_features.critical_emails,
                email_average_sent=gmail_features.average_sent,
                email_incoming_count=gmail_features.incoming_count,
                email_after_hours_count=gmail_features.after_hours_count,
                email_thread_count=gmail_features.thread_count,
            )
        )

    return records


def records_to_frame(records: list[DailyModelRecord]) -> pd.DataFrame:
    if not records:
        return pd.DataFrame()
    frame = pd.DataFrame([record.to_dict() for record in records])
    return frame.sort_values("date").reset_index(drop=True)


def build_daily_frame(session: Session, timezone_name: str) -> pd.DataFrame:
    records = build_daily_records(session, timezone_name)
    return records_to_frame(records)


def split_train_holdout(
    frame: pd.DataFrame,
    holdout_days: int = 14,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if frame.empty:
        return pd.DataFrame(), pd.DataFrame()
    holdout_days = max(1, int(holdout_days))
    frame = frame.sort_values("date").reset_index(drop=True)
    unique_dates = sorted(frame["date"].unique())
    if len(unique_dates) <= holdout_days:
        return frame.iloc[:0].copy(), frame.copy()

    cutoff = unique_dates[-holdout_days]
    train = frame[frame["date"] < cutoff].copy()
    holdout = frame[frame["date"] >= cutoff].copy()
    return train.reset_index(drop=True), holdout.reset_index(drop=True)
