"""Quality Review Gate Flask application factory."""
from __future__ import annotations

import uuid
from typing import Any

import structlog
from flask import Flask, Response, g, jsonify, redirect, request, url_for
from flask.typing import ResponseReturnValue

from gate.api import api_bp
from gate.api.errors import register_error_handlers
from gate.auth.models import User
from gate.auth.oidc import init_oauth
from gate.auth.routes import auth_bp
from gate.config import Settings
from gate.dashboard import dashboard_bp
from gate.extensions import DatabaseState, csrf, limiter, login_manager, spec
from gate.logging import configure_logging
from gate.utils.dates_bs import format_bs, format_ktm


def create_app(config: Settings | dict[str, Any] | None = None) -> Flask:
    """Create and configure a Flask application instance.

    Args:
        config: Optional Settings instance or overrides mapping for tests.
    """
    import gate.models  # noqa: F401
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
    login_manager.login_view = "auth.login"
    limiter.init_app(app)
    init_oauth(app, settings)

    def _load_user(user_id: str) -> User | None:
        try:
            uid = uuid.UUID(user_id)
        except ValueError:
            return None
        with db_state.session() as db_session:
            user = db_session.get(User, uid)
            if user is not None and user.is_active:
                return user
            return None

    login_manager.user_loader(_load_user)

    def _unauthorized() -> ResponseReturnValue:
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "error": {
                            "code": "UNAUTHORIZED",
                            "message": "Authentication required.",
                            "correlation_id": getattr(g, "correlation_id", ""),
                        }
                    }
                ),
                401,
            )
        return redirect(url_for("auth.login", next=request.path))

    login_manager.unauthorized_handler(_unauthorized)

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
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.jinja_env.filters["format_ktm"] = format_ktm
    app.jinja_env.filters["format_bs"] = format_bs
    register_error_handlers(app)
    spec.register(app)

    return app
