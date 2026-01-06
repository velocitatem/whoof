# Streamlit WHOOP dashboard: upload a WHOOP data export (.zip) containing:
#   physiological_cycles.csv, sleeps.csv, workouts.csv, journal_entries.csv
#
# Run:
#   pip install streamlit pandas numpy plotly scipy requests
#   streamlit run app.py

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, List

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from scipy import stats
from scipy.signal import find_peaks
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX


# ----------------------------
# Utilities
# ----------------------------

REQUIRED_FILES = {
    "physiological_cycles.csv",
    "sleeps.csv",
    "workouts.csv",
    "journal_entries.csv",
}

TIME_COLS_CYCLES = ["Cycle start time", "Cycle end time"]
TIME_COLS_SLEEPS = ["Sleep onset", "Wake onset"]
TIME_COLS_WORKOUTS = ["Workout start time", "Workout end time"]
TIME_COLS_JOURNAL = ["Cycle start time", "Cycle end time"]


def _read_csv_from_zip(zf: zipfile.ZipFile, name: str) -> pd.DataFrame:
    with zf.open(name) as f:
        # WHOOP exports are generally UTF-8; this keeps it simple.
        return pd.read_csv(f)


def _safe_to_datetime(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, errors="coerce", utc=True)


def _date_local_from_utc(ts_utc: pd.Series, timezone_series: Optional[pd.Series]) -> pd.Series:
    """
    WHOOP provides 'Cycle timezone' etc. as strings like 'Europe/Madrid'.
    For simplicity and robustness, we:
      - parse times as UTC
      - convert to local timezone if a valid tz name exists (per row)
    If tz names are missing or invalid, we fall back to UTC date.
    """
    if timezone_series is None:
        return ts_utc.dt.date

    # If there are multiple tz values, pick the most common and apply globally for consistency.
    tz = None
    try:
        tz = timezone_series.dropna().astype(str).value_counts().index[0]
    except Exception:
        tz = None

    if tz:
        try:
            return ts_utc.dt.tz_convert(tz).dt.date
        except Exception:
            return ts_utc.dt.date
    return ts_utc.dt.date


def _coerce_numeric(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for c in out.columns:
        if c in ("Cycle timezone", "Sleep timezone", "Workout timezone", "Notes", "Question text", "Activity name"):
            continue
        # Attempt numeric conversion where reasonable.
        if out[c].dtype == object:
            out[c] = pd.to_numeric(out[c], errors="ignore")
    return out


def _clip_outliers(s: pd.Series, p_low=0.01, p_high=0.99) -> pd.Series:
    if s.dropna().empty:
        return s
    lo, hi = s.quantile(p_low), s.quantile(p_high)
    return s.clip(lo, hi)


def _pretty_metric(value: float, kind: str = "float") -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    if kind == "pct":
        return f"{value:.1f}%"
    if kind == "int":
        return f"{int(round(value))}"
    if kind == "mins":
        return f"{value:.0f} min"
    if kind == "hours":
        return f"{value:.2f} h"
    return f"{value:.2f}"


def _minutes_to_hours(m: float) -> float:
    return float(m) / 60.0 if pd.notna(m) else np.nan


def _try_get(df: pd.DataFrame, col: str) -> Optional[pd.Series]:
    return df[col] if col in df.columns else None


# ----------------------------
# External data fetchers
# ----------------------------

@st.cache_data(show_spinner=False, ttl=86400)
def fetch_solar_daily(lat: float, lon: float, start_date: pd.Timestamp, end_date: pd.Timestamp) -> pd.DataFrame:
    """
    Fetch daily solar/daylight data from sunrise-sunset.org API.
    Returns daylight duration, solar noon, and day-to-day changes.
    """
    import requests

    dates = pd.date_range(start_date, end_date, freq="D")
    rows = []

    for d in dates:
        try:
            url = "https://api.sunrise-sunset.org/json"
            params = {
                "lat": lat,
                "lng": lon,
                "date": d.strftime("%Y-%m-%d"),
                "formatted": 0,
            }
            r = requests.get(url, params=params, timeout=10)
            r.raise_for_status()
            res = r.json()["results"]

            sunrise = pd.to_datetime(res["sunrise"], utc=True)
            sunset = pd.to_datetime(res["sunset"], utc=True)
            solar_noon = pd.to_datetime(res["solar_noon"], utc=True)

            rows.append({
                "cycle_date": d,
                "L: daylight_minutes": (sunset - sunrise).total_seconds() / 60,
                "L: solar_noon_hour": solar_noon.hour + solar_noon.minute / 60,
            })
        except Exception:
            rows.append({
                "cycle_date": d,
                "L: daylight_minutes": np.nan,
                "L: solar_noon_hour": np.nan,
            })

    df = pd.DataFrame(rows)
    df["L: daylight_change_1d"] = df["L: daylight_minutes"].diff()
    df["L: daylight_change_7d"] = df["L: daylight_minutes"].diff(7)
    return df




def calculate_moon_phase(dates: pd.DatetimeIndex) -> pd.DataFrame:
    """
    Calculate moon illumination percentage using astronomical formula.
    No external API needed.
    """
    rows = []

    for d in dates:
        jd = d.to_julian_date()
        T = (jd - 2451545.0) / 36525.0

        M = 134.963 + 477198.867 * T
        M = M % 360

        phase = (1 - np.cos(np.radians(M))) / 2

        is_full_moon = abs(phase - 1.0) < 0.15

        rows.append({
            "cycle_date": pd.Timestamp(d.date()),
            "M: illumination": phase * 100,
            "M: full_moon_window": float(is_full_moon),
        })

    return pd.DataFrame(rows)


def add_calendar_features(df: pd.DataFrame, date_col: str = "cycle_date") -> pd.DataFrame:
    """
    Add calendar-based stress proxy features.
    No external data needed.
    """
    out = df.copy()

    out["C: iso_week"] = out[date_col].dt.isocalendar().week
    out["C: day_of_week"] = out[date_col].dt.dayofweek
    out["C: month_end"] = (out[date_col].dt.day >= 28).astype(float)

    out["C: quarter_end"] = (
        ((out[date_col].dt.month % 3 == 0) & (out[date_col].dt.day >= 28))
    ).astype(float)

    out["C: weekend"] = (out[date_col].dt.dayofweek >= 5).astype(float)

    return out


@st.cache_data(show_spinner=False, ttl=86400)
def fetch_open_meteo_daily(lat: float, lon: float, start_date: str, end_date: str) -> pd.DataFrame:
    """
    Fetch historical daily weather from Open-Meteo archive API.
    No API key required. Returns temperature, precipitation, wind, clouds.
    """
    import requests

    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "timezone": "UTC",
        "daily": ",".join([
            "temperature_2m_mean",
            "temperature_2m_max",
            "temperature_2m_min",
            "precipitation_sum",
            "rain_sum",
            "snowfall_sum",
            "wind_speed_10m_max",
            "cloud_cover_mean",
        ]),
    }

    try:
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        j = r.json()
        daily = j.get("daily", {})

        if not daily or "time" not in daily:
            return pd.DataFrame()

        out = pd.DataFrame(daily)
        out = out.rename(columns={"time": "cycle_date"})
        out["cycle_date"] = pd.to_datetime(out["cycle_date"])

        rename_cols = {c: f"W: {c}" for c in out.columns if c != "cycle_date"}
        out = out.rename(columns=rename_cols)
        return out
    except Exception:
        return pd.DataFrame()


def add_seasonality_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add seasonality and rolling baseline features.
    Includes sin/cos encoding for yearly cycles and recovery change signals.
    """
    out = df.copy()
    d = out["cycle_date"]

    out["F: dow"] = d.dt.dayofweek
    out["F: month"] = d.dt.month
    out["F: doy"] = d.dt.dayofyear

    out["F: doy_sin"] = np.sin(2 * np.pi * out["F: doy"] / 365.25)
    out["F: doy_cos"] = np.cos(2 * np.pi * out["F: doy"] / 365.25)

    # Rolling baselines for key metrics
    for col in ["Recovery score %", "Resting heart rate (bpm)", "Heart rate variability (ms)", "Total sleep time (h)", "Day Strain"]:
        if col in out.columns:
            out[f"F: {col} 14d_avg"] = out[col].rolling(14, min_periods=7).mean()
            out[f"F: {col} 14d_std"] = out[col].rolling(14, min_periods=7).std()

    # Recovery change signals
    if "Recovery score %" in out.columns:
        out["F: Recovery 1d_change"] = out["Recovery score %"].diff(1)
        out["F: Recovery 7d_change"] = out["Recovery score %"].diff(7)

    return out


def add_holiday_feature(df: pd.DataFrame, country_code: str, subdiv: Optional[str] = None) -> pd.DataFrame:
    """
    Add public holidays flag using the holidays package.
    No API key required.
    """
    out = df.copy()

    try:
        import holidays as holidays_lib
    except ImportError:
        out["F: is_holiday"] = np.nan
        return out

    years = sorted(set(out["cycle_date"].dt.year.dropna().astype(int).tolist()))

    try:
        hcal = holidays_lib.country_holidays(country_code, subdiv=subdiv, years=years)
        out["F: is_holiday"] = out["cycle_date"].dt.date.apply(lambda x: 1 if x in hcal else 0)
    except Exception:
        out["F: is_holiday"] = np.nan

    return out


def seasonal_expected_recovery(df: pd.DataFrame) -> pd.Series:
    """
    Calculate seasonal baseline: average recovery by day-of-year, smoothed.
    Uses only Recovery and date (no data leakage).
    """
    if "Recovery score %" not in df.columns:
        return pd.Series(index=df.index, dtype=float)

    tmp = df[["cycle_date", "Recovery score %"]].dropna().copy()
    if tmp.empty:
        return pd.Series(index=df.index, dtype=float)

    tmp["doy"] = tmp["cycle_date"].dt.dayofyear
    doy_mean = tmp.groupby("doy")["Recovery score %"].mean()

    baseline = df["cycle_date"].dt.dayofyear.map(doy_mean).astype(float)
    baseline = baseline.rolling(7, min_periods=3, center=True).mean()
    return baseline


def standardized_linear_driver_ranking(df: pd.DataFrame, target: str, feature_cols: List[str]) -> pd.DataFrame:
    """
    Lightweight standardized linear regression for driver ranking.
    Returns standardized coefficients as proxy for feature importance.
    Not causal - correlation-based ranking only.
    """
    d = df[feature_cols + [target]].copy()
    d = d.replace([np.inf, -np.inf], np.nan).dropna()

    if len(d) < 40:
        return pd.DataFrame()

    X = d[feature_cols].astype(float).to_numpy()
    y = d[target].astype(float).to_numpy()

    X_mean = X.mean(axis=0)
    X_std = X.std(axis=0)
    X_std[X_std == 0] = 1.0
    Xs = (X - X_mean) / X_std

    y_mean = y.mean()
    y_std = y.std()
    if y_std == 0:
        return pd.DataFrame()
    ys = (y - y_mean) / y_std

    lam = 1.0
    XtX = Xs.T @ Xs
    beta = np.linalg.solve(XtX + lam * np.eye(XtX.shape[0]), Xs.T @ ys)

    out = pd.DataFrame({
        "Feature": feature_cols,
        "Coefficient": beta,
        "Abs_Coefficient": np.abs(beta),
    }).sort_values("Abs_Coefficient", ascending=False)

    return out


def detect_recovery_cycles(df: pd.DataFrame, smooth_window: int = 7, prominence: float = 3.0) -> Dict:
    """
    Detect peaks and valleys in smoothed recovery data to identify cycles.
    Uses scipy.signal.find_peaks on smoothed recovery and inverted recovery.

    Returns dict with:
    - peak_indices: array of peak positions
    - valley_indices: array of valley positions
    - peak_dates: dates of peaks
    - valley_dates: dates of valleys
    - cycle_lengths: days between successive valleys
    """
    if "Recovery score %" not in df.columns:
        return {}

    data = df[["cycle_date", "Recovery score %"]].dropna().copy()
    if len(data) < 14:
        return {}

    smoothed = data["Recovery score %"].rolling(smooth_window, min_periods=3, center=True).mean()
    smoothed = smoothed.dropna()

    if len(smoothed) < 14:
        return {}

    peaks, peak_props = find_peaks(smoothed.values, prominence=prominence, distance=3)
    valleys, valley_props = find_peaks(-smoothed.values, prominence=prominence, distance=3)

    result = {
        "peak_indices": peaks,
        "valley_indices": valleys,
        "peak_dates": data.iloc[peaks]["cycle_date"].values if len(peaks) > 0 else np.array([]),
        "valley_dates": data.iloc[valleys]["cycle_date"].values if len(valleys) > 0 else np.array([]),
        "peak_values": smoothed.iloc[peaks].values if len(peaks) > 0 else np.array([]),
        "valley_values": smoothed.iloc[valleys].values if len(valleys) > 0 else np.array([]),
        "smoothed": smoothed,
        "dates": data["cycle_date"].values,
    }

    # Calculate cycle lengths (valley to valley)
    if len(valleys) > 1:
        cycle_lengths = []
        for i in range(len(valleys) - 1):
            days_diff = (pd.Timestamp(result["valley_dates"][i+1]) - pd.Timestamp(result["valley_dates"][i])).days
            cycle_lengths.append(days_diff)
        result["cycle_lengths"] = np.array(cycle_lengths)
    else:
        result["cycle_lengths"] = np.array([])

    return result


def forecast_recovery(df: pd.DataFrame, forecast_days: int = 14) -> Dict:
    """
    Forecast recovery score 7-day moving average using exponential smoothing.

    Returns dict with:
    - forecast_dates: array of future dates
    - forecast_values: predicted 7-day avg recovery values
    - lower_conf: lower confidence bound
    - upper_conf: upper confidence bound
    - trend: 'improving', 'declining', or 'stable'
    - insights: list of insight messages
    - volatility: recent volatility measure
    """
    if "Recovery score %" not in df.columns or "cycle_date" not in df.columns:
        return {}

    data = df[["cycle_date", "Recovery score %"]].dropna().copy()
    if len(data) < 30:
        return {"error": "Need at least 30 days of data for reliable forecasting"}

    # Use last 90 days for training (or all if less)
    train_data = data.tail(min(90, len(data))).copy()
    train_data = train_data.sort_values("cycle_date").reset_index(drop=True)

    # Calculate 7-day moving average
    train_data["Recovery_7d_avg"] = train_data["Recovery score %"].rolling(7, min_periods=3).mean()
    train_data = train_data.dropna(subset=["Recovery_7d_avg"])

    if len(train_data) < 21:
        return {"error": "Need at least 21 days of data after smoothing for reliable forecasting"}

    recovery_series = train_data["Recovery_7d_avg"].values

    try:
        # Use Exponential Smoothing with trend
        model = ExponentialSmoothing(
            recovery_series,
            trend='add',
            seasonal=None,
            initialization_method="estimated"
        )
        fitted = model.fit()

        # Generate forecast
        forecast = fitted.forecast(steps=forecast_days)

        # Calculate confidence intervals (approximation using residuals)
        residuals = fitted.fittedvalues - recovery_series
        std_error = np.std(residuals)

        # 95% confidence interval
        z_score = 1.96
        lower_conf = forecast - z_score * std_error
        upper_conf = forecast + z_score * std_error

        # Generate future dates
        last_date = train_data["cycle_date"].iloc[-1]
        forecast_dates = pd.date_range(start=last_date + pd.Timedelta(days=1), periods=forecast_days, freq='D')

        # Analyze trend
        recent_avg = recovery_series[-7:].mean()
        forecast_avg = forecast[:7].mean()
        trend_change = forecast_avg - recent_avg

        if trend_change > 2:
            trend = 'improving'
        elif trend_change < -2:
            trend = 'declining'
        else:
            trend = 'stable'

        # Calculate volatility (on 7-day avg, so naturally lower)
        volatility = np.std(recovery_series[-14:])

        # Generate insights
        insights = []

        # Trend insight
        if trend == 'improving':
            insights.append(f"7-day average recovery trending upward: expected +{abs(trend_change):.1f}% improvement")
        elif trend == 'declining':
            insights.append(f"Warning: 7-day average trending downward by ~{abs(trend_change):.1f}% - consider prioritizing rest and recovery")
        else:
            insights.append(f"7-day average expected to remain stable around {recent_avg:.1f}%")

        # Volatility insight (adjusted thresholds for smoothed data)
        if volatility > 5:
            insights.append(f"Moderate trend volatility (±{volatility:.1f}%) - your recovery pattern is fluctuating")
        elif volatility < 2:
            insights.append(f"Low volatility (±{volatility:.1f}%) - your recovery trend is very consistent")

        # Forecast range insight
        forecast_min = forecast.min()
        forecast_max = forecast.max()
        if forecast_max - forecast_min > 15:
            insights.append(f"Wide prediction range: expect recovery between {forecast_min:.0f}%-{forecast_max:.0f}%")

        # Check for cycle patterns using recent data
        cycles = detect_recovery_cycles(df, smooth_window=7, prominence=2.5)
        if cycles and len(cycles.get("cycle_lengths", [])) > 0:
            avg_cycle = np.mean(cycles["cycle_lengths"])
            valley_dates = cycles.get("valley_dates", [])
            if len(valley_dates) > 0:
                last_valley = pd.Timestamp(valley_dates[-1])
                days_since_valley = (last_date - last_valley).days
                cycle_progress = (days_since_valley / avg_cycle) * 100

                if cycle_progress < 30:
                    insights.append(f"Early in recovery cycle (day {days_since_valley:.0f}/{avg_cycle:.0f}) - building phase")
                elif cycle_progress < 70:
                    insights.append(f"Mid-cycle (day {days_since_valley:.0f}/{avg_cycle:.0f}) - peak performance window")
                else:
                    insights.append(f"Late in cycle (day {days_since_valley:.0f}/{avg_cycle:.0f}) - valley approaching, prioritize recovery")

        # Check if approaching boundaries
        if forecast_min < 40:
            insights.append("Alert: Prediction shows potential for low recovery (<40%) - schedule rest days")
        elif forecast_max > 85:
            insights.append("Opportunity for peak performance days ahead (>85% recovery)")

        return {
            "forecast_dates": forecast_dates.to_numpy(),
            "forecast_values": forecast,
            "lower_conf": lower_conf,
            "upper_conf": upper_conf,
            "trend": trend,
            "insights": insights,
            "volatility": volatility,
            "recent_avg": recent_avg,
            "forecast_avg": forecast_avg,
        }

    except Exception as e:
        return {"error": f"Forecasting failed: {str(e)}"}


# ----------------------------
# Data model / preparation
# ----------------------------

@dataclass
class WhoopData:
    cycles: pd.DataFrame
    sleeps: pd.DataFrame
    workouts: pd.DataFrame
    journal: pd.DataFrame
    daily: pd.DataFrame  # merged daily view keyed on cycle date


@st.cache_data(show_spinner=False)
def load_whoop_from_upload(uploaded) -> Tuple[Optional[WhoopData], List[str]]:
    """
    Returns (WhoopData or None, warnings list)
    """
    warnings: List[str] = []

    if uploaded is None:
        return None, warnings

    # Accept zip or a single csv (advanced users); zip is the intended path.
    name = getattr(uploaded, "name", "")
    raw = uploaded.getvalue()

    if name.lower().endswith(".zip"):
        zf = zipfile.ZipFile(io.BytesIO(raw))
        present = set(zf.namelist())
        missing = sorted(list(REQUIRED_FILES - present))
        if missing:
            warnings.append(f"Missing files in ZIP: {', '.join(missing)}. The dashboard will still try to run.")

        def get_csv(fname: str) -> pd.DataFrame:
            if fname in present:
                return _read_csv_from_zip(zf, fname)
            # Empty fallback
            return pd.DataFrame()

        cycles = get_csv("physiological_cycles.csv")
        sleeps = get_csv("sleeps.csv")
        workouts = get_csv("workouts.csv")
        journal = get_csv("journal_entries.csv")

    else:
        warnings.append("Non-ZIP upload detected. Expected WHOOP export .zip; attempting to parse as CSV.")
        df = pd.read_csv(io.BytesIO(raw))
        # Best effort: infer by columns
        cols = set(df.columns)
        if "Recovery score %" in cols:
            cycles = df
            sleeps = pd.DataFrame()
            workouts = pd.DataFrame()
            journal = pd.DataFrame()
        elif "Sleep performance %" in cols or "Sleep onset" in cols or "Sleep start time" in cols:
            sleeps = df
            cycles = pd.DataFrame()
            workouts = pd.DataFrame()
            journal = pd.DataFrame()
        elif "Activity Strain" in cols or "Workout start time" in cols:
            workouts = df
            cycles = pd.DataFrame()
            sleeps = pd.DataFrame()
            journal = pd.DataFrame()
        elif "Question text" in cols:
            journal = df
            cycles = pd.DataFrame()
            sleeps = pd.DataFrame()
            workouts = pd.DataFrame()
        else:
            warnings.append("Could not infer CSV type. Please upload the WHOOP .zip export.")
            return None, warnings

    # Parse datetimes (UTC), then derive a "cycle_date"
    cycles = _coerce_numeric(cycles)
    sleeps = _coerce_numeric(sleeps)
    workouts = _coerce_numeric(workouts)
    journal = _coerce_numeric(journal)

    if not cycles.empty:
        for c in TIME_COLS_CYCLES:
            if c in cycles.columns:
                cycles[c] = _safe_to_datetime(cycles[c])

        cycles["cycle_date"] = _date_local_from_utc(
            cycles["Cycle start time"], _try_get(cycles, "Cycle timezone")
        )
        cycles["cycle_date"] = pd.to_datetime(cycles["cycle_date"])

    if not sleeps.empty:
        for c in TIME_COLS_SLEEPS:
            if c in sleeps.columns:
                sleeps[c] = _safe_to_datetime(sleeps[c])

        # Map sleeps to "sleep_date" based on wake time (common convention)
        if "Wake onset" in sleeps.columns:
            # Try Sleep timezone first, then fall back to Cycle timezone
            tz_col = _try_get(sleeps, "Sleep timezone")
            if tz_col is None:
                tz_col = _try_get(sleeps, "Cycle timezone")
            sleeps["sleep_date"] = _date_local_from_utc(
                sleeps["Wake onset"], tz_col
            )
            sleeps["sleep_date"] = pd.to_datetime(sleeps["sleep_date"])

    if not workouts.empty:
        for c in TIME_COLS_WORKOUTS:
            if c in workouts.columns:
                workouts[c] = _safe_to_datetime(workouts[c])

        if "Workout start time" in workouts.columns:
            workouts["workout_date"] = _date_local_from_utc(
                workouts["Workout start time"], _try_get(workouts, "Workout timezone")
            )
            workouts["workout_date"] = pd.to_datetime(workouts["workout_date"])

    if not journal.empty:
        for c in TIME_COLS_JOURNAL:
            if c in journal.columns:
                journal[c] = _safe_to_datetime(journal[c])

        if "Cycle start time" in journal.columns:
            journal["cycle_date"] = _date_local_from_utc(
                journal["Cycle start time"], _try_get(journal, "Cycle timezone")
            )
            journal["cycle_date"] = pd.to_datetime(journal["cycle_date"])

    # Build daily view
    daily = pd.DataFrame()
    if not cycles.empty:
        daily = cycles.copy()

    # Aggregate sleeps to date
    if not sleeps.empty and "sleep_date" in sleeps.columns:
        sleep_aggs = {}

        # Map both old and new column names
        if "Asleep duration (min)" in sleeps.columns:
            sleep_aggs["Asleep duration (min)"] = "sum"
        elif "Total sleep time (min)" in sleeps.columns:
            sleep_aggs["Total sleep time (min)"] = "sum"

        if "Sleep performance %" in sleeps.columns:
            sleep_aggs["Sleep performance %"] = "mean"
        if "Sleep efficiency %" in sleeps.columns:
            sleep_aggs["Sleep efficiency %"] = "mean"

        if "In bed duration (min)" in sleeps.columns:
            sleep_aggs["In bed duration (min)"] = "sum"
        elif "Time in bed (min)" in sleeps.columns:
            sleep_aggs["Time in bed (min)"] = "sum"

        if "Wake events" in sleeps.columns:
            sleep_aggs["Wake events"] = "sum"
        if "Respiratory rate (rpm)" in sleeps.columns:
            sleep_aggs["Respiratory rate (rpm)"] = "mean"

        if sleep_aggs:
            sleeps_by_day = sleeps.groupby("sleep_date", dropna=True).agg(sleep_aggs).reset_index()
            sleeps_by_day = sleeps_by_day.rename(columns={"sleep_date": "cycle_date"})

            # Rename to standardized column names for downstream processing
            rename_map = {
                "Asleep duration (min)": "Total sleep time (min)",
                "In bed duration (min)": "Time in bed (min)",
            }
            sleeps_by_day = sleeps_by_day.rename(columns=rename_map)

            if daily.empty:
                daily = sleeps_by_day
            else:
                daily = daily.merge(sleeps_by_day, on="cycle_date", how="left")

    # Aggregate workouts to date
    if not workouts.empty and "workout_date" in workouts.columns:
        workout_aggs = {}
        if "Activity Strain" in workouts.columns:
            workout_aggs["Activity Strain"] = "sum"
        if "Duration (min)" in workouts.columns:
            workout_aggs["Duration (min)"] = "sum"
        if "Energy burned (cal)" in workouts.columns:
            workout_aggs["Energy burned (cal)"] = "sum"

        if workout_aggs:
            w_by_day = workouts.groupby("workout_date", dropna=True).agg(workout_aggs).reset_index()
            w_by_day = w_by_day.rename(columns={"workout_date": "cycle_date"})
            if daily.empty:
                daily = w_by_day
            else:
                daily = daily.merge(w_by_day, on="cycle_date", how="left")

    # Aggregate journal to date: per question yes-rate
    if not journal.empty and "Question text" in journal.columns and "Answered yes" in journal.columns:
        j = journal.copy()
        j["Answered yes"] = j["Answered yes"].astype(str).str.strip().str.lower().map(
            {"true": 1, "false": 0, "yes": 1, "no": 0, "1": 1, "0": 0}
        )
        # If any values couldn't be mapped, keep them NaN
        j_pivot = (
            j.pivot_table(
                index="cycle_date",
                columns="Question text",
                values="Answered yes",
                aggfunc="mean",
            )
            .reset_index()
        )
        # Prefix journal columns
        j_pivot = j_pivot.rename(columns={c: f"J: {c}" for c in j_pivot.columns if c != "cycle_date"})
        if daily.empty:
            daily = j_pivot
        else:
            daily = daily.merge(j_pivot, on="cycle_date", how="left")

    # Ensure sorted
    if not daily.empty and "cycle_date" in daily.columns:
        daily = daily.sort_values("cycle_date").reset_index(drop=True)

    # Convenience derived columns
    if "Total sleep time (min)" in daily.columns:
        daily["Total sleep time (h)"] = daily["Total sleep time (min)"].apply(_minutes_to_hours)

    return WhoopData(cycles=cycles, sleeps=sleeps, workouts=workouts, journal=journal, daily=daily), warnings


def effect_summary(x_yes: pd.Series, x_no: pd.Series) -> Dict[str, float]:
    """
    Returns mean_yes, mean_no, delta, cohen_d, p_value (Welch t-test)
    """
    x_yes = x_yes.dropna()
    x_no = x_no.dropna()
    if len(x_yes) < 5 or len(x_no) < 5:
        return {"mean_yes": np.nan, "mean_no": np.nan, "delta": np.nan, "d": np.nan, "p": np.nan}

    mean_yes = float(x_yes.mean())
    mean_no = float(x_no.mean())
    delta = mean_yes - mean_no

    # Cohen's d with pooled SD (approx)
    s1, s2 = float(x_yes.std(ddof=1)), float(x_no.std(ddof=1))
    n1, n2 = len(x_yes), len(x_no)
    sp = np.sqrt(((n1 - 1) * s1**2 + (n2 - 1) * s2**2) / (n1 + n2 - 2)) if (n1 + n2 - 2) > 0 else np.nan
    d = delta / sp if sp and np.isfinite(sp) and sp > 0 else np.nan

    # Welch t-test
    try:
        t, p = stats.ttest_ind(x_yes, x_no, equal_var=False, nan_policy="omit")
        p = float(p)
    except Exception:
        p = np.nan

    return {"mean_yes": mean_yes, "mean_no": mean_no, "delta": delta, "d": d, "p": p}


# ----------------------------
# UI
# ----------------------------

st.set_page_config(page_title="WHOOP Insights Dashboard", layout="wide")

st.title("WHOOP Insights Dashboard")

uploaded = st.file_uploader("Upload WHOOP export (.zip)", type=["zip", "csv"])

data, warnings = load_whoop_from_upload(uploaded)

if warnings:
    for w in warnings:
        st.warning(w)

if data is None:
    st.info("Upload your WHOOP export ZIP to begin.")
    st.stop()

daily = data.daily.copy()

if daily.empty or "cycle_date" not in daily.columns:
    st.error("Could not construct a daily timeline. Make sure your export includes physiological_cycles.csv.")
    st.stop()

# Sidebar filters
st.sidebar.header("Filters")

min_d = daily["cycle_date"].min()
max_d = daily["cycle_date"].max()

date_range = st.sidebar.date_input(
    "Date range",
    value=(min_d.date(), max_d.date()),
    min_value=min_d.date(),
    max_value=max_d.date(),
)

if isinstance(date_range, tuple) and len(date_range) == 2:
    start_date, end_date = pd.to_datetime(date_range[0]), pd.to_datetime(date_range[1])
else:
    start_date, end_date = min_d, max_d

mask = (daily["cycle_date"] >= start_date) & (daily["cycle_date"] <= end_date)
daily = daily.loc[mask].reset_index(drop=True)

# External data augmentation
st.sidebar.subheader("Data augmentation")
st.sidebar.markdown("Enhance recovery analysis with additional context:")

# Core engineered features (no API)
use_seasonality = st.sidebar.checkbox("Seasonality features (sin/cos, rolling baselines)", value=True, help="Day-of-year cycles, rolling averages, recovery change signals")
use_calendar = st.sidebar.checkbox("Calendar features (weekday, month-end)", value=True, help="Weekend, month-end, quarter-end patterns")
use_holidays = st.sidebar.checkbox("Public holidays", value=False, help="National/regional holiday indicator")

# Location-dependent features
st.sidebar.markdown("**Location-based features** (require lat/lon):")
use_solar = st.sidebar.checkbox("Solar/daylight data", value=False, help="Daylight duration and seasonal changes")
use_weather = st.sidebar.checkbox("Historical weather (Open-Meteo)", value=False, help="Temperature, precipitation, wind, clouds")

# Other context features
use_moon = st.sidebar.checkbox("Moon phase", value=False, help="Lunar cycle effects")

# Location inputs
lat, lon = None, None
if use_solar or use_weather:
    st.sidebar.markdown("**Location** (required for solar/weather):")
    lat = st.sidebar.number_input("Latitude", value=40.7128, format="%.4f", help="e.g., 40.7128 for NYC, 40.4168 for Madrid")
    lon = st.sidebar.number_input("Longitude", value=-74.0060, format="%.4f", help="e.g., -74.0060 for NYC, -3.7038 for Madrid")

# Holiday settings
holiday_country = "US"
holiday_subdiv = None
if use_holidays:
    st.sidebar.markdown("**Holiday settings:**")
    holiday_country = st.sidebar.text_input("Country code (ISO)", value="US", help="e.g., US, ES, GB, DE")
    subdiv_input = st.sidebar.text_input("Subdivision (optional)", value="", help="e.g., CA for California, NY for New York")
    holiday_subdiv = subdiv_input.strip() if subdiv_input.strip() else None

# Apply augmentations
if use_seasonality:
    daily = add_seasonality_features(daily)

if use_calendar:
    daily = add_calendar_features(daily)

if use_holidays:
    daily = add_holiday_feature(daily, holiday_country, holiday_subdiv)

if use_solar and lat is not None and lon is not None:
    with st.spinner("Fetching solar data..."):
        solar_data = fetch_solar_daily(lat, lon, start_date, end_date)
        daily = daily.merge(solar_data, on="cycle_date", how="left")

if use_weather and lat is not None and lon is not None:
    with st.spinner("Fetching weather data..."):
        start_s = str(start_date.date())
        end_s = str(end_date.date())
        weather_data = fetch_open_meteo_daily(lat, lon, start_s, end_s)
        if not weather_data.empty:
            daily = daily.merge(weather_data, on="cycle_date", how="left")
        else:
            st.warning("Weather fetch returned no data for that range/location.")

if use_moon:
    moon_data = calculate_moon_phase(daily["cycle_date"])
    daily = daily.merge(moon_data, on="cycle_date", how="left")

# Choose primary metrics (only those present)
PRIMARY_METRICS = [
    ("Recovery score %", "pct"),
    ("Resting heart rate (bpm)", "int"),
    ("Heart rate variability (ms)", "int"),
    ("Total sleep time (h)", "hours"),
    ("Sleep performance %", "pct"),
    ("Sleep efficiency %", "pct"),
    ("Day Strain", "float"),
    ("Activity Strain", "float"),
]

present_metrics = [(m, k) for (m, k) in PRIMARY_METRICS if m in daily.columns]
if not present_metrics:
    st.error("No recognized metrics found in the daily dataset.")
    st.stop()

metric_names = [m for m, _ in present_metrics]

st.sidebar.subheader("Chart settings")
selected_metric = st.sidebar.selectbox("Time series metric", metric_names, index=0)
smooth = st.sidebar.checkbox("Show 7-day rolling average", value=True)
clip = st.sidebar.checkbox("Clip outliers (1st–99th pct) for charts", value=True)
show_cycles = st.sidebar.checkbox("Show recovery cycles (peaks/valleys)", value=False, help="Detect and mark recovery peaks and valleys")

# KPIs
kpi_cols = st.columns(4)
kpis = [
    ("Avg Recovery", "Recovery score %", "pct"),
    ("Avg RHR", "Resting heart rate (bpm)", "int"),
    ("Avg HRV", "Heart rate variability (ms)", "int"),
    ("Avg Sleep", "Total sleep time (h)", "hours"),
]
for i, (label, col, kind) in enumerate(kpis):
    val = daily[col].mean() if col in daily.columns else np.nan
    kpi_cols[i].metric(label, _pretty_metric(val, kind))

# Time series
st.subheader("Trends")

ts = daily[["cycle_date", selected_metric]].copy()
ts = ts.rename(columns={"cycle_date": "Date", selected_metric: "Value"})
if clip:
    ts["Value"] = _clip_outliers(ts["Value"])

fig = px.line(ts, x="Date", y="Value", title=f"{selected_metric} over time")

if smooth:
    ts2 = ts.copy()
    ts2["7d avg"] = ts2["Value"].rolling(7, min_periods=3).mean()
    fig.add_trace(go.Scatter(x=ts2["Date"], y=ts2["7d avg"], mode="lines", name="7d avg", line=dict(dash="dash")))

# Add seasonal baseline for Recovery score %
if selected_metric == "Recovery score %" and use_seasonality:
    baseline = seasonal_expected_recovery(daily)
    if baseline.notna().any():
        fig.add_trace(go.Scatter(
            x=daily["cycle_date"],
            y=baseline,
            mode="lines",
            name="Seasonal baseline",
            line=dict(color="rgba(255, 165, 0, 0.6)", dash="dot"),
        ))

# Optional weather overlay for Recovery score %
if selected_metric == "Recovery score %" and "W: precipitation_sum" in daily.columns:
    precip_data = daily[["cycle_date", "Recovery score %", "W: precipitation_sum"]].dropna()
    if not precip_data.empty:
        fig.add_trace(go.Scatter(
            x=precip_data["cycle_date"],
            y=precip_data["Recovery score %"],
            mode="markers",
            name="Recovery (with precip)",
            marker=dict(
                size=precip_data["W: precipitation_sum"].clip(0, 20) / 2 + 3,
                color=precip_data["W: precipitation_sum"],
                colorscale="Blues",
                showscale=True,
                colorbar=dict(title="Precip (mm)"),
                opacity=0.6,
            ),
            customdata=precip_data[["W: precipitation_sum"]],
            hovertemplate="Date=%{x|%Y-%m-%d}<br>Recovery=%{y:.1f}%<br>Precip=%{customdata[0]:.1f}mm<extra></extra>",
            showlegend=False,
        ))

# Cycle detection (peaks and valleys)
if selected_metric == "Recovery score %" and show_cycles:
    cycles = detect_recovery_cycles(daily, smooth_window=7, prominence=2.5)
    if cycles and len(cycles.get("peak_dates", [])) > 0:
        # Add peak markers
        fig.add_trace(go.Scatter(
            x=cycles["peak_dates"],
            y=cycles["peak_values"],
            mode="markers",
            name="Peaks",
            marker=dict(size=12, color="green", symbol="triangle-up", line=dict(width=2, color="darkgreen")),
            hovertemplate="Peak<br>Date=%{x|%Y-%m-%d}<br>Recovery=%{y:.1f}%<extra></extra>",
        ))

    if cycles and len(cycles.get("valley_dates", [])) > 0:
        # Add valley markers
        fig.add_trace(go.Scatter(
            x=cycles["valley_dates"],
            y=cycles["valley_values"],
            mode="markers",
            name="Valleys",
            marker=dict(size=12, color="red", symbol="triangle-down", line=dict(width=2, color="darkred")),
            hovertemplate="Valley<br>Date=%{x|%Y-%m-%d}<br>Recovery=%{y:.1f}%<extra></extra>",
        ))

st.plotly_chart(fig, use_container_width=True)

# Forecast section (only for Recovery score %)
if selected_metric == "Recovery score %":
    st.subheader("Recovery forecast & insights")

    forecast_days = st.slider("Forecast horizon (days)", min_value=7, max_value=30, value=14, key="forecast_days")

    forecast_result = forecast_recovery(daily, forecast_days=forecast_days)

    if "error" in forecast_result:
        st.warning(forecast_result["error"])
    elif forecast_result:
        # Create forecast plot
        fig_forecast = go.Figure()

        # Historical data with 7-day moving average (last 60 days for context)
        hist_data = daily[["cycle_date", "Recovery score %"]].dropna().tail(60).copy()
        hist_data["Recovery_7d_avg"] = hist_data["Recovery score %"].rolling(7, min_periods=3).mean()

        # Show raw daily data as faint background
        fig_forecast.add_trace(go.Scatter(
            x=hist_data["cycle_date"],
            y=hist_data["Recovery score %"],
            mode="lines",
            name="Daily values",
            line=dict(color="lightblue", width=1),
            opacity=0.3,
        ))

        # Show 7-day average as main historical line
        fig_forecast.add_trace(go.Scatter(
            x=hist_data["cycle_date"],
            y=hist_data["Recovery_7d_avg"],
            mode="lines",
            name="Historical 7d avg",
            line=dict(color="blue", width=2),
        ))

        # Forecast line
        fig_forecast.add_trace(go.Scatter(
            x=forecast_result["forecast_dates"],
            y=forecast_result["forecast_values"],
            mode="lines",
            name="Forecast 7d avg",
            line=dict(color="orange", width=2, dash="dash"),
        ))

        # Confidence interval
        fig_forecast.add_trace(go.Scatter(
            x=forecast_result["forecast_dates"],
            y=forecast_result["upper_conf"],
            mode="lines",
            name="95% CI Upper",
            line=dict(width=0),
            showlegend=False,
        ))

        fig_forecast.add_trace(go.Scatter(
            x=forecast_result["forecast_dates"],
            y=forecast_result["lower_conf"],
            mode="lines",
            name="95% CI Lower",
            line=dict(width=0),
            fill='tonexty',
            fillcolor='rgba(255, 165, 0, 0.2)',
            showlegend=True,
        ))

        fig_forecast.update_layout(
            title="7-Day Average Recovery Forecast (with 95% confidence interval)",
            xaxis_title="Date",
            yaxis_title="Recovery score % (7-day avg)",
            hovermode="x unified",
        )

        st.plotly_chart(fig_forecast, use_container_width=True)

        # Display insights
        if forecast_result.get("insights"):
            st.markdown("**Intelligent insights:**")
            for insight in forecast_result["insights"]:
                st.info(insight)

        # Summary metrics
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Trend direction", forecast_result["trend"].capitalize())
        with col2:
            st.metric("Current 7d avg", f"{forecast_result['recent_avg']:.1f}%")
        with col3:
            st.metric("Next 7d avg (forecast)", f"{forecast_result['forecast_avg']:.1f}%")

# Distribution + weekday pattern
c1, c2 = st.columns(2)

with c1:
    st.subheader("Distribution")
    dd = daily[[selected_metric]].copy()
    if clip:
        dd[selected_metric] = _clip_outliers(dd[selected_metric])
    fig_hist = px.histogram(dd, x=selected_metric, nbins=30, title=f"Distribution of {selected_metric}")
    st.plotly_chart(fig_hist, use_container_width=True)

with c2:
    st.subheader("Weekday pattern")
    tmp = daily[["cycle_date", selected_metric]].copy()
    tmp["weekday"] = tmp["cycle_date"].dt.day_name()
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    tmp["weekday"] = pd.Categorical(tmp["weekday"], categories=order, ordered=True)
    fig_box = px.box(tmp, x="weekday", y=selected_metric, title=f"{selected_metric} by weekday")
    st.plotly_chart(fig_box, use_container_width=True)

# Recovery cycles summary
if show_cycles and "Recovery score %" in daily.columns:
    st.subheader("Recovery cycles analysis")

    cycles = detect_recovery_cycles(daily, smooth_window=7, prominence=2.5)

    if cycles and len(cycles.get("peak_dates", [])) > 0:
        col1, col2, col3 = st.columns(3)

        with col1:
            st.metric("Peaks detected", len(cycles["peak_dates"]))
            if len(cycles["peak_values"]) > 0:
                st.metric("Avg peak recovery", f"{np.mean(cycles['peak_values']):.1f}%")

        with col2:
            st.metric("Valleys detected", len(cycles["valley_dates"]))
            if len(cycles["valley_values"]) > 0:
                st.metric("Avg valley recovery", f"{np.mean(cycles['valley_values']):.1f}%")

        with col3:
            if len(cycles["cycle_lengths"]) > 0:
                avg_cycle = np.mean(cycles["cycle_lengths"])
                st.metric("Avg cycle length", f"{avg_cycle:.0f} days")
                st.metric("Cycle length range", f"{np.min(cycles['cycle_lengths']):.0f}-{np.max(cycles['cycle_lengths']):.0f} days")

        # Cycle details table
        if len(cycles["valley_dates"]) > 1:
            st.markdown("**Cycle details (valley → valley):**")

            cycle_data = []
            for i in range(len(cycles["valley_dates"]) - 1):
                start = pd.Timestamp(cycles["valley_dates"][i])
                end = pd.Timestamp(cycles["valley_dates"][i+1])
                cycle_data.append({
                    "Cycle": i+1,
                    "Start (Valley)": start.strftime("%Y-%m-%d"),
                    "End (Valley)": end.strftime("%Y-%m-%d"),
                    "Duration (days)": int(cycles["cycle_lengths"][i]),
                    "Start Recovery": f"{cycles['valley_values'][i]:.1f}%",
                    "End Recovery": f"{cycles['valley_values'][i+1]:.1f}%",
                })

            cycle_df = pd.DataFrame(cycle_data)
            st.dataframe(cycle_df, use_container_width=True)

        st.markdown("""
        **Interpretation:**
        - **Peaks** = Local maxima in your smoothed recovery (best recovery periods)
        - **Valleys** = Local minima (lowest recovery periods)
        - **Cycle length** = Time between successive valleys (recovery cycle duration)
        - Look for patterns: Are cycles consistent? What triggers peaks/valleys?
        """)
    else:
        st.info("Not enough data variation to detect clear cycles. Try adjusting the date range or check if you have sufficient recovery data.")

# Correlations
st.subheader("Correlations (daily)")
numeric_cols = daily.select_dtypes(include=[np.number]).columns.tolist()

# keep a manageable subset: main metrics + strain/sleep + external features
preferred_for_corr = [
    "Recovery score %",
    "Resting heart rate (bpm)",
    "Heart rate variability (ms)",
    "Skin temp (celsius)",
    "Blood oxygen %",
    "Respiratory rate (rpm)",
    "Total sleep time (h)",
    "Sleep performance %",
    "Sleep efficiency %",
    "Day Strain",
    "Activity Strain",
    "Energy burned (cal)",
    "L: daylight_minutes",
    "L: daylight_change_1d",
    "W: temperature_2m_mean",
    "W: temperature_2m_max",
    "W: temperature_2m_min",
    "W: precipitation_sum",
    "W: wind_speed_10m_max",
    "W: cloud_cover_mean",
    "M: illumination",
    "M: full_moon_window",
    "C: weekend",
    "C: month_end",
    "C: quarter_end",
]
corr_cols = [c for c in preferred_for_corr if c in numeric_cols]
if len(corr_cols) >= 3:
    corr_df = daily[corr_cols].corr(method="pearson")
    fig_corr = px.imshow(corr_df, text_auto=True, title="Pearson correlation matrix", height=max(600, len(corr_cols) * 30))
    st.plotly_chart(fig_corr, use_container_width=True)
else:
    st.info("Not enough numeric metrics available for a correlation matrix.")

# Key relationships (scatter)
st.subheader("Key relationships")

rel_cols = st.columns(2)

with rel_cols[0]:
    x, y = "Total sleep time (h)", "Recovery score %"
    if x in daily.columns and y in daily.columns:
        df_xy = daily[[x, y]].dropna()
        fig_sc = px.scatter(df_xy, x=x, y=y, trendline="ols", title="Sleep vs Recovery")
        st.plotly_chart(fig_sc, use_container_width=True)
    else:
        st.info("Sleep vs Recovery requires sleep and recovery columns.")

with rel_cols[1]:
    x, y = "Day Strain", "Total sleep time (h)"
    if x in daily.columns and y in daily.columns:
        df_xy = daily[[x, y]].dropna()
        fig_sc2 = px.scatter(df_xy, x=x, y=y, trendline="ols", title="Strain vs Sleep duration")
        st.plotly_chart(fig_sc2, use_container_width=True)
    else:
        st.info("Strain vs Sleep requires Day Strain and sleep duration columns.")

# Journal insights
st.subheader("Journal insights (association, not causation)")

journal_cols = [c for c in daily.columns if c.startswith("J: ")]
target_options = [c for c in ["Recovery score %", "Total sleep time (h)", "Resting heart rate (bpm)", "Heart rate variability (ms)"] if c in daily.columns]
target_metric = st.selectbox("Outcome metric", target_options, index=0 if target_options else None)

if not journal_cols:
    st.info("No journal questions found in this export (or could not be parsed).")
else:
    # For each journal question (0/1), compare outcome next-day or same-day; use next-day by default.
    use_next_day = st.checkbox("Compare against next-day outcome (recommended)", value=True)

    d2 = daily[["cycle_date", target_metric] + journal_cols].copy()
    if use_next_day:
        d2[target_metric] = d2[target_metric].shift(-1)

    results = []
    for q in journal_cols:
        s = d2[q]
        # Treat >=0.5 as "yes" (since it's per-day mean if repeated)
        yes_mask = s >= 0.5
        no_mask = s < 0.5

        summary = effect_summary(d2.loc[yes_mask, target_metric], d2.loc[no_mask, target_metric])
        results.append(
            {
                "Question": q.replace("J: ", ""),
                "N_yes": int(yes_mask.sum()),
                "N_no": int(no_mask.sum()),
                "Mean_yes": summary["mean_yes"],
                "Mean_no": summary["mean_no"],
                "Delta (yes-no)": summary["delta"],
                "Cohen_d": summary["d"],
                "p_value": summary["p"],
            }
        )

    res_df = pd.DataFrame(results)
    # Filter to questions with enough data
    res_df = res_df[(res_df["N_yes"] >= 5) & (res_df["N_no"] >= 5)].copy()
    if res_df.empty:
        st.info("Not enough journal data per question (need ≥5 yes and ≥5 no) to compute comparisons.")
    else:
        # Sort by absolute delta
        res_df["abs_delta"] = res_df["Delta (yes-no)"].abs()
        res_df = res_df.sort_values("abs_delta", ascending=False).drop(columns=["abs_delta"])

        topn = st.slider("How many questions to show", min_value=5, max_value=min(30, len(res_df)), value=min(10, len(res_df)))
        show_df = res_df.head(topn).copy()

        st.dataframe(
            show_df.style.format(
                {
                    "Mean_yes": "{:.2f}",
                    "Mean_no": "{:.2f}",
                    "Delta (yes-no)": "{:.2f}",
                    "Cohen_d": "{:.2f}",
                    "p_value": "{:.4f}",
                }
            ),
            use_container_width=True,
        )

        # Bar chart of deltas
        fig_bar = px.bar(
            show_df,
            x="Delta (yes-no)",
            y="Question",
            orientation="h",
            title=f"Journal association with {'next-day' if use_next_day else 'same-day'} {target_metric} (yes - no)",
            hover_data=["N_yes", "N_no", "Cohen_d", "p_value"],
        )
        st.plotly_chart(fig_bar, use_container_width=True)

# Driver ranking (feature importance for recovery)
st.subheader("Recovery drivers (what affects your recovery most?)")

if "Recovery score %" in daily.columns:
    # Build feature list for driver analysis
    driver_features = []

    # Core metrics
    core_features = [
        "Total sleep time (h)",
        "Sleep performance %",
        "Sleep efficiency %",
        "Day Strain",
        "Activity Strain",
        "Resting heart rate (bpm)",
        "Heart rate variability (ms)",
        "Respiratory rate (rpm)",
        "Skin temp (celsius)",
    ]
    driver_features.extend([f for f in core_features if f in daily.columns])

    # External features
    external_features = [
        "L: daylight_minutes",
        "L: daylight_change_1d",
        "W: temperature_2m_mean",
        "W: precipitation_sum",
        "W: wind_speed_10m_max",
        "W: cloud_cover_mean",
        "M: illumination",
        "M: full_moon_window",
        "C: weekend",
        "C: month_end",
    ]
    driver_features.extend([f for f in external_features if f in daily.columns])

    if len(driver_features) >= 3:
        # Compute correlations with recovery
        driver_data = daily[["Recovery score %"] + driver_features].dropna()

        if len(driver_data) >= 10:
            correlations = []
            for feat in driver_features:
                try:
                    r, p = stats.pearsonr(driver_data["Recovery score %"], driver_data[feat])
                    correlations.append({
                        "Feature": feat,
                        "Correlation": r,
                        "Abs_Correlation": abs(r),
                        "p_value": p,
                        "Significant": "Yes" if p < 0.05 else "No",
                    })
                except Exception:
                    pass

            if correlations:
                corr_df = pd.DataFrame(correlations)
                corr_df = corr_df.sort_values("Abs_Correlation", ascending=False)

                # Show top drivers
                top_n = st.slider("Show top N drivers", min_value=5, max_value=min(20, len(corr_df)), value=min(10, len(corr_df)), key="driver_slider")
                top_drivers = corr_df.head(top_n)

                st.markdown("**Key insights:**")
                st.markdown(f"- Analyzed {len(driver_features)} features across {len(driver_data)} days")
                st.markdown(f"- {sum(corr_df['Significant'] == 'Yes')} features show statistically significant relationships (p < 0.05)")

                # Table
                st.dataframe(
                    top_drivers.style.format({
                        "Correlation": "{:.3f}",
                        "Abs_Correlation": "{:.3f}",
                        "p_value": "{:.4f}",
                    }),
                    use_container_width=True,
                )

                # Bar chart
                fig_drivers = px.bar(
                    top_drivers,
                    x="Correlation",
                    y="Feature",
                    orientation="h",
                    title="Top recovery drivers (Pearson correlation)",
                    color="Significant",
                    color_discrete_map={"Yes": "#2ecc71", "No": "#95a5a6"},
                    hover_data=["p_value"],
                )
                fig_drivers.update_layout(yaxis={'categoryorder': 'total ascending'})
                st.plotly_chart(fig_drivers, use_container_width=True)

                # Interpretation guide
                with st.expander("How to interpret this analysis"):
                    st.markdown("""
                    **What this shows:**
                    - Features ranked by their correlation with recovery score
                    - Positive correlation = higher value → higher recovery
                    - Negative correlation = higher value → lower recovery
                    - Statistical significance (p < 0.05) = reliable relationship

                    **Example interpretations:**
                    - Sleep time +0.6 (p<0.001) → More sleep strongly predicts better recovery
                    - Day Strain -0.4 (p<0.01) → Higher strain predicts lower recovery
                    - PM2.5 -0.2 (p<0.05) → Pollution has small but real effect
                    - Weekend +0.1 (p>0.05) → Weekend effect not statistically reliable

                    **Limitations:**
                    - Correlation ≠ causation (association only)
                    - Some relationships may be indirect
                    - External factors add context but aren't prescriptive
                    """)
        else:
            st.info("Not enough data points with all features present for driver analysis.")
    else:
        st.info("Enable external data sources to see driver analysis.")
else:
    st.info("Recovery score not found in dataset.")

# Recovery swings analysis (standardized linear model)
st.subheader("What explains recovery swings? (advanced driver ranking)")

if "Recovery score %" not in daily.columns:
    st.info("Recovery score % not found.")
elif use_seasonality:
    st.markdown("Uses standardized linear regression to rank feature importance. **Not causal** - shows associations only.")

    # Build candidate feature list
    candidate_features = []

    # Seasonality features
    if use_seasonality:
        candidate_features.extend(["F: doy_sin", "F: doy_cos", "F: dow"])

    # Holiday
    if use_holidays:
        candidate_features.append("F: is_holiday")

    # Core WHOOP metrics
    core_whoop = [
        "Total sleep time (h)",
        "Sleep performance %",
        "Sleep efficiency %",
        "Day Strain",
        "Activity Strain",
        "Resting heart rate (bpm)",
        "Heart rate variability (ms)",
    ]
    candidate_features.extend([f for f in core_whoop if f in daily.columns])

    # Weather features
    weather_features = [
        "W: temperature_2m_mean",
        "W: precipitation_sum",
        "W: wind_speed_10m_max",
        "W: cloud_cover_mean",
    ]
    candidate_features.extend([f for f in weather_features if f in daily.columns])

    # Other external features
    other_ext = [
        "L: daylight_minutes",
        "L: daylight_change_1d",
        "M: illumination",
        "C: weekend",
    ]
    candidate_features.extend([f for f in other_ext if f in daily.columns])

    # Filter to existing columns
    feature_cols = [c for c in candidate_features if c in daily.columns]

    if len(feature_cols) >= 3:
        rank_df = standardized_linear_driver_ranking(daily, "Recovery score %", feature_cols)

        if not rank_df.empty:
            topn_rank = st.slider("Show top N features", 5, min(25, len(rank_df)), min(12, len(rank_df)), key="swings_slider")
            show_rank = rank_df.head(topn_rank).copy()

            st.markdown(f"**Model info:** Analyzed {len(feature_cols)} features, {len(daily.dropna(subset=['Recovery score %'] + feature_cols))} complete days")

            st.dataframe(
                show_rank.style.format({
                    "Coefficient": "{:.3f}",
                    "Abs_Coefficient": "{:.3f}",
                }),
                use_container_width=True,
            )

            fig_rank = px.bar(
                show_rank[::-1],
                x="Coefficient",
                y="Feature",
                orientation="h",
                title="Standardized coefficients (feature importance)",
                color="Coefficient",
                color_continuous_scale=["#e74c3c", "#ecf0f1", "#2ecc71"],
            )
            st.plotly_chart(fig_rank, use_container_width=True)

            # Show largest 1-day swings with context
            if "F: Recovery 1d_change" in daily.columns:
                st.markdown("**Largest recovery swings (1-day changes):**")

                swings = daily[["cycle_date", "Recovery score %", "F: Recovery 1d_change"]].copy()

                # Add a few key context columns if available
                context_cols = ["Total sleep time (h)", "Day Strain", "W: precipitation_sum", "W: temperature_2m_mean", "F: is_holiday"]
                for col in context_cols:
                    if col in daily.columns:
                        swings[col] = daily[col]

                swings = swings.dropna(subset=["F: Recovery 1d_change"]).sort_values("F: Recovery 1d_change")

                worst = swings.head(5)
                best = swings.tail(5)
                extreme_swings = pd.concat([worst, best]).sort_values("F: Recovery 1d_change")

                st.dataframe(
                    extreme_swings.style.format({
                        "Recovery score %": "{:.1f}",
                        "F: Recovery 1d_change": "{:.1f}",
                        "Total sleep time (h)": "{:.1f}",
                        "Day Strain": "{:.1f}",
                        "W: precipitation_sum": "{:.1f}",
                        "W: temperature_2m_mean": "{:.1f}",
                    }),
                    use_container_width=True,
                )

                st.markdown("Use this table to investigate: *What happened on days with big drops/jumps?*")

        else:
            st.info("Not enough complete data rows (need ~40+) for standardized driver ranking.")
    else:
        st.info("Enable more features to see standardized driver ranking.")
else:
    st.info("Enable seasonality features to see advanced driver ranking.")

# Workouts breakdown (optional)
st.subheader("Workouts")

if data.workouts.empty:
    st.info("No workouts.csv found or it is empty.")
else:
    w = data.workouts.copy()
    # Filter by date range if possible
    if "workout_date" in w.columns:
        w = w[(w["workout_date"] >= start_date) & (w["workout_date"] <= end_date)].copy()

    c1, c2 = st.columns(2)

    with c1:
        if "Activity name" in w.columns:
            top_acts = (
                w.groupby("Activity name", dropna=True)["Duration (min)"]
                .sum()
                .sort_values(ascending=False)
                .head(12)
                .reset_index()
            )
            if not top_acts.empty:
                fig_act = px.bar(top_acts, x="Duration (min)", y="Activity name", orientation="h", title="Top activities by total duration")
                st.plotly_chart(fig_act, use_container_width=True)
            else:
                st.info("No activity names available for breakdown.")

    with c2:
        if "Workout start time" in w.columns and "Activity Strain" in w.columns:
            w2 = w[["Workout start time", "Activity Strain"]].dropna().copy()
            w2["Workout start time"] = pd.to_datetime(w2["Workout start time"], utc=True, errors="coerce")
            w2 = w2.dropna()
            fig_w = px.scatter(w2, x="Workout start time", y="Activity Strain", title="Workout strain over time")
            st.plotly_chart(fig_w, use_container_width=True)

# Data preview
with st.expander("Data preview"):
    st.write("Daily (merged) table:")
    st.dataframe(daily.head(50), use_container_width=True)
    st.write("Raw files:")
    st.write("physiological_cycles.csv:", data.cycles.shape)
    st.write("sleeps.csv:", data.sleeps.shape)
    st.write("workouts.csv:", data.workouts.shape)
    st.write("journal_entries.csv:", data.journal.shape)
