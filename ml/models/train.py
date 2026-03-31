from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Train recovery model (delegates to FastAPI pipeline)")
    parser.add_argument("--etl", action="store_true", help="Run ml/data/etl.py first")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    fastapi_root = repo / "apps" / "backend" / "fastapi"
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    if str(fastapi_root) not in sys.path:
        sys.path.insert(0, str(fastapi_root))
    os.chdir(fastapi_root)
    if args.etl:
        subprocess.run(
            [sys.executable, str(repo / "ml" / "data" / "etl.py")],
            check=False,
        )
    from app.core.config import get_settings
    from app.db.session import init_db, session_scope
    from app.models.ml_pipeline import train_recovery_model

    settings = get_settings()
    settings.ensure_dirs()
    init_db()
    with session_scope() as session:
        result = train_recovery_model(session, settings)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
