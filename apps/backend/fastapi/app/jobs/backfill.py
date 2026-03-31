from __future__ import annotations

import argparse
import json
from datetime import timedelta

from app.core.config import get_settings
from app.core.time import to_iso_z, utc_now
from app.db.repository import set_sync_state
from app.db.session import init_db, session_scope
from app.jobs.daily_run import run_daily_pipeline


def run_backfill(*, days: int, forecast_days: int | None = None) -> dict[str, object]:
    settings = get_settings()
    settings.ensure_dirs()
    init_db()

    backfill_start = utc_now() - timedelta(days=max(days, 1))
    with session_scope() as session:
        for endpoint in settings.whoop_endpoints:
            set_sync_state(
                session,
                f"whoop.{endpoint}.last_success_at",
                to_iso_z(backfill_start),
            )
        set_sync_state(session, "calendar.sync_token", "")
        set_sync_state(session, "gmail.history_id", "")

    result = run_daily_pipeline(forecast_days=forecast_days, force_retrain=True)
    result["backfill_days"] = days
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run pipeline backfill")
    parser.add_argument(
        "--days", type=int, default=120, help="How many days to backfill"
    )
    parser.add_argument("--forecast-days", type=int, default=None)
    args = parser.parse_args()

    result = run_backfill(days=args.days, forecast_days=args.forecast_days)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
