# Streamlit WHOOP dashboard: upload a WHOOP data export (.zip) containing:
#   physiological_cycles.csv, sleeps.csv, workouts.csv, journal_entries.csv
#
# Run:
#   pip install streamlit pandas numpy plotly scipy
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
TIME_COLS_SLEEPS = ["Sleep start time", "Sleep end time"]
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
        elif "Sleep performance %" in cols or "Sleep start time" in cols:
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

        # Map sleeps to "sleep_date" based on end time (common convention)
        if "Sleep end time" in sleeps.columns:
            sleeps["sleep_date"] = _date_local_from_utc(
                sleeps["Sleep end time"], _try_get(sleeps, "Sleep timezone")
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
        if "Total sleep time (min)" in sleeps.columns:
            sleep_aggs["Total sleep time (min)"] = "sum"
        if "Sleep performance %" in sleeps.columns:
            sleep_aggs["Sleep performance %"] = "mean"
        if "Sleep efficiency %" in sleeps.columns:
            sleep_aggs["Sleep efficiency %"] = "mean"
        if "Time in bed (min)" in sleeps.columns:
            sleep_aggs["Time in bed (min)"] = "sum"
        if "Wake events" in sleeps.columns:
            sleep_aggs["Wake events"] = "sum"
        if "Respiratory rate (rpm)" in sleeps.columns:
            sleep_aggs["Respiratory rate (rpm)"] = "mean"

        if sleep_aggs:
            sleeps_by_day = sleeps.groupby("sleep_date", dropna=True).agg(sleep_aggs).reset_index()
            sleeps_by_day = sleeps_by_day.rename(columns={"sleep_date": "cycle_date"})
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
    fig.add_trace(go.Scatter(x=ts2["Date"], y=ts2["7d avg"], mode="lines", name="7d avg"))

st.plotly_chart(fig, use_container_width=True)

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

# Correlations
st.subheader("Correlations (daily)")
numeric_cols = daily.select_dtypes(include=[np.number]).columns.tolist()

# keep a manageable subset: main metrics + strain/sleep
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
]
corr_cols = [c for c in preferred_for_corr if c in numeric_cols]
if len(corr_cols) >= 3:
    corr_df = daily[corr_cols].corr(method="pearson")
    fig_corr = px.imshow(corr_df, text_auto=True, title="Pearson correlation matrix")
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
