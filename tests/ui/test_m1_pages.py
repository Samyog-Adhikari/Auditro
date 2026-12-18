"""UI rendering, CSRF, and role-gating tests for M1-T5 dashboard pages."""
from __future__ import annotations

import uuid

from flask import Flask
from flask.testing import FlaskClient

from gate import create_app
from gate.auth.models import User
from gate.clients.models import Client, ClientService
from gate.config import Settings
from gate.extensions import Base, get_db
from gate.tickets.models import Finding
from gate.tickets.services import create_ticket, transition_ticket
from gate.tickets.state_machine import TransitionContext


def _setup_ui_app() -> tuple[Flask, dict[str, uuid.UUID]]:
    app = create_app(
        Settings(
            gate_env="test",
            secret_key="test-secret-key-with-more-than-32-chars",
            database_url="sqlite+pysqlite:///:memory:",
            google_oauth_client_id="cid",
            google_oauth_client_secret="csec",
        )
    )
    app.config["WTF_CSRF_ENABLED"] = True
    db = get_db(app)
    Base.metadata.create_all(db.engine)

    ids: dict[str, uuid.UUID] = {}
    with db.session() as session:
        junior = User(email="jr@firm.com.np", full_name="Junior Staff", role="junior")
        senior = User(email="sr@firm.com.np", full_name="Senior Staff", role="senior")
        admin = User(email="ad@firm.com.np", full_name="Admin Staff", role="admin")
        client = Client(code="ACME", legal_name="Acme Nepal Pvt Ltd", pan="123456789")
        session.add_all([junior, senior, admin, client])
        session.flush()

        session.add(
            ClientService(
                client_id=client.id,
                service_name="Monthly Bookkeeping",
                default_rate="3250.00",
                unit="month",
                vat_applicable=True,
            )
        )
        t_err = create_ticket(
            session,
            gate="bill",
            origin="mail",
            client_id=client.id,
            submitter_id=junior.id,
            bs_year=2083,
        )
        transition_ticket(session, t_err.id, "Ingesting", actor_id=admin.id)
        transition_ticket(session, t_err.id, "Extracting", actor_id=admin.id)
        transition_ticket(session, t_err.id, "AutoChecking", actor_id=admin.id)
        transition_ticket(
            session,
            t_err.id,
            "Error",
            actor_id=admin.id,
            context=TransitionContext(reason="Worker timeout"),
        )
        session.add(
            Finding(
                round_id=t_err.rounds[0].id,
                rule_id="BILL-014",
                severity="blocker",
                message="VAT mismatch",
                fix_hint="Use 13%",
                wiki_ref="billing-standard#vat",
            )
        )
        ids = {
            "junior": junior.id,
            "senior": senior.id,
            "admin": admin.id,
            "client": client.id,
        }
    return app, ids


def _login(client: FlaskClient, user_id: uuid.UUID) -> None:
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def test_login_and_totp_pages_render_with_csrf() -> None:
    app, _ = _setup_ui_app()
    client = app.test_client()

    login_resp = client.get("/login")
    assert login_resp.status_code == 200
    html = login_resp.get_data(as_text=True)
    assert "Sign in with Google Workspace" in html
    assert 'name="csrf_token"' in html

    with client.session_transaction() as sess:
        sess["pending_totp_user_id"] = str(uuid.uuid4())
    totp_resp = client.get("/auth/totp")
    assert totp_resp.status_code == 200
    assert 'name="code"' in totp_resp.get_data(as_text=True)


def test_ticket_queue_detail_and_role_gating() -> None:
    app, ids = _setup_ui_app()
    client = app.test_client()

    _login(client, ids["junior"])
    queue_resp = client.get("/tickets")
    assert queue_resp.status_code == 200
    queue_html = queue_resp.get_data(as_text=True)
    assert "QG-2083-0001" in queue_html
    assert "/clients" not in queue_html

    # HTMX partial swap returns table fragment without full shell
    hx_resp = client.get("/tickets", headers={"HX-Request": "true"})
    assert hx_resp.status_code == 200
    assert "<table" in hx_resp.get_data(as_text=True)
    assert "<!DOCTYPE html>" not in hx_resp.get_data(as_text=True)

    # Junior sees ticket detail without admin Requeue button
    detail_jr = client.get("/tickets/QG-2083-0001").get_data(as_text=True)
    assert "BILL-014" in detail_jr
    assert "Requeue" not in detail_jr

    # Admin sees Requeue button on Error ticket
    _login(client, ids["admin"])
    detail_ad = client.get("/tickets/QG-2083-0001").get_data(as_text=True)
    assert "Requeue" in detail_ad


def test_client_master_pages_render_for_senior() -> None:
    app, ids = _setup_ui_app()
    client = app.test_client()

    _login(client, ids["junior"])
    assert client.get("/clients").status_code == 403

    _login(client, ids["senior"])
    list_resp = client.get("/clients")
    assert list_resp.status_code == 200
    assert "Acme Nepal Pvt Ltd" in list_resp.get_data(as_text=True)

    detail_resp = client.get(f"/clients/{ids['client']}")
    assert detail_resp.status_code == 200
    detail_html = detail_resp.get_data(as_text=True)
    assert "Monthly Bookkeeping" in detail_html
    assert "3250.00" in detail_html
