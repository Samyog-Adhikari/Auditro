"""Google Workspace OIDC configuration and domain-restricted user verification."""
from __future__ import annotations

from typing import Any

from authlib.integrations.flask_client import OAuth
from flask import Flask
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from gate.api.errors import AccessDeniedError
from gate.audit.service import record_audit
from gate.auth.models import User
from gate.config import Settings
from gate.utils.dates_bs import utc_now

oauth = OAuth()


def init_oauth(app: Flask, settings: Settings) -> None:
    """Register Google OIDC provider when client credentials are configured."""
    oauth.init_app(app)
    if settings.google_oauth_client_id and settings.google_oauth_client_secret:
        oauth.register(
            name="google",
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret,
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )


def authenticate_google_userinfo(
    session: Session,
    userinfo: dict[str, Any],
    *,
    allowed_domain: str,
    ip: str | None = None,
    correlation_id: str = "",
) -> User:
    """Verify Google OIDC claims against domain policy and active users table."""
    email = str(userinfo.get("email") or "").strip().lower()
    email_verified = bool(userinfo.get("email_verified"))
    sub = str(userinfo.get("sub") or "").strip()
    hosted_domain = str(userinfo.get("hd") or "").strip().lower()

    if not email or not email_verified or not sub:
        raise AccessDeniedError("Google account missing verified email or subject claim.")

    expected_domain = allowed_domain.strip().lower()
    if expected_domain:
        email_domain = email.split("@", 1)[-1]
        if email_domain != expected_domain or (hosted_domain and hosted_domain != expected_domain):
            record_audit(
                session,
                action="auth.oidc.denied_domain",
                entity_type="auth",
                entity_id=email,
                after={"reason": "domain_mismatch"},
                ip=ip,
                correlation_id=correlation_id,
            )
            raise AccessDeniedError("Google account is outside the firm Workspace domain.")

    user = session.execute(
        select(User).where(
            or_(
                User.google_sub == sub,
                User.google_email == email,
                User.email == email,
            )
        )
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        record_audit(
            session,
            action="auth.oidc.denied_user",
            entity_type="auth",
            entity_id=email,
            after={"reason": "inactive_or_unknown"},
            ip=ip,
            correlation_id=correlation_id,
        )
        raise AccessDeniedError("User account is not provisioned or is inactive.")

    user.google_sub = sub
    if not user.google_email:
        user.google_email = email
    user.last_login_at = utc_now()
    record_audit(
        session,
        action="auth.login.google",
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
        after={"method": "google_oidc"},
        ip=ip,
        correlation_id=correlation_id,
    )
    session.flush()
    return user
