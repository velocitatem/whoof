from __future__ import annotations

import hashlib
import math
import sys
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[5]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import RidgeCV
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import local_date, utc_now
from app.db.models import DailyFeature, Prediction, PredictionExplanation, RawCalendarEvent
from app.db.repository import (
    active_model,
    create_model_registry_row,
    explanations_for_prediction,
    get_sync_state,
    predictions_for_latest_batch,
    set_sync_state,
)
from alveslib.types import DriverAttribution

from ml.models.explain import (
    build_actionable_insights,
    confidence_band,
    detect_segments,
    label_trends,
    template_insight,
)

MODEL_NAME = "recovery_forecast"


def _local_today(settings: Settings) -> date:
    try:
        tz = ZoneInfo(settings.timezone)
    except Exception:
        tz = timezone.utc
    return utc_now().astimezone(tz).date()


def _last_observation_date(history: pd.DataFrame, settings: Settings) -> date:
    if history.empty:
        raise RuntimeError("No daily_features rows available for forecasting")
    rs = pd.to_numeric(history["recovery_score"], errors="coerce")
    has_rec = history.loc[rs.notna() & np.isfinite(rs), "date"]
    if has_rec.empty:
        raise RuntimeError("No recovery scores available for forecasting")
    last_obs = has_rec.max()
    return min(last_obs, _local_today(settings))


def _make_recovery_estimator(n_train: int) -> GradientBoostingRegressor:
    min_leaf = max(14, (3 * n_train) // 20)
    return GradientBoostingRegressor(
        loss="squared_error",
        n_estimators=200,
        max_depth=2,
        learning_rate=0.04,
        min_samples_leaf=min_leaf,
        subsample=0.65,
        max_features=0.45,
        validation_fraction=0.22,
        n_iter_no_change=10,
        tol=1e-3,
        random_state=42,
    )


def _fit_ridge_cv_ts(x_train: np.ndarray, y_train: np.ndarray) -> RidgeCV:
    n = len(y_train)
    if n < 45:
        alphas = np.array([0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
        return RidgeCV(alphas=alphas, cv=None).fit(x_train, y_train)
    n_splits = min(5, max(3, n // 28))
    cv = TimeSeriesSplit(n_splits=n_splits)
    alphas = np.logspace(-0.3, 2.8, 14)
    return RidgeCV(
        alphas=alphas,
        cv=cv,
        scoring="neg_mean_absolute_error",
    ).fit(x_train, y_train)


BASE_FEATURES = [
    "resting_hr",
    "hrv_rmssd",
    "sleep_duration_hours",
    "sleep_consistency",
    "sleep_efficiency",
    "workout_strain_sum",
    "calendar_minutes",
    "calendar_fragmentation",
    "calendar_meetings_after_18",
    "calendar_back_to_back_count",
    "email_incoming_count",
    "email_after_hours_count",
    "email_tfidf_stress",
    "email_tfidf_social",
    "load_3d_avg",
    "recovery_7d_slope",
    "dow_sin",
    "dow_cos",
]


def train_recovery_model(session: Session, settings: Settings) -> dict[str, object]:
    history = _daily_frame(session)
    if history.empty:
        raise RuntimeError("No daily_features rows available for training")

    today = _local_today(settings)
    frame = history[history["date"] <= today].copy()
    if frame.empty:
        raise RuntimeError("No daily_features rows on or before today for training")
    dow = frame["date"].map(lambda d: d.weekday())
    frame["dow_sin"] = np.sin(2 * np.pi * dow / 7)
    frame["dow_cos"] = np.cos(2 * np.pi * dow / 7)
    frame["lag_1"] = frame["recovery_score"].shift(1)
    frame["lag_2"] = frame["recovery_score"].shift(2)
    frame["lag_7"] = frame["recovery_score"].shift(7)
    frame["target"] = frame["recovery_score"].shift(-1)

    feature_columns = BASE_FEATURES + ["lag_1", "lag_2", "lag_7"]
    frame = frame.dropna(subset=["target", "lag_1"]).copy()
    if len(frame) < 30:
        raise RuntimeError("Need at least 30 training rows for recovery model")

    medians: dict[str, float] = {}
    for feature in feature_columns:
        series = pd.to_numeric(frame[feature], errors="coerce")
        median = float(series.median()) if not series.dropna().empty else 0.0
        medians[feature] = median
        frame[feature] = series.fillna(median)

    x = frame[feature_columns].to_numpy(dtype=float)
    y = frame["target"].to_numpy(dtype=float)

    split = max(int(len(frame) * 0.8), 1)
    if split >= len(frame):
        split = len(frame) - 1

    x_train, y_train = x[:split], y[:split]
    x_test, y_test = x[split:], y[split:]

    ridge = _fit_ridge_cv_ts(x_train, y_train)
    gbr = _make_recovery_estimator(len(x_train)).fit(x_train, y_train)
    ridge_test_mae = float(mean_absolute_error(y_test, ridge.predict(x_test)))
    gbr_test_mae = float(mean_absolute_error(y_test, gbr.predict(x_test)))
    model = gbr if gbr_test_mae < ridge_test_mae else ridge
    model_kind = "gbr" if gbr_test_mae < ridge_test_mae else "ridge"

    train_pred = model.predict(x_train)
    test_pred = model.predict(x_test)

    train_mae = float(mean_absolute_error(y_train, train_pred))
    test_mae = float(mean_absolute_error(y_test, test_pred))
    train_rmse = float(np.sqrt(mean_squared_error(y_train, train_pred)))
    test_rmse = float(np.sqrt(mean_squared_error(y_test, test_pred)))
    residual_std = (
        float(np.std(y_test - test_pred)) if len(y_test) > 1 else max(test_mae, 1e-6)
    )
    train_r2 = float(r2_score(y_train, train_pred)) if len(y_train) >= 2 else None
    test_r2 = float(r2_score(y_test, test_pred)) if len(y_test) >= 2 else None

    feature_stds: dict[str, float] = {}
    for c in feature_columns:
        s = float(pd.to_numeric(frame[c], errors="coerce").std())
        feature_stds[c] = s if np.isfinite(s) and s > 1e-9 else 1.0
    explain_scale = float(np.std(y_train)) if len(y_train) > 1 else 12.0

    metrics = {
        "model_kind": model_kind,
        "ridge_holdout_mae": ridge_test_mae,
        "gbr_holdout_mae": gbr_test_mae,
        "train_mae": train_mae,
        "test_mae": test_mae,
        "train_rmse": train_rmse,
        "test_rmse": test_rmse,
        "train_r2": train_r2,
        "test_r2": test_r2,
        "residual_std": residual_std,
        "rows": float(len(frame)),
        "train_rows": float(len(y_train)),
        "test_rows": float(len(y_test)),
    }

    version = utc_now().strftime("%Y%m%d%H%M%S")
    artifact_path = settings.models_dir / f"{MODEL_NAME}_{version}.joblib"
    weekday_fallbacks = _weekday_fallbacks(frame, feature_columns, medians)
    base_artifact = {
        "kind": model_kind,
        "model": model,
        "feature_columns": feature_columns,
        "medians": medians,
        "weekday_fallbacks": weekday_fallbacks,
        "trained_until": str(frame["date"].max()),
        "residual_mae": test_mae,
        "residual_std": residual_std,
    }
    if model_kind == "gbr":
        artifact = {
            **base_artifact,
            "feature_stds": feature_stds,
            "feature_importances": model.feature_importances_.tolist(),
            "explain_scale": explain_scale,
        }
    else:
        artifact = base_artifact
    joblib.dump(artifact, artifact_path)

    model_row = create_model_registry_row(
        session,
        model_name=MODEL_NAME,
        model_version=version,
        artifact_path=str(artifact_path),
        metrics=metrics,
    )
    set_sync_state(session, "model.recovery.last_trained_at", utc_now().isoformat())

    return {
        "model_id": model_row.id,
        "model_name": MODEL_NAME,
        "model_version": version,
        "artifact_path": str(artifact_path),
        "metrics": metrics,
    }


def should_retrain(session: Session, settings: Settings) -> bool:
    last_trained_raw = get_sync_state(session, "model.recovery.last_trained_at")
    if not last_trained_raw:
        return True
    try:
        last_trained = datetime.fromisoformat(last_trained_raw)
    except ValueError:
        return True
    if last_trained.tzinfo is None:
        last_trained = last_trained.replace(tzinfo=timezone.utc)
    return utc_now() - last_trained >= timedelta(days=settings.retrain_every_days)


def generate_prediction_batch(
    session: Session,
    settings: Settings,
    *,
    days: int,
) -> dict[str, object]:
    model_row = active_model(session, MODEL_NAME)
    if model_row is None or not Path(model_row.artifact_path).exists():
        train_recovery_model(session, settings)
        model_row = active_model(session, MODEL_NAME)
        if model_row is None:
            raise RuntimeError("Could not activate recovery model")

    artifact = joblib.load(model_row.artifact_path)
    model: Any = artifact["model"]
    feature_columns: list[str] = artifact["feature_columns"]
    medians: dict[str, float] = artifact["medians"]
    residual_mae = float(artifact.get("residual_mae", 8.0))
    residual_std = float(artifact.get("residual_std", residual_mae))

    if "dow_sin" not in feature_columns or "dow_cos" not in feature_columns:
        train_recovery_model(session, settings)
        model_row = active_model(session, MODEL_NAME)
        if model_row is None:
            raise RuntimeError("Could not activate recovery model")
        artifact = joblib.load(model_row.artifact_path)
        model = artifact["model"]
        feature_columns = artifact["feature_columns"]
        medians = artifact["medians"]
        residual_mae = float(artifact.get("residual_mae", 8.0))
        residual_std = float(artifact.get("residual_std", residual_mae))

    history = _daily_frame(session)
    if history.empty:
        raise RuntimeError("No daily_features rows available for forecasting")

    history = history.sort_values("date").reset_index(drop=True)
    last_date = _last_observation_date(history, settings)
    history_obs = history[history["date"] <= last_date].copy()
    recovery_series = pd.to_numeric(history_obs["recovery_score"], errors="coerce")
    recent_recovery = [float(x) for x in recovery_series if np.isfinite(x)]
    if not recent_recovery:
        raise RuntimeError("No recovery scores available for forecasting")

    future_calendar = _future_calendar_map(session, settings, last_date, days)
    fallback = _feature_fallback(history_obs, feature_columns, medians)
    raw_wf = artifact.get("weekday_fallbacks") or {}
    weekday_fallbacks: dict[int, dict[str, float]] = {}
    for key, wfd in raw_wf.items():
        ki = int(key) if not isinstance(key, int) else key
        weekday_fallbacks[ki] = dict(wfd)
    if len(weekday_fallbacks) < 7:
        weekday_fallbacks = _weekday_fallbacks(history_obs, feature_columns, medians)

    seed = int.from_bytes(
        hashlib.sha256(
            f"{last_date.isoformat()}|{model_row.model_version}".encode()
        ).digest()[:8],
        "little",
    )
    rng = np.random.default_rng(seed)

    generated_at = utc_now()
    session.execute(delete(Prediction))

    prediction_rows: list[Prediction] = []
    preds: list[float] = []

    for horizon in range(1, days + 1):
        target_date = last_date + timedelta(days=horizon)
        dow = int(target_date.weekday())
        feature_values = dict(fallback)
        wf = weekday_fallbacks.get(dow)
        if wf:
            for k, v in wf.items():
                if not str(k).startswith("lag_"):
                    feature_values[k] = v
        feature_values["dow_sin"] = math.sin(2 * math.pi * dow / 7)
        feature_values["dow_cos"] = math.cos(2 * math.pi * dow / 7)
        feature_values.update(future_calendar.get(target_date, {}))

        lag_1 = recent_recovery[-1]
        lag_2 = (
            recent_recovery[-2] if len(recent_recovery) >= 2 else recent_recovery[-1]
        )
        lag_7 = (
            recent_recovery[-7]
            if len(recent_recovery) >= 7
            else float(np.mean(recent_recovery))
        )
        feature_values["lag_1"] = lag_1
        feature_values["lag_2"] = lag_2
        feature_values["lag_7"] = lag_7

        x_row = np.array(
            [
                _safe_float(feature_values.get(column), medians.get(column, 0.0))
                for column in feature_columns
            ],
            dtype=float,
        )

        raw_pred = float(model.predict([x_row])[0])
        noise = float(
            rng.normal(
                0.0,
                residual_std * min(horizon / max(days, 1), 1.0),
            )
        )
        prediction_value = max(0.0, min(100.0, raw_pred + noise))
        recent_recovery.append(prediction_value)
        preds.append(prediction_value)

        valley_risk = _valley_risk(
            prediction_value=prediction_value,
            valley_threshold=settings.valley_threshold,
            calendar_minutes=_safe_float(feature_values.get("calendar_minutes"), 0.0),
            after_hours_meetings=_safe_float(
                feature_values.get("calendar_meetings_after_18"), 0.0
            ),
            after_hours_email=_safe_float(
                feature_values.get("email_after_hours_count"), 0.0
            ),
        )
        risk_level = _risk_level(valley_risk)
        lo, hi = confidence_band(prediction_value, residual_mae)

        prediction_row = Prediction(
            target_date=target_date,
            horizon_days=horizon,
            model_name=model_row.model_name,
            model_version=model_row.model_version,
            predicted_recovery=prediction_value,
            valley_risk=valley_risk,
            risk_level=risk_level,
            trend_label="stable",
            confidence_lower=lo,
            confidence_upper=hi,
            generated_at=generated_at,
        )

        explanations = _build_explanations(
            model=model,
            artifact=artifact,
            feature_columns=feature_columns,
            feature_values=feature_values,
            medians=medians,
            valley_risk=valley_risk,
        )
        for rank, item in enumerate(explanations, start=1):
            prediction_row.explanations.append(
                PredictionExplanation(
                    rank=rank,
                    feature_name=item["feature_name"],
                    contribution=item["contribution"],
                    direction=item["direction"],
                    rationale=item["rationale"],
                    insight_text=item.get("insight_text"),
                )
            )

        prediction_rows.append(prediction_row)

    trend_ann = label_trends(preds)
    for row, ann in zip(prediction_rows, trend_ann, strict=False):
        row.trend_label = ann.label

    session.add_all(prediction_rows)
    session.flush()

    return {
        "generated_at": generated_at.isoformat(),
        "model_name": model_row.model_name,
        "model_version": model_row.model_version,
        "count": len(prediction_rows),
    }


def forecast_insights(
    session: Session,
    settings: Settings,
    *,
    days: int,
) -> dict[str, object]:
    preds = predictions_for_latest_batch(session, days)
    if not preds:
        return {"items": []}
    scores = [float(p.predicted_recovery) for p in preds]
    dates = [p.target_date for p in preds]
    driver_rows: list[list[DriverAttribution]] = []
    for p in preds:
        exs = explanations_for_prediction(session, p.id)
        driver_rows.append(
            [
                DriverAttribution(
                    feature_name=e.feature_name,
                    contribution=float(e.contribution),
                    direction=e.direction if e.direction in ("up", "down") else "up",
                    rationale=e.rationale,
                    insight_text=e.insight_text,
                )
                for e in exs
            ]
        )
    hist = _daily_frame(session)
    try:
        anchor = _last_observation_date(hist, settings)
    except RuntimeError:
        anchor = dates[0]
    segments = detect_segments(dates, scores, driver_rows)
    items = build_actionable_insights(
        anchor_date=anchor,
        target_dates=dates,
        scores=scores,
        segments=segments,
    )
    return {"items": [asdict(i) for i in items]}


def _daily_frame(session: Session) -> pd.DataFrame:
    stmt = select(DailyFeature).order_by(DailyFeature.date.asc())
    rows = list(session.scalars(stmt))
    if not rows:
        return pd.DataFrame()

    cols = [
        "recovery_score",
        "resting_hr",
        "hrv_rmssd",
        "sleep_duration_hours",
        "sleep_consistency",
        "sleep_efficiency",
        "workout_strain_sum",
        "calendar_minutes",
        "calendar_fragmentation",
        "calendar_meetings_after_18",
        "calendar_back_to_back_count",
        "email_incoming_count",
        "email_after_hours_count",
        "email_tfidf_stress",
        "email_tfidf_social",
        "load_3d_avg",
        "recovery_7d_slope",
    ]
    payload = []
    for row in rows:
        item = {"date": row.date}
        for c in cols:
            item[c] = getattr(row, c, None)
        payload.append(item)
    return pd.DataFrame(payload)


def _feature_fallback(
    history: pd.DataFrame,
    feature_columns: list[str],
    medians: dict[str, float],
) -> dict[str, float]:
    last_dow = int(history["date"].iloc[-1].weekday()) if len(history) else 0
    fallback: dict[str, float] = {}
    for column in feature_columns:
        if column.startswith("lag_"):
            continue
        if column == "dow_sin":
            fallback[column] = math.sin(2 * math.pi * last_dow / 7)
            continue
        if column == "dow_cos":
            fallback[column] = math.cos(2 * math.pi * last_dow / 7)
            continue
        if column in history.columns:
            series = pd.to_numeric(history[column], errors="coerce")
            value = (
                float(series.tail(7).mean()) if not series.dropna().empty else np.nan
            )
            if np.isnan(value):
                value = medians.get(column, 0.0)
            fallback[column] = value
        else:
            fallback[column] = medians.get(column, 0.0)
    return fallback


def _weekday_fallbacks(
    history: pd.DataFrame,
    feature_columns: list[str],
    medians: dict[str, float],
) -> dict[int, dict[str, float]]:
    exog = [
        c
        for c in feature_columns
        if not c.startswith("lag_") and c not in ("dow_sin", "dow_cos")
    ]
    out: dict[int, dict[str, float]] = {}
    for w in range(7):
        subset = history[history["date"].map(lambda d: d.weekday() == w)]
        row: dict[str, float] = {
            "dow_sin": math.sin(2 * math.pi * w / 7),
            "dow_cos": math.cos(2 * math.pi * w / 7),
        }
        for col in exog:
            if col in subset.columns:
                s = pd.to_numeric(subset[col], errors="coerce")
                val = float(s.median()) if not s.dropna().empty else float("nan")
            else:
                val = float("nan")
            if np.isnan(val):
                gs = (
                    pd.to_numeric(history[col], errors="coerce")
                    if col in history.columns
                    else pd.Series(dtype=float)
                )
                val = (
                    float(gs.tail(7).mean())
                    if not gs.dropna().empty
                    else medians.get(col, 0.0)
                )
                if np.isnan(val):
                    val = medians.get(col, 0.0)
            row[col] = val
        out[w] = row
    return out


def _future_calendar_map(
    session: Session,
    settings: Settings,
    from_date: date,
    days: int,
) -> dict[date, dict[str, float]]:
    try:
        tz = ZoneInfo(settings.timezone)
    except Exception:
        tz = timezone.utc
    upper_date = from_date + timedelta(days=days)
    start_dt = datetime.combine(
        from_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
    )
    end_dt = datetime.combine(upper_date, datetime.max.time(), tzinfo=timezone.utc)

    stmt = (
        select(RawCalendarEvent)
        .where(RawCalendarEvent.status != "cancelled")
        .where(RawCalendarEvent.start_at.is_not(None))
        .where(RawCalendarEvent.start_at >= start_dt)
        .where(RawCalendarEvent.start_at <= end_dt)
    )
    events = list(session.scalars(stmt))
    if not events:
        return {}

    by_day: dict[date, dict[str, float]] = {}
    for event in events:
        if event.start_at is None:
            continue
        target_date = local_date(event.start_at, settings.timezone)
        if target_date is None:
            continue
        info = by_day.setdefault(
            target_date,
            {
                "calendar_minutes": 0.0,
                "calendar_meetings_after_18": 0.0,
                "calendar_fragmentation": 0.0,
                "calendar_event_count": 0.0,
                "calendar_back_to_back_count": 0.0,
            },
        )
        end_at = (
            event.end_at
            if event.end_at and event.end_at > event.start_at
            else event.start_at + timedelta(minutes=30)
        )
        minutes = max(int((end_at - event.start_at).total_seconds() // 60), 0)
        info["calendar_minutes"] += minutes
        info["calendar_event_count"] += 1
        start_local = event.start_at.astimezone(tz)
        if start_local.hour >= 18:
            info["calendar_meetings_after_18"] += 1

    for item in by_day.values():
        minutes = item.get("calendar_minutes", 0.0)
        event_count = item.get("calendar_event_count", 0.0)
        item["calendar_fragmentation"] = event_count / max(minutes / 60.0, 1.0)

    return by_day


def _safe_float(value: object, default: float) -> float:
    if value is None:
        return default
    try:
        cast_value = float(value)
    except (TypeError, ValueError):
        return default
    if np.isnan(cast_value):
        return default
    return cast_value


def _valley_risk(
    *,
    prediction_value: float,
    valley_threshold: float,
    calendar_minutes: float,
    after_hours_meetings: float,
    after_hours_email: float,
) -> float:
    recovery_pressure = (valley_threshold - prediction_value) / 8.0
    calendar_pressure = max(calendar_minutes - 180.0, 0.0) / 180.0
    after_hours_pressure = after_hours_meetings * 0.25 + after_hours_email * 0.08
    raw = recovery_pressure + calendar_pressure + after_hours_pressure
    return float(1.0 / (1.0 + np.exp(-raw)))


def _risk_level(valley_risk: float) -> str:
    if valley_risk >= 0.66:
        return "high"
    if valley_risk >= 0.4:
        return "medium"
    return "low"


def _build_explanations(
    *,
    model: Any,
    artifact: dict[str, Any],
    feature_columns: list[str],
    feature_values: dict[str, float],
    medians: dict[str, float],
    valley_risk: float,
) -> list[dict[str, object]]:
    contributions: list[dict[str, object]] = []
    coef = getattr(model, "coef_", None)
    coef_arr = np.asarray(coef) if coef is not None else None
    linear = (
        coef_arr is not None
        and coef_arr.ndim == 1
        and coef_arr.size == len(feature_columns)
    )

    if linear:
        coefficients = coef_arr
        for index, feature_name in enumerate(feature_columns):
            feature_value = _safe_float(
                feature_values.get(feature_name), medians.get(feature_name, 0.0)
            )
            contribution = float(
                coefficients[index]
                * (feature_value - medians.get(feature_name, 0.0))
            )
            if abs(contribution) < 0.01:
                continue
            direction = "up" if contribution > 0 else "down"
            insight = template_insight(
                feature_name=feature_name,
                contribution=contribution,
                direction=direction,
                valley_risk=valley_risk,
            )
            contributions.append(
                {
                    "feature_name": feature_name,
                    "contribution": contribution,
                    "direction": direction,
                    "rationale": insight,
                    "insight_text": insight,
                }
            )
    else:
        imp = getattr(model, "feature_importances_", None)
        if imp is None:
            imp = artifact.get("feature_importances", [])
        imp = np.asarray(imp, dtype=float)
        if imp.size != len(feature_columns):
            imp = np.ones(len(feature_columns), dtype=float) / max(
                len(feature_columns), 1
            )
        st = artifact.get("feature_stds") or {}
        scale = float(artifact.get("explain_scale", 15.0))
        for index, feature_name in enumerate(feature_columns):
            feature_value = _safe_float(
                feature_values.get(feature_name), medians.get(feature_name, 0.0)
            )
            med = medians.get(feature_name, 0.0)
            sigma = float(st.get(feature_name, 1.0))
            z = (feature_value - med) / (sigma + 1e-9)
            contribution = float(imp[index] * z * scale)
            if abs(contribution) < 0.01:
                continue
            direction = "up" if contribution > 0 else "down"
            insight = template_insight(
                feature_name=feature_name,
                contribution=contribution,
                direction=direction,
                valley_risk=valley_risk,
            )
            contributions.append(
                {
                    "feature_name": feature_name,
                    "contribution": contribution,
                    "direction": direction,
                    "rationale": insight,
                    "insight_text": insight,
                }
            )

    contributions.sort(key=lambda item: abs(float(item["contribution"])), reverse=True)
    return contributions[:5]
