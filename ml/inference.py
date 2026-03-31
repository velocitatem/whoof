from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel, Field

_ML_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _ML_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
_FASTAPI = _REPO_ROOT / "apps" / "backend" / "fastapi"
if str(_FASTAPI) not in sys.path:
    sys.path.insert(0, str(_FASTAPI))

app = FastAPI(title="Whoof ML Inference", version="0.1.0")


class HealthResponse(BaseModel):
    status: str
    weights: str | None = None


class PredictRequest(BaseModel):
    days: int = Field(default=14, ge=1, le=30)


@app.get("/health")
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        weights=os.getenv("ML_LATEST_WEIGHTS_PATH"),
    )


@app.post("/predict")
def predict(body: PredictRequest) -> dict[str, object]:
    from app.core.config import get_settings
    from app.db.session import init_db, session_scope
    from app.models.ml_pipeline import generate_prediction_batch

    settings = get_settings()
    init_db()
    with session_scope() as session:
        out = generate_prediction_batch(session, settings, days=body.days)
    return {"status": "ok", "batch": out}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("inference:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
