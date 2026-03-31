from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.signal import find_peaks

from alveslib.types import (
    ActionableInsight,
    DriverAttribution,
    TrendLabel,
    TrendSegment,
)


@dataclass
class TrendAnnot:
    label: TrendLabel
    severity: float


def _moving_average_3(arr: np.ndarray) -> np.ndarray:
    n = len(arr)
    if n == 0:
        return arr
    if n == 1:
        return arr.copy()
    out = np.zeros(n, dtype=float)
    for i in range(n):
        lo = max(0, i - 1)
        hi = min(n - 1, i + 1)
        out[i] = float(np.mean(arr[lo : hi + 1]))
    return out


def _height_range(smooth: np.ndarray) -> float:
    return float(np.max(smooth) - np.min(smooth)) + 1e-6


def _raw_local_max(arr: np.ndarray, i: int) -> bool:
    n = len(arr)
    if n < 2:
        return True
    v = float(arr[i])
    left = float(arr[i - 1]) if i > 0 else v
    right = float(arr[i + 1]) if i < n - 1 else v
    return v >= max(left, right) and (v > left or v > right)


def _raw_local_min(arr: np.ndarray, i: int) -> bool:
    n = len(arr)
    if n < 2:
        return True
    v = float(arr[i])
    left = float(arr[i - 1]) if i > 0 else v
    right = float(arr[i + 1]) if i < n - 1 else v
    return v <= min(left, right) and (v < left or v < right)


def _expand_plateau(
    smooth: np.ndarray, p: int, *, is_peak: bool
) -> tuple[int, int]:
    n = len(smooth)
    thr = 0.03 * _height_range(smooth)
    if is_peak:
        floor = smooth[p] - thr
        left = p
        while left > 0 and smooth[left - 1] >= floor:
            left -= 1
        right = p
        while right < n - 1 and smooth[right + 1] >= floor:
            right += 1
        return left, right
    ceiling = smooth[p] + thr
    left = p
    while left > 0 and smooth[left - 1] <= ceiling:
        left -= 1
    right = p
    while right < n - 1 and smooth[right + 1] <= ceiling:
        right += 1
    return left, right


def _merge_intervals(
    ranges: list[tuple[int, int, float]],
) -> list[tuple[int, int, float]]:
    if not ranges:
        return []
    ordered = sorted(ranges, key=lambda t: t[0])
    merged: list[tuple[int, int, float]] = [ordered[0]]
    for left, right, sev in ordered[1:]:
        p_left, p_right, p_sev = merged[-1]
        if left <= p_right + 1:
            merged[-1] = (p_left, max(p_right, right), max(p_sev, sev))
        else:
            merged.append((left, right, sev))
    return merged


def _merge_segment_drivers(
    driver_rows: list[list[DriverAttribution]] | None, lo: int, hi: int
) -> list[DriverAttribution]:
    if not driver_rows:
        return []
    acc: dict[str, float] = {}
    for i in range(lo, hi + 1):
        if i >= len(driver_rows):
            break
        for d in driver_rows[i]:
            acc[d.feature_name] = acc.get(d.feature_name, 0.0) + float(d.contribution)
    pooled = sorted(acc.items(), key=lambda kv: abs(kv[1]), reverse=True)[:5]
    return [
        DriverAttribution(
            feature_name=name,
            contribution=val,
            direction="up" if val >= 0 else "down",
        )
        for name, val in pooled
    ]


def detect_segments(
    target_dates: list[date],
    scores: list[float],
    driver_rows: list[list[DriverAttribution]] | None = None,
) -> list[TrendSegment]:
    if not scores or not target_dates:
        return []
    arr = np.asarray(scores, dtype=float)
    n = len(arr)
    smooth = _moving_average_3(arr)
    hr = _height_range(smooth)
    prom = max(0.35, 0.06 * hr)
    peaks, _ = find_peaks(smooth, prominence=prom)
    valleys, _ = find_peaks(-smooth, prominence=prom)
    peaks = np.array([p for p in peaks if _raw_local_max(arr, int(p))], dtype=int)
    valleys = np.array([v for v in valleys if _raw_local_min(arr, int(v))], dtype=int)

    peak_ranges: list[tuple[int, int, float]] = []
    for p in peaks:
        left, right = _expand_plateau(smooth, int(p), is_peak=True)
        neighbor = float(min(smooth[left], smooth[right]))
        sev = float(min(1.0, (smooth[int(p)] - neighbor) / hr))
        peak_ranges.append((left, right, sev))

    valley_ranges: list[tuple[int, int, float]] = []
    for v in valleys:
        left, right = _expand_plateau(smooth, int(v), is_peak=False)
        neighbor = float(max(smooth[left], smooth[right]))
        sev = float(min(1.0, (neighbor - smooth[int(v)]) / hr))
        valley_ranges.append((left, right, sev))

    peak_ranges = _merge_intervals(peak_ranges)
    valley_ranges = _merge_intervals(valley_ranges)

    segments: list[TrendSegment] = []
    for left, right, sev in peak_ranges:
        segments.append(
            TrendSegment(
                start_date=target_dates[left],
                end_date=target_dates[right],
                kind="peak",
                severity=sev,
                top_drivers=_merge_segment_drivers(driver_rows, left, right),
            )
        )
    for left, right, sev in valley_ranges:
        segments.append(
            TrendSegment(
                start_date=target_dates[left],
                end_date=target_dates[right],
                kind="valley",
                severity=sev,
                top_drivers=_merge_segment_drivers(driver_rows, left, right),
            )
        )
    segments.sort(key=lambda s: (s.start_date, s.kind))
    return segments


def label_trends(scores: list[float]) -> list[TrendAnnot]:
    if not scores:
        return []
    arr = np.asarray(scores, dtype=float)
    n = len(arr)
    smooth = _moving_average_3(arr)
    hr = _height_range(smooth)
    prom = max(0.35, 0.06 * hr)
    peaks, _ = find_peaks(smooth, prominence=prom)
    vals, _ = find_peaks(-smooth, prominence=prom)
    peaks = np.array([p for p in peaks if _raw_local_max(arr, int(p))], dtype=int)
    vals = np.array([v for v in vals if _raw_local_min(arr, int(v))], dtype=int)

    peak_mask = np.zeros(n, dtype=bool)
    for p in peaks:
        left, right = _expand_plateau(smooth, int(p), is_peak=True)
        peak_mask[left : right + 1] = True

    valley_mask = np.zeros(n, dtype=bool)
    for v in vals:
        left, right = _expand_plateau(smooth, int(v), is_peak=False)
        valley_mask[left : right + 1] = True

    grad = np.gradient(smooth)
    gate = max(0.06 * hr, 0.15)

    out: list[TrendAnnot] = []
    for i in range(n):
        if peak_mask[i] and valley_mask[i]:
            if smooth[i] >= float(np.median(smooth)):
                label: TrendLabel = "peak"
                severity = float(min(1.0, (smooth[i] - float(np.min(smooth))) / hr))
            else:
                label = "valley"
                severity = float(min(1.0, (float(np.max(smooth)) - smooth[i]) / hr))
        elif peak_mask[i]:
            label = "peak"
            left, right = _expand_plateau(smooth, i, is_peak=True)
            severity = float(
                min(
                    1.0,
                    (smooth[i] - min(smooth[left], smooth[right])) / hr,
                )
            )
        elif valley_mask[i]:
            label = "valley"
            left, right = _expand_plateau(smooth, i, is_peak=False)
            severity = float(
                min(
                    1.0,
                    (max(smooth[left], smooth[right]) - smooth[i]) / hr,
                )
            )
        elif grad[i] > gate:
            label = "rising"
            severity = float(min(1.0, abs(grad[i]) / max(hr, 1e-6)))
        elif grad[i] < -gate:
            label = "falling"
            severity = float(min(1.0, abs(grad[i]) / max(hr, 1e-6)))
        else:
            label = "stable"
            severity = 0.0
        out.append(TrendAnnot(label, severity))
    return out


def confidence_band(
    predicted: float, residual_mae: float
) -> tuple[float, float]:
    margin = max(3.0, residual_mae * 1.28)
    return max(0.0, predicted - margin), min(100.0, predicted + margin)


def template_insight(
    *,
    feature_name: str,
    contribution: float,
    direction: str,
    valley_risk: float,
) -> str:
    if feature_name.startswith("lag_"):
        return "Recent recovery momentum shapes this forecast step."
    if feature_name.startswith("calendar_"):
        return "Calendar density contributes to expected recovery for this day."
    if feature_name.startswith("email_"):
        return "Communication load influences recovery risk in this window."
    if feature_name in ("dow_sin", "dow_cos"):
        return "Weekly rhythm contributes to this forecast step."
    if valley_risk >= 0.66:
        return f"{feature_name} is a major contributor in a higher-risk window."
    return f"{feature_name} contributes materially to this forecast."


def build_actionable_insights(
    *,
    anchor_date: date,
    target_dates: list[date],
    scores: list[float],
    segments: list[TrendSegment],
) -> list[ActionableInsight]:
    insights: list[ActionableInsight] = []
    for seg in segments:
        span_days = (seg.end_date - seg.start_date).days + 1
        if seg.kind == "peak" and seg.severity > 0.1:
            date_hdr = (
                f"{seg.start_date.isoformat()} to {seg.end_date.isoformat()}"
                if seg.start_date != seg.end_date
                else seg.start_date.isoformat()
            )
            insights.append(
                ActionableInsight(
                    headline=f"Recovery peak {date_hdr} ({span_days}d window)",
                    body=f"Elevated predicted recovery across this stretch (peak severity {seg.severity:.2f}).",
                    kind="peak",
                    relevant_date=seg.start_date,
                    recommendation="Good window to schedule harder training or demanding work while recovery is elevated.",
                )
            )
        elif seg.kind == "valley" and seg.severity > 0.1:
            date_hdr = (
                f"{seg.start_date.isoformat()} to {seg.end_date.isoformat()}"
                if seg.start_date != seg.end_date
                else seg.start_date.isoformat()
            )
            insights.append(
                ActionableInsight(
                    headline=f"Recovery dip {date_hdr} ({span_days}d window)",
                    body=f"Lower predicted recovery across this stretch (valley severity {seg.severity:.2f}).",
                    kind="valley",
                    relevant_date=seg.start_date,
                    recommendation="Prioritize sleep and reduce intensity; avoid stacking high strain before this window.",
                )
            )

    trends = label_trends(scores)
    for i, td in enumerate(target_dates):
        if i >= len(trends) or i >= len(scores):
            break
        t = trends[i]
        days_out = (td - anchor_date).days
        if t.label == "rising" and days_out <= 3 and i + 1 < len(trends):
            nxt = trends[i + 1]
            if nxt.label == "peak":
                insights.append(
                    ActionableInsight(
                        headline="Approaching a recovery upswing",
                        body="Trajectory is improving over the next few days.",
                        kind="transition",
                        relevant_date=td,
                        recommendation="In a few days you may enter a stronger recovery window; plan key efforts accordingly.",
                    )
                )
                break

    return insights[:12]
