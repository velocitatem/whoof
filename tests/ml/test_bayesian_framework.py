from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from ml.models.bayesian import BayesianRecoveryModel
from ml.models.metrics import evaluate_holdout
from ml.models.simulator import MonteCarloSimulator


def _synthetic_frame(days: int = 90) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    start = date(2025, 1, 1)
    rows: list[dict[str, float | int | date]] = []

    for idx in range(days):
        calendar_minutes = int(rng.integers(60, 360))
        calendar_late_meetings = int(rng.integers(0, 3))
        email_critical_count = int(rng.integers(0, 5))
        email_after_hours_count = int(rng.integers(0, 6))
        email_incoming_count = int(rng.integers(5, 40))
        workout_strain = float(rng.uniform(5, 20))

        sleep = (
            92
            - (calendar_minutes * 0.06)
            - (calendar_late_meetings * 1.7)
            - (email_critical_count * 1.4)
            + rng.normal(0, 4.0)
        )
        sleep = max(20.0, min(98.0, sleep))

        recovery = (
            0.58 * sleep
            - 0.55 * workout_strain
            - 0.35 * email_after_hours_count
            + rng.normal(0, 4.5)
            + 18.0
        )
        recovery = max(5.0, min(99.0, recovery))

        rows.append(
            {
                "date": start + timedelta(days=idx),
                "calendar_minutes": calendar_minutes,
                "calendar_late_meetings": calendar_late_meetings,
                "email_critical_count": email_critical_count,
                "email_after_hours_count": email_after_hours_count,
                "email_incoming_count": email_incoming_count,
                "workout_strain": workout_strain,
                "sleep_performance": sleep,
                "recovery_score": recovery,
            }
        )

    return pd.DataFrame(rows)


def test_bayesian_model_predicts_distribution() -> None:
    frame = _synthetic_frame()
    model = BayesianRecoveryModel()
    model.fit(frame.iloc[:-14].copy())

    dist = model.predict_recovery_distribution(
        {
            "calendar_load": "high",
            "email_load": "medium",
            "workout_load": "medium",
            "prev_recovery": "medium",
        }
    )

    assert set(dist) == {"low", "medium", "high"}
    assert abs(sum(dist.values()) - 1.0) < 1e-6
    assert all(0.0 <= p <= 1.0 for p in dist.values())


def test_holdout_metrics_runs() -> None:
    frame = _synthetic_frame()
    train = frame.iloc[:-14].copy()
    holdout = frame.iloc[-14:].copy()

    model = BayesianRecoveryModel()
    model.fit(train)
    metrics = evaluate_holdout(
        model,
        holdout,
        initial_prev_recovery=float(train["recovery_score"].iloc[-1]),
    )

    assert metrics.rows == 14
    assert metrics.recovery_mae >= 0.0
    assert metrics.recovery_rmse >= 0.0
    assert metrics.high_recovery_brier >= 0.0


def test_simulator_optimizes_route() -> None:
    frame = _synthetic_frame()
    model = BayesianRecoveryModel()
    model.fit(frame.iloc[:-14].copy())

    simulator = MonteCarloSimulator(model, seed=4)
    plan = simulator.optimize_route(
        horizon_days=3,
        iterations=200,
        initial_prev_recovery="medium",
    )

    assert len(plan.inputs) == 3
    assert len(plan.day_results) == 3
    assert plan.objective_total != 0.0
