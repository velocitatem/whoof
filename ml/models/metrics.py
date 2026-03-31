from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ml.models.bayesian import BayesianRecoveryModel


@dataclass(slots=True)
class HoldoutMetrics:
    rows: int
    recovery_mae: float
    recovery_rmse: float
    sleep_mae: float
    high_recovery_brier: float
    naive_recovery_mae: float
    mae_lift_vs_naive: float


def evaluate_holdout(
    model: BayesianRecoveryModel,
    holdout: pd.DataFrame,
    *,
    initial_prev_recovery: float | None,
) -> HoldoutMetrics:
    if holdout.empty:
        return HoldoutMetrics(
            rows=0,
            recovery_mae=0.0,
            recovery_rmse=0.0,
            sleep_mae=0.0,
            high_recovery_brier=0.0,
            naive_recovery_mae=0.0,
            mae_lift_vs_naive=0.0,
        )

    ordered = holdout.sort_values("date").reset_index(drop=True)
    prev_state = model.bin_numeric("recovery_score", initial_prev_recovery)
    prev_numeric = (
        float(initial_prev_recovery) if initial_prev_recovery is not None else 50.0
    )

    recovery_preds: list[float] = []
    recovery_actuals: list[float] = []
    sleep_preds: list[float] = []
    sleep_actuals: list[float] = []
    high_probs: list[float] = []
    high_actuals: list[float] = []
    naive_preds: list[float] = []

    for row in ordered.to_dict(orient="records"):
        actual_recovery = _safe_float(row.get("recovery_score"))
        actual_sleep = _safe_float(row.get("sleep_performance"))
        evidence = model.input_evidence_from_row(row)
        evidence["prev_recovery"] = prev_state

        sleep_dist = model.predict_sleep_distribution(evidence)
        sleep_prediction = model.expected_sleep_score(sleep_dist)

        recovery_dist = model.predict_recovery_distribution(evidence)
        recovery_prediction = model.expected_recovery_score(recovery_dist)

        if actual_sleep is not None:
            sleep_preds.append(sleep_prediction)
            sleep_actuals.append(actual_sleep)

        if actual_recovery is not None:
            recovery_preds.append(recovery_prediction)
            recovery_actuals.append(actual_recovery)
            high_probs.append(float(recovery_dist.get("high", 0.0)))
            high_actuals.append(
                1.0
                if model.bin_numeric("recovery_score", actual_recovery) == "high"
                else 0.0
            )
            naive_preds.append(prev_numeric)

            prev_numeric = actual_recovery
            prev_state = model.bin_numeric("recovery_score", actual_recovery)
        else:
            prev_numeric = recovery_prediction
            prev_state = model.bin_numeric("recovery_score", recovery_prediction)

    recovery_mae = _mae(recovery_actuals, recovery_preds)
    recovery_rmse = _rmse(recovery_actuals, recovery_preds)
    sleep_mae = _mae(sleep_actuals, sleep_preds)
    brier = _brier(high_actuals, high_probs)
    naive_mae = _mae(recovery_actuals, naive_preds)
    lift = naive_mae - recovery_mae

    return HoldoutMetrics(
        rows=len(recovery_actuals),
        recovery_mae=recovery_mae,
        recovery_rmse=recovery_rmse,
        sleep_mae=sleep_mae,
        high_recovery_brier=brier,
        naive_recovery_mae=naive_mae,
        mae_lift_vs_naive=lift,
    )


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if np.isnan(out):
        return None
    return out


def _mae(actual: list[float], pred: list[float]) -> float:
    if not actual:
        return 0.0
    a = np.array(actual, dtype=float)
    p = np.array(pred, dtype=float)
    return float(np.mean(np.abs(a - p)))


def _rmse(actual: list[float], pred: list[float]) -> float:
    if not actual:
        return 0.0
    a = np.array(actual, dtype=float)
    p = np.array(pred, dtype=float)
    return float(np.sqrt(np.mean((a - p) ** 2)))


def _brier(actual: list[float], prob: list[float]) -> float:
    if not actual:
        return 0.0
    a = np.array(actual, dtype=float)
    p = np.array(prob, dtype=float)
    return float(np.mean((p - a) ** 2))
