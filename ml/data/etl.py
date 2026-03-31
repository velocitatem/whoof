from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import yaml
from sqlalchemy import select

from alveslib.db.models import DailyFeature
from alveslib.db.session import configure_engine, init_db, session_scope


def _resolve_db_url() -> str:
    return os.getenv("RECOVERY_DB_URL") or os.getenv("DATABASE_URL") or ""


def load_daily_features_frame() -> pd.DataFrame:
    db_url = _resolve_db_url()
    if not db_url:
        data_dir = Path(os.getenv("RECOVERY_DATA_DIR", "data/recovery"))
        db_url = f"sqlite:///{(data_dir / 'recovery.db').as_posix()}"
    configure_engine(db_url)
    init_db()
    with session_scope() as session:
        stmt = select(DailyFeature).order_by(DailyFeature.date.asc())
        rows = list(session.scalars(stmt))
    if not rows:
        return pd.DataFrame()
    cols = [c.name for c in DailyFeature.__table__.columns if c.name not in ("created_at", "updated_at")]
    return pd.DataFrame([{c: getattr(r, c) for c in cols} for r in rows])


def build_supervised_matrix(
    frame: pd.DataFrame, *, val_days: int = 14
) -> dict[str, torch.Tensor | list[str] | list]:
    if frame.empty or "recovery_score" not in frame.columns:
        raise RuntimeError("No recovery_score history in daily_features")
    df = frame.sort_values("date").reset_index(drop=True)
    df["lag_1"] = df["recovery_score"].shift(1)
    df["lag_7"] = df["recovery_score"].shift(7)
    df["dow"] = pd.to_datetime(df["date"]).dt.dayofweek
    numeric_cols = [
        c
        for c in df.columns
        if c not in ("date", "recovery_score") and str(df[c].dtype).startswith(("float", "int"))
    ]
    feature_cols = [c for c in numeric_cols if c != "recovery_score"] + ["lag_1", "lag_7", "dow"]
    df2 = df.dropna(subset=["lag_1", "recovery_score"]).copy()
    for c in feature_cols:
        if c in df2.columns:
            df2[c] = pd.to_numeric(df2[c], errors="coerce").fillna(0.0)
    y = df2["recovery_score"].shift(-1)
    mask = y.notna()
    df2 = df2[mask]
    y = y[mask]
    X = df2[feature_cols].to_numpy(dtype=np.float32)
    yv = y.to_numpy(dtype=np.float32)
    split = max(len(X) - val_days, 1)
    return {
        "X_train": torch.from_numpy(X[:split]),
        "y_train": torch.from_numpy(yv[:split]),
        "X_val": torch.from_numpy(X[split:]),
        "y_val": torch.from_numpy(yv[split:]),
        "feature_names": feature_cols,
        "dates": [str(d) for d in df2["date"].tolist()],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build training tensor dataset from recovery DB")
    parser.add_argument("--config", default="ml/configs/data/default.yaml")
    parser.add_argument("--output", default="ml/data/processed")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    frame = load_daily_features_frame()
    blob = build_supervised_matrix(frame, val_days=int(cfg.get("val_days", 14)))
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "dataset.pt"
    torch.save(blob, path)
    key_src = json.dumps(
        {"rows": len(frame), "cols": list(frame.columns)}, sort_keys=True
    )
    meta = {
        "dataset_path": str(path),
        "fingerprint": hashlib.sha256(key_src.encode()).hexdigest()[:16],
        "feature_count": len(blob["feature_names"]),
    }
    with open(output_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


if __name__ == "__main__":
    main()
