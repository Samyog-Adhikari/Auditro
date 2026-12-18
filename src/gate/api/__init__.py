"""Versioned REST API blueprint (`/api/v1`)."""
from __future__ import annotations

from flask import Blueprint

from gate.api.auth import auth_api_bp
from gate.api.clients import clients_api_bp
from gate.api.health import health_bp
from gate.api.system import system_api_bp
from gate.api.tickets import tickets_api_bp

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")
api_bp.register_blueprint(health_bp)
api_bp.register_blueprint(auth_api_bp)
api_bp.register_blueprint(system_api_bp)
api_bp.register_blueprint(clients_api_bp)
api_bp.register_blueprint(tickets_api_bp)
