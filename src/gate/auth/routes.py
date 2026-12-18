"""Browser authentication routes for Google OIDC and break-glass TOTP login."""
from __future__ import annotations

import uuid
from typing import Any, cast

from flask import (
    Blueprint,
    current_app,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask import session as flask_session
from flask.typing import ResponseReturnValue
from flask_login import current_user, login_user, logout_user
from jinja2 import TemplateNotFound
from sqlalchemy import select

from gate.api.errors import AccessDeniedError
from gate.audit.service import record_audit
from gate.auth.decorators import login_required
from gate.auth.local import verify_password, verify_totp_code
from gate.auth.models import User
from gate.auth.oidc import authenticate_google_userinfo, oauth
from gate.config import Settings
from gate.extensions import get_db, limiter
from gate.utils.dates_bs import utc_now

auth_bp = Blueprint("auth", __name__)


def _safe_next_url(candidate: str | None) -> str:
    if candidate and candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return "/tickets"


def _render_or_fallback(template_name: str, fallback_body: str, **context: Any) -> str:
    try:
        return render_template(template_name, **context)
    except TemplateNotFound:
        return fallback_body


@auth_bp.get("/login")
def login() -> ResponseReturnValue:
    """Render the login screen with Google Workspace Sign-In and break-glass form."""
    if getattr(current_user, "is_authenticated", False):
        return redirect("/tickets")
    settings: Settings = current_app.extensions["gate_settings"]
    google_enabled = bool(
        settings.google_oauth_client_id and settings.google_oauth_client_secret
    )
    next_url = _safe_next_url(request.args.get("next"))
    error = request.args.get("error")
    html = _render_or_fallback(
        "auth/login.html",
        "<h1>Quality Review Gate Login</h1>",
        google_login_enabled=google_enabled,
        error=error,
        next_url=next_url,
    )
    return html, 200


@auth_bp.post("/auth/login")
@limiter.limit("10/minute")
def local_login() -> ResponseReturnValue:
    """Authenticate break-glass local user password and require mandatory TOTP step."""
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    next_url = _safe_next_url(request.form.get("next_url"))
    settings: Settings = current_app.extensions["gate_settings"]
    google_enabled = bool(
        settings.google_oauth_client_id and settings.google_oauth_client_secret
    )

    db = get_db(current_app)
    with db.session() as db_session:
        user = db_session.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            record_audit(
                db_session,
                action="auth.login.local_failed",
                entity_type="auth",
                entity_id=email or "unknown",
                ip=request.remote_addr,
                correlation_id=getattr(g, "correlation_id", ""),
            )
            html = _render_or_fallback(
                "auth/login.html",
                "Invalid credentials.",
                google_login_enabled=google_enabled,
                error="Invalid email or password.",
                next_url=next_url,
            )
            return html, 401

        if not user.totp_secret_enc:
            html = _render_or_fallback(
                "auth/login.html",
                "TOTP not enrolled.",
                google_login_enabled=google_enabled,
                error="TOTP 2FA must be enrolled before local login.",
                next_url=next_url,
            )
            return html, 403

        flask_session["pending_totp_user_id"] = str(user.id)
        flask_session["pending_next_url"] = next_url

    return redirect(url_for("auth.totp"))


@auth_bp.route("/auth/totp", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def totp() -> ResponseReturnValue:
    """Verify mandatory 6-digit TOTP code for break-glass local login."""
    pending_id = flask_session.get("pending_totp_user_id")
    if not pending_id:
        return redirect(url_for("auth.login"))

    next_url = _safe_next_url(flask_session.get("pending_next_url"))
    if request.method == "GET":
        html = _render_or_fallback(
            "auth/totp.html",
            "<h1>Enter TOTP Code</h1>",
            error=None,
            next_url=next_url,
        )
        return html, 200

    code = request.form.get("code") or ""
    settings: Settings = current_app.extensions["gate_settings"]
    db = get_db(current_app)
    with db.session() as db_session:
        user = db_session.get(User, uuid.UUID(pending_id))
        if user is None or not user.is_active:
            flask_session.pop("pending_totp_user_id", None)
            return redirect(url_for("auth.login"))

        if not verify_totp_code(user.totp_secret_enc, code, settings.secret_key):
            record_audit(
                db_session,
                action="auth.totp.failed",
                entity_type="user",
                entity_id=user.id,
                actor_id=user.id,
                ip=request.remote_addr,
                correlation_id=getattr(g, "correlation_id", ""),
            )
            html = _render_or_fallback(
                "auth/totp.html",
                "Invalid TOTP code.",
                error="Invalid 6-digit authentication code.",
                next_url=next_url,
            )
            return html, 401

        user.last_login_at = utc_now()
        record_audit(
            db_session,
            action="auth.login.local",
            entity_type="user",
            entity_id=user.id,
            actor_id=user.id,
            after={"method": "local_totp"},
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
        login_user(user)

    flask_session.pop("pending_totp_user_id", None)
    flask_session.pop("pending_next_url", None)
    return redirect(next_url)


@auth_bp.get("/auth/google")
def google_login() -> ResponseReturnValue:
    """Start Google Workspace OIDC authorization flow."""
    google_client = oauth.create_client("google")
    if google_client is None:
        return redirect(url_for("auth.login", error="Google Sign-In is not configured."))
    flask_session["oidc_next_url"] = _safe_next_url(request.args.get("next"))
    redirect_uri = url_for("auth.google_callback", _external=True)
    return cast(ResponseReturnValue, google_client.authorize_redirect(redirect_uri))


@auth_bp.get("/auth/google/callback")
def google_callback() -> ResponseReturnValue:
    """Handle Google OIDC callback, enforce domain and provisioning, and sign in."""
    google_client = oauth.create_client("google")
    if google_client is None:
        return redirect(url_for("auth.login", error="Google Sign-In is not configured."))
    token = google_client.authorize_access_token()
    userinfo = token.get("userinfo") or google_client.userinfo()
    settings: Settings = current_app.extensions["gate_settings"]
    next_url = _safe_next_url(flask_session.pop("oidc_next_url", None))

    db = get_db(current_app)
    with db.session() as db_session:
        try:
            user = authenticate_google_userinfo(
                db_session,
                dict(userinfo),
                allowed_domain=settings.google_workspace_domain,
                ip=request.remote_addr,
                correlation_id=getattr(g, "correlation_id", ""),
            )
        except AccessDeniedError as exc:
            return redirect(url_for("auth.login", error=exc.message))
        login_user(user)
    return redirect(next_url)


@auth_bp.post("/auth/logout")
@login_required
def logout() -> ResponseReturnValue:
    """Log out the current user and write an audit entry."""
    actor_id = getattr(current_user, "id", None)
    db = get_db(current_app)
    with db.session() as db_session:
        record_audit(
            db_session,
            action="auth.logout",
            entity_type="user",
            entity_id=str(actor_id or "unknown"),
            actor_id=actor_id,
            ip=request.remote_addr,
            correlation_id=getattr(g, "correlation_id", ""),
        )
    logout_user()
    return redirect(url_for("auth.login"))
