"""Quality Review Gate Flask application factory."""
from __future__ import annotations

import uuid
from typing import Any

import structlog
from flask import Flask, Response, g, request

from gate.api import api_bp
from gate.api.errors import register_error_handlers
from gate.config import Settings
from gate.dashboard import dashboard_bp
from gate.extensions import DatabaseState, csrf, limiter, login_manager, spec
from gate.logging import configure_logging


def create_app(config: Settings | dict[str, Any] | None = None) -> Flask:
    """Create and configure a Flask application instance.

    Args:
        config: Optional Settings instance or overrides mapping for tests.
    """
    if isinstance(config, Settings):
        settings = config
    elif isinstance(config, dict):
        settings = Settings(**config)
    else:
        settings = Settings()

    configure_logging()

    app = Flask(__name__, static_folder=None)
    app.config["SECRET_KEY"] = settings.secret_key
    app.config["TESTING"] = settings.gate_env == "test"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = settings.gate_env == "prod"
    app.config["MAX_CONTENT_LENGTH"] = settings.attachment_max_mb * 1024 * 1024
    app.config["RATELIMIT_STORAGE_URI"] = (
        "memory://" if settings.gate_env == "test" else settings.redis_url
    )

    db_state = DatabaseState(settings.database_url)
    app.extensions["gate_settings"] = settings
    app.extensions["gate_db"] = db_state

    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "dashboard.login"
    limiter.init_app(app)

    def _load_stub_user(_user_id: str) -> None:
        return None

    login_manager.user_loader(_load_stub_user)

    @app.before_request
    def _bind_correlation_id() -> None:
        corr_id = request.headers.get("X-Correlation-ID") or f"req-{uuid.uuid4().hex[:12]}"
        g.correlation_id = corr_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(correlation_id=corr_id)

    @app.after_request
    def _attach_correlation_header(response: Response) -> Response:
        corr_id = getattr(g, "correlation_id", "")
        if corr_id:
            response.headers["X-Correlation-ID"] = corr_id
        return response

    app.register_blueprint(api_bp)
    app.register_blueprint(dashboard_bp)
    register_error_handlers(app)
    spec.register(app)

    return app
