"""Thin dashboard routes (template context contracts added per milestone)."""
from __future__ import annotations

from flask import Blueprint, Response, jsonify

dashboard_bp = Blueprint(
    "dashboard",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)


@dashboard_bp.get("/partials/system-status")
def system_status_partial() -> tuple[Response, int]:
    """Placeholder banner endpoint expanded when UI shell and system checks land."""
    return jsonify({"drive": "ok", "mail": "ok", "ocr": "ok", "banners": []}), 200
