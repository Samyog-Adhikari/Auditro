"""Integration tests for M1-T3 Google OIDC, break-glass TOTP, CSRF, and role guards."""
from __future__ import annotations

import pyotp
import pytest
from flask import Flask, jsonify
from flask_wtf.csrf import generate_csrf

from gate import create_app
from gate.api.errors import AccessDeniedError
from gate.auth.decorators import requires_role, requires_rule_approver
from gate.auth.local import encrypt_totp_secret, generate_totp_secret, hash_password
from gate.auth.models import User
from gate.auth.oidc import authenticate_google_userinfo
from gate.config import Settings
from gate.extensions import Base, get_db


def _build_app() -> tuple[Flask, str]:
    secret = "test-secret-key-with-more-than-32-chars"
    app = create_app(
        Settings(
            gate_env="test",
            secret_key=secret,
            database_url="sqlite+pysqlite:///:memory:",
            google_workspace_domain="firm.com.np",
        )
    )
    app.config["WTF_CSRF_ENABLED"] = True

    @app.get("/_csrf")
    def _csrf_ep() -> tuple[object, int]:
        return jsonify({"csrf": generate_csrf()}), 200

    @app.get("/api/v1/_senior-only")
    @requires_role("senior")
    def _senior_only() -> tuple[object, int]:
        return jsonify({"ok": True}), 200

    @app.get("/api/v1/_rule-approver")
    @requires_rule_approver
    def _rule_approver() -> tuple[object, int]:
        return jsonify({"approved": True}), 200

    Base.metadata.create_all(get_db(app).engine)
    return app, secret


def test_oidc_domain_restriction_and_active_user() -> None:
    app, _ = _build_app()
    db = get_db(app)
    with db.session() as session:
        session.add(
            User(
                email="sita@firm.com.np",
                google_email="sita@firm.com.np",
                full_name="Sita",
                role="senior",
                can_approve_rules=True,
            )
        )

    with db.session() as session:
        with pytest.raises(AccessDeniedError):
            authenticate_google_userinfo(
                session,
                {
                    "email": "stranger@gmail.com",
                    "email_verified": True,
                    "sub": "sub-1",
                    "hd": "gmail.com",
                },
                allowed_domain="firm.com.np",
            )
        with pytest.raises(AccessDeniedError):
            authenticate_google_userinfo(
                session,
                {
                    "email": "unknown@firm.com.np",
                    "email_verified": True,
                    "sub": "sub-2",
                    "hd": "firm.com.np",
                },
                allowed_domain="firm.com.np",
            )
        user = authenticate_google_userinfo(
            session,
            {
                "email": "sita@firm.com.np",
                "email_verified": True,
                "sub": "sub-sita",
                "hd": "firm.com.np",
            },
            allowed_domain="firm.com.np",
        )
        assert user.google_sub == "sub-sita"


def test_local_login_requires_totp_and_csrf_and_enforces_roles() -> None:
    app, secret = _build_app()
    junior_totp = generate_totp_secret()
    senior_totp = generate_totp_secret()
    db = get_db(app)
    with db.session() as session:
        session.add_all(
            [
                User(
                    email="junior@firm.com.np",
                    full_name="Junior Staff",
                    role="junior",
                    can_approve_rules=False,
                    password_hash=hash_password("correct-horse-battery-staple"),
                    totp_secret_enc=encrypt_totp_secret(junior_totp, secret),
                ),
                User(
                    email="senior@firm.com.np",
                    full_name="Senior Approver",
                    role="senior",
                    can_approve_rules=True,
                    password_hash=hash_password("senior-horse-battery-staple"),
                    totp_secret_enc=encrypt_totp_secret(senior_totp, secret),
                ),
            ]
        )

    client = app.test_client()

    # Unauthenticated API returns 401 JSON
    assert client.get("/api/v1/auth/me").status_code == 401

    # CSRF blocks POST without token
    assert (
        client.post(
            "/auth/login",
            data={"email": "junior@firm.com.np", "password": "correct-horse-battery-staple"},
        ).status_code
        == 400
    )

    csrf_token = str(client.get("/_csrf").get_json()["csrf"])

    # Step 1: password verified -> redirects to TOTP
    login_resp = client.post(
        "/auth/login",
        data={
            "email": "junior@firm.com.np",
            "password": "correct-horse-battery-staple",
            "csrf_token": csrf_token,
        },
    )
    assert login_resp.status_code == 302
    assert "/auth/totp" in login_resp.headers["Location"]
    assert client.get("/api/v1/auth/me").status_code == 401

    # Wrong TOTP rejected
    bad_totp = client.post(
        "/auth/totp",
        data={"code": "000000", "csrf_token": csrf_token},
    )
    assert bad_totp.status_code == 401

    # Valid TOTP completes login
    ok_totp = client.post(
        "/auth/totp",
        data={"code": pyotp.TOTP(junior_totp).now(), "csrf_token": csrf_token},
    )
    assert ok_totp.status_code == 302

    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.get_json()["role"] == "junior"

    # Junior blocked from senior and rule-approver endpoints
    assert client.get("/api/v1/_senior-only").status_code == 403
    assert client.get("/api/v1/_rule-approver").status_code == 403

    # Logout and sign in as senior approver
    assert client.post("/auth/logout", data={"csrf_token": csrf_token}).status_code == 302
    assert client.get("/api/v1/auth/me").status_code == 401

    csrf_token2 = str(client.get("/_csrf").get_json()["csrf"])
    assert (
        client.post(
            "/auth/login",
            data={
                "email": "senior@firm.com.np",
                "password": "senior-horse-battery-staple",
                "csrf_token": csrf_token2,
            },
        ).status_code
        == 302
    )
    assert (
        client.post(
            "/auth/totp",
            data={"code": pyotp.TOTP(senior_totp).now(), "csrf_token": csrf_token2},
        ).status_code
        == 302
    )
    assert client.get("/api/v1/_senior-only").status_code == 200
    assert client.get("/api/v1/_rule-approver").status_code == 200
