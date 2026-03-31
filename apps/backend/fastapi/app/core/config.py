from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


def _load_env_files() -> None:
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
        Path(__file__).resolve().parents[5] / ".env",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.exists():
            load_dotenv(resolved, override=False)


def _env_csv(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_name: str
    backend_host: str
    backend_port: int
    cors_origins: tuple[str, ...]
    timezone: str
    data_dir: Path
    reports_dir: Path
    models_dir: Path
    db_url: str
    default_forecast_days: int
    valley_threshold: float
    whoop_token_url: str
    whoop_api_base: str
    whoop_endpoints: tuple[str, ...]
    whoop_since_param: str
    whoop_next_param: str
    whoop_limit_param: str
    whoop_page_limit: int
    whoop_lookback_hours: int
    whoop_request_timeout: int
    whoop_rate_limit_sleep: float
    calendar_id: str
    calendar_sync_lookback_days: int
    gmail_sync_lookback_days: int
    google_authorized_user_json: str | None
    google_authorized_user_file: str | None
    google_oauth_redirect_uri: str
    webapp_base_url: str
    retrain_every_days: int

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_env_files()

    data_dir = Path(os.getenv("RECOVERY_DATA_DIR", "data/recovery"))
    reports_dir = Path(os.getenv("RECOVERY_REPORTS_DIR", str(data_dir / "reports")))
    models_dir = Path(os.getenv("RECOVERY_MODELS_DIR", str(data_dir / "models")))

    db_url = os.getenv("RECOVERY_DB_URL")
    if not db_url:
        db_url = f"sqlite:///{(data_dir / 'recovery.db').as_posix()}"

    return Settings(
        app_name=os.getenv("APP_NAME", "whoof-recovery"),
        backend_host=os.getenv("BACKEND_HOST", "0.0.0.0"),
        backend_port=int(os.getenv("BACKEND_PORT", "9812")),
        cors_origins=_env_csv("BACKEND_CORS_ORIGINS", "*"),
        timezone=os.getenv("RECOVERY_TIMEZONE", "UTC"),
        data_dir=data_dir,
        reports_dir=reports_dir,
        models_dir=models_dir,
        db_url=db_url,
        default_forecast_days=int(os.getenv("RECOVERY_FORECAST_DAYS", "14")),
        valley_threshold=float(os.getenv("RECOVERY_VALLEY_THRESHOLD", "45")),
        whoop_token_url=os.getenv(
            "WHOOP_TOKEN_URL", "https://api.prod.whoop.com/oauth/oauth2/token"
        ),
        whoop_api_base=os.getenv(
            "WHOOP_API_BASE", "https://api.prod.whoop.com/developer"
        ),
        whoop_endpoints=_env_csv("WHOOP_ENDPOINTS", "recovery,sleep,workout"),
        whoop_since_param=os.getenv("WHOOP_SINCE_PARAM", "start"),
        whoop_next_param=os.getenv("WHOOP_NEXT_PARAM", "nextToken"),
        whoop_limit_param=os.getenv("WHOOP_LIMIT_PARAM", "limit"),
        whoop_page_limit=int(os.getenv("WHOOP_PAGE_LIMIT", "25")),
        whoop_lookback_hours=int(os.getenv("WHOOP_LOOKBACK_HOURS", "48")),
        whoop_request_timeout=int(os.getenv("WHOOP_REQUEST_TIMEOUT", "30")),
        whoop_rate_limit_sleep=float(os.getenv("WHOOP_RATE_LIMIT_SLEEP", "0.7")),
        calendar_id=os.getenv("GOOGLE_CALENDAR_ID", "primary"),
        calendar_sync_lookback_days=int(
            os.getenv("GOOGLE_CALENDAR_SYNC_LOOKBACK_DAYS", "120")
        ),
        gmail_sync_lookback_days=int(os.getenv("GMAIL_SYNC_LOOKBACK_DAYS", "30")),
        google_authorized_user_json=os.getenv("GOOGLE_AUTHORIZED_USER_JSON"),
        google_authorized_user_file=os.getenv(
            "GOOGLE_AUTHORIZED_USER_FILE",
            str(data_dir / "google" / "authorized_user.json"),
        ),
        google_oauth_redirect_uri=os.getenv(
            "GOOGLE_OAUTH_REDIRECT_URI", "http://localhost:9812/auth/google/callback"
        ),
        webapp_base_url=os.getenv("WEBAPP_BASE_URL", "http://localhost:3000"),
        retrain_every_days=int(os.getenv("RECOVERY_RETRAIN_EVERY_DAYS", "7")),
    )
