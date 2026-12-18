"""Integration tests for M1-T4 core ticket, client, system APIs, and Spectree docs."""
from __future__ import annotations

import uuid

from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from gate import create_app
from gate.auth.models import User
from gate.clients.models import Client
from gate.config import Settings
from gate.extensions import Base, get_db
from gate.tickets.models import Finding
from gate.tickets.services import create_ticket, transition_ticket
from gate.tickets.state_machine import TransitionContext


def _setup_app() -> tuple[Flask, dict[str, uuid.UUID]]:
    app = create_app(
        Settings(
            gate_env="test",
            secret_key="test-secret-key-with-more-than-32-chars",
            database_url="sqlite+pysqlite:///:memory:",
        )
    )
    app.config["WTF_CSRF_ENABLED"] = False
    db = get_db(app)
    Base.metadata.create_all(db.engine)

    ids: dict[str, uuid.UUID] = {}
    with db.session() as session:
        j1 = User(email="j1@firm.com.np", full_name="Junior One", role="junior")
        j2 = User(email="j2@firm.com.np", full_name="Junior Two", role="junior")
        s1 = User(email="s1@firm.com.np", full_name="Senior One", role="senior")
        a1 = User(email="a1@firm.com.np", full_name="Admin One", role="admin")
        c1 = Client(code="ACME", legal_name="Acme Nepal Pvt Ltd", pan="123456789")
        session.add_all([j1, j2, s1, a1, c1])
        session.flush()

        t1 = create_ticket(
            session,
            gate="bill",
            origin="mail",
            client_id=c1.id,
            submitter_id=j1.id,
            initial_status="Unrouted",
            bs_year=2083,
        )
        t2 = create_ticket(
            session,
            gate="bill",
            origin="drive",
            client_id=c1.id,
            submitter_id=j2.id,
            initial_status="Submitted",
            bs_year=2083,
        )
        transition_ticket(session, t2.id, "Ingesting", actor_id=a1.id)
        transition_ticket(session, t2.id, "Extracting", actor_id=a1.id)
        transition_ticket(session, t2.id, "AutoChecking", actor_id=a1.id)
        transition_ticket(
            session,
            t2.id,
            "Error",
            actor_id=a1.id,
            context=TransitionContext(reason="OCR timeout"),
        )
        session.add(
            Finding(
                round_id=t1.rounds[0].id,
                rule_id="BILL-014",
                severity="blocker",
                message="VAT mismatch",
                fix_hint="Use 13%",
                wiki_ref="billing-standard#vat",
            )
        )
        ids = {
            "j1": j1.id,
            "j2": j2.id,
            "s1": s1.id,
            "a1": a1.id,
            "c1": c1.id,
            "t1": t1.id,
            "t2": t2.id,
        }
    return app, ids


def _login_as(client: FlaskClient, user_id: uuid.UUID) -> None:
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user_id)
        sess["_fresh"] = True


def test_ticket_role_scoping_cancel_and_requeue() -> None:
    app, ids = _setup_app()
    client = app.test_client()

    # Junior 1 sees only their own ticket
    _login_as(client, ids["j1"])
    list_j1 = client.get("/api/v1/tickets")
    assert list_j1.status_code == 200
    assert list_j1.get_json()["total"] == 1
    assert list_j1.get_json()["items"][0]["ticket_no"] == "QG-2083-0001"

    # Junior 1 cannot view Junior 2's ticket
    assert client.get(f"/api/v1/tickets/{ids['t2']}").status_code == 403

    # Junior 1 can view own round 1 findings & cancel own Unrouted ticket
    rnd = client.get("/api/v1/tickets/QG-2083-0001/rounds/1")
    assert rnd.status_code == 200
    assert rnd.get_json()["findings"][0]["rule_id"] == "BILL-014"

    cancel_resp = client.post("/api/v1/tickets/QG-2083-0001/cancel", json={"reason": "duplicate"})
    assert cancel_resp.status_code == 200
    assert cancel_resp.get_json()["status"] == "Cancelled"

    # Junior cannot requeue Error ticket; Admin can
    assert client.post(f"/api/v1/tickets/{ids['t2']}/requeue", json={}).status_code == 403
    _login_as(client, ids["a1"])
    req_resp = client.post(
        f"/api/v1/tickets/{ids['t2']}/requeue",
        json={"note": "worker recovered"},
    )
    assert req_resp.status_code == 200
    assert req_resp.get_json()["status"] == "AutoChecking"


def test_drive_acl_denial_blocks_ticket_access() -> None:
    app, ids = _setup_app()

    class _DenyAcl:
        def can_access_client(
            self,
            session: Session,
            user: User,
            client: Client,
            *,
            action: str = "view",
            ticket_id: str | None = None,
        ) -> bool:
            del session, user, client, action, ticket_id
            return False

    app.extensions["gate_drive_acl"] = _DenyAcl()
    client = app.test_client()
    _login_as(client, ids["s1"])

    assert client.get("/api/v1/tickets").get_json()["total"] == 0
    denied = client.get(f"/api/v1/tickets/{ids['t1']}")
    assert denied.status_code == 403
    assert denied.get_json()["error"]["code"] == "DRIVE_ACCESS_DENIED"


def test_client_master_crud_services_system_status_and_apidocs() -> None:
    app, ids = _setup_app()
    client = app.test_client()

    # Junior blocked from client master
    _login_as(client, ids["j1"])
    assert client.get("/api/v1/clients").status_code == 403

    # Senior can create, update, and manage services
    _login_as(client, ids["s1"])
    created = client.post(
        "/api/v1/clients",
        json={
            "code": "BETA",
            "legal_name": "Beta Traders Pvt Ltd",
            "pan": "987654321",
            "vat_registered": True,
        },
    )
    assert created.status_code == 201
    beta_id = created.get_json()["client"]["id"]

    patched = client.patch(f"/api/v1/clients/{beta_id}", json={"risk_level": "high"})
    assert patched.status_code == 200
    assert patched.get_json()["client"]["risk_level"] == "high"

    svc = client.post(
        f"/api/v1/clients/{beta_id}/services",
        json={
            "service_name": "Monthly Bookkeeping",
            "default_rate": "3250.5",
            "vat_applicable": True,
        },
    )
    assert svc.status_code == 201
    svc_id = svc.get_json()["item"]["id"]
    assert svc.get_json()["item"]["default_rate"] == "3250.50"

    svc_patch = client.patch(
        f"/api/v1/clients/{beta_id}/services/{svc_id}",
        json={"default_rate": "4000.00"},
    )
    assert svc_patch.status_code == 200
    assert svc_patch.get_json()["item"]["default_rate"] == "4000.00"

    sys_status = client.get("/api/v1/system/status")
    assert sys_status.status_code == 200
    assert "banners" in sys_status.get_json()

    docs = client.get("/apidocs/openapi.json")
    assert docs.status_code == 200
