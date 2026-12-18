"""System status API endpoint (`/api/v1/system/status`)."""
from __future__ import annotations

from typing import Any

from flask import Blueprint, current_app, jsonify
from flask.typing import ResponseReturnValue

from gate.auth.decorators import login_required
from gate.config import Settings
from gate.extensions import check_redis

system_api_bp = Blueprint("system_api", __name__, url_prefix="/system")


def compute_system_status(app_settings: Settings) -> dict[str, Any]:
    """Compute live component health and banner items for dashboard display."""
    banners: list[dict[str, Any]] = []
    redis_ok = check_redis(app_settings.redis_url)
    drive_ok = bool(app_settings.drive_shared_drive_id) or app_settings.gate_env != "prod"
    drive_status = "ok" if drive_ok else "degraded"
    mail_status = "ok" if app_settings.imap_host or app_settings.gate_env != "prod" else "degraded"
    ocr_status = "ok" if redis_ok or app_settings.gate_env == "test" else "degraded"

    if not redis_ok and app_settings.gate_env != "test":
        banners.append(
            {
                "component": "ocr",
                "level": "down",
                "message": "Queue broker (Redis) is unreachable; background workers paused.",
                "since": None,
            }
        )

    return {
        "drive": drive_status,
        "mail": mail_status,
        "ocr": ocr_status,
        "banners": banners,
    }


@system_api_bp.get("/status")
@login_required
def system_status() -> ResponseReturnValue:
    """Return Drive, mail, and OCR poller status for the dashboard banner."""
    settings: Settings = current_app.extensions["gate_settings"]
    return jsonify(compute_system_status(settings)), 200
