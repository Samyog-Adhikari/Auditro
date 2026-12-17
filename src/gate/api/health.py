"""Liveness and readiness endpoints."""
from __future__ import annotations

from flask import Blueprint, Response, current_app, jsonify

from gate.config import Settings
from gate.extensions import check_redis, get_db

health_bp = Blueprint("health", __name__)


@health_bp.get("/health")
def health() -> tuple[Response, int]:
    """Return 200 when the Flask process is alive."""
    return jsonify({"status": "ok"}), 200


@health_bp.get("/ready")
def ready() -> tuple[Response, int]:
    """Return 200 when database and Redis dependencies respond."""
    settings: Settings = current_app.extensions["gate_settings"]
    db_ok = get_db(current_app).ping()
    redis_ok = check_redis(settings.redis_url)
    all_ok = db_ok and redis_ok
    status_code = 200 if all_ok else 503
    return (
        jsonify(
            {
                "status": "ready" if all_ok else "not_ready",
                "checks": {"db": db_ok, "redis": redis_ok},
            }
        ),
        status_code,
    )
