from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate Bayesian recovery model on holdout window"
    )
    parser.add_argument(
        "--holdout-days",
        type=int,
        default=14,
        help="Number of most recent days to hold out for validation",
    )
    parser.add_argument(
        "--horizon",
        type=int,
        default=7,
        help="Optimization horizon in days",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=700,
        help="Monte Carlo iterations per day",
    )
    parser.add_argument(
        "--report-path",
        type=str,
        default="",
        help="Optional path to save evaluation report JSON",
    )
    args = parser.parse_args()

    repo = Path(__file__).resolve().parents[2]
    fastapi_root = repo / "apps" / "backend" / "fastapi"
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    if str(fastapi_root) not in sys.path:
        sys.path.insert(0, str(fastapi_root))

    os.chdir(fastapi_root)

    from app.core.config import get_settings
    from app.db.session import init_db, session_scope
    from ml.data.dataset import build_daily_frame, split_train_holdout
    from ml.models.bayesian import BayesianRecoveryModel
    from ml.models.metrics import evaluate_holdout
    from ml.models.simulator import MonteCarloSimulator, OptimizationTarget

    settings = get_settings()
    init_db()

    with session_scope() as session:
        frame = build_daily_frame(session, settings.timezone)

    if frame.empty:
        raise RuntimeError("No rows available to evaluate Bayesian model")

    train_frame, holdout_frame = split_train_holdout(
        frame, holdout_days=args.holdout_days
    )
    if train_frame.empty:
        raise RuntimeError("Not enough data to train before holdout split")

    model = BayesianRecoveryModel(smoothing=1.0)
    fit_stats = model.fit(train_frame)

    recovery_series = train_frame["recovery_score"].dropna()
    if recovery_series.empty:
        raise RuntimeError("Train frame has no recovery_score values")
    initial_prev = float(recovery_series.iloc[-1])
    metrics = evaluate_holdout(
        model,
        holdout_frame,
        initial_prev_recovery=initial_prev,
    )

    simulator = MonteCarloSimulator(model, seed=42)
    target = OptimizationTarget()
    optimized = simulator.optimize_route(
        horizon_days=max(1, args.horizon),
        iterations=max(100, args.iterations),
        initial_prev_recovery=model.bin_numeric("recovery_score", initial_prev),
        target=target,
    )

    report = {
        "fit": asdict(fit_stats),
        "holdout": asdict(metrics),
        "optimization_target": asdict(target),
        "optimization": {
            "objective_total": optimized.objective_total,
            "inputs": [asdict(item) for item in optimized.inputs],
            "day_results": [asdict(item) for item in optimized.day_results],
        },
    }

    output = json.dumps(report, indent=2)
    print(output)

    if args.report_path:
        destination = Path(args.report_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(output + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
