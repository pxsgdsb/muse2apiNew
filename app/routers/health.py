"""Health / readiness endpoints (no auth)."""

from __future__ import annotations

from fastapi import APIRouter, Response

from app import __version__
from app.config import get_settings
from app.db import db_path, get_db, uses_postgres

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    settings = get_settings()
    return {
        "ok": True,
        "service": "muse-proxy",
        "version": __version__,
        "db": "postgresql" if uses_postgres() else db_path().name,
        "engine_backend": str(getattr(settings, "engine_backend", "local") or "local").strip().lower(),
        "upstream": "",  # P5: always empty
        "outbound_keys_configured": bool(settings.outbound_keys()),
        "upstream_key_configured": False,
    }


@router.get("/readyz")
def readyz(response: Response) -> dict:
    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'"
            ).fetchone()
        ready = row is not None
    except Exception:
        ready = False
    if not ready:
        response.status_code = 503
    return {"ok": ready, "db_exists": ready}
