import os
import sys
import time
from pathlib import Path

from celery import Celery
from celery.schedules import crontab
from dotenv import load_dotenv

load_dotenv()

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
app = Celery("worker", broker=redis_url, backend=redis_url)


def _fastapi_root() -> Path:
    here = Path(__file__).resolve()
    for base in here.parents:
        candidate = base / "apps" / "backend" / "fastapi"
        if candidate.is_dir():
            return candidate
    raise RuntimeError("Cannot find apps/backend/fastapi relative to worker")


_FASTAPI = _fastapi_root()
_REPO = _FASTAPI.parent.parent.parent
for p in (_REPO, _FASTAPI):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _run_daily_pipeline() -> dict:
    os.chdir(_FASTAPI)
    from app.jobs.daily_run import run_daily_pipeline

    return run_daily_pipeline()


def _run_retrain() -> dict:
    os.chdir(_FASTAPI)
    from app.jobs.retrain import run_retrain

    return run_retrain()


@app.task(name="worker.worker.run_daily_pipeline_task")
def run_daily_pipeline_task() -> dict:
    return _run_daily_pipeline()


@app.task(name="worker.worker.run_retrain_task")
def run_retrain_task() -> dict:
    return _run_retrain()


@app.task(name="worker.worker.run_forecast_only_task")
def run_forecast_only_task() -> dict:
    os.chdir(_FASTAPI)
    from app.core.config import get_settings
    from app.db.session import init_db, session_scope
    from app.models.ml_pipeline import generate_prediction_batch

    settings = get_settings()
    init_db()
    with session_scope() as session:
        return generate_prediction_batch(
            session, settings, days=settings.default_forecast_days
        )


@app.task
def simple_task(message: str) -> str:
    time.sleep(1)
    return f"Processed: {message}"


app.conf.beat_schedule = {
    "daily-pipeline": {
        "task": "worker.worker.run_daily_pipeline_task",
        "schedule": crontab(hour=4, minute=0),
    },
    "weekly-retrain": {
        "task": "worker.worker.run_retrain_task",
        "schedule": crontab(day_of_week=1, hour=5, minute=0),
    },
}

if __name__ == "__main__":
    app.start()
