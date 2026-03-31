from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train Bayesian recovery model and save artifact"
    )
    parser.add_argument(
        "--artifact-path",
        type=str,
        default="ml/data/processed/bayesian_model.json",
        help="Destination path for model artifact JSON",
    )
    parser.add_argument(
        "--holdout-days",
        type=int,
        default=0,
        help="Optional holdout days to exclude from training",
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

    settings = get_settings()
    init_db()

    with session_scope() as session:
        frame = build_daily_frame(session, settings.timezone)

    if frame.empty:
        raise RuntimeError("No rows available to train Bayesian model")

    if args.holdout_days > 0:
        train_frame, _ = split_train_holdout(frame, holdout_days=args.holdout_days)
    else:
        train_frame = frame
    if train_frame.empty:
        raise RuntimeError("Train frame is empty after holdout split")

    model = BayesianRecoveryModel(smoothing=1.0)
    fit_stats = model.fit(train_frame)

    artifact = {
        "fit": asdict(fit_stats),
        "model": model.to_artifact(),
    }

    output_path = Path(args.artifact_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "artifact_path": str(output_path),
                "fit": asdict(fit_stats),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
