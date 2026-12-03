"""Levanta la API en 127.0.0.1:8000:  python -m app  (puerto: BOT_PUERTO_API)."""
import os

import uvicorn

from app.api.main import crear_app
from app.config import HOST

if __name__ == "__main__":
    uvicorn.run(crear_app(), host=HOST, port=int(os.environ.get("BOT_PUERTO_API", "8000")))
