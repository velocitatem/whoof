import os

import uvicorn
from dotenv import load_dotenv
from app.api.main import app
from app.core.config import get_settings

load_dotenv()

if __name__ == "__main__":
    settings = get_settings()
    reload_enabled = os.getenv("BACKEND_RELOAD", "false").lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    uvicorn.run(
        "app.api.main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=reload_enabled,
    )
