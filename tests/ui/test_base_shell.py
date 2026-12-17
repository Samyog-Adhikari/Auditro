"""UI shell tests for M0-T3 base templates, static assets, and CSRF wiring."""
from __future__ import annotations

from types import SimpleNamespace

from flask import render_template

from gate import create_app
from gate.config import Settings


def test_base_shell_renders_with_csrf_and_role_nav() -> None:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    user = SimpleNamespace(is_authenticated=True, full_name="Sita Sharma", role="junior")

    with app.test_request_context("/"):
        html = render_template(
            "base.html",
            current_user=user,
            system_status={
                "banners": [{"component": "drive", "level": "down", "message": "Drive down"}]
            },
        )

    assert '<meta name="csrf-token"' in html
    assert "vendor/htmx.min.js" in html
    assert "vendor/pico.min.css" in html
    assert "js/csrf.js" in html
    assert "/tickets" in html
    assert "/reports" not in html
    assert "/rules" not in html
    assert "DRIVE:" in html


def test_manager_sees_admin_nav_links() -> None:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    manager = SimpleNamespace(is_authenticated=True, full_name="Hari KC", role="manager")

    with app.test_request_context("/"):
        html = render_template("base.html", current_user=manager, system_status=None)

    assert "/rules" in html
    assert "/clients" in html
    assert "/reports" in html


def test_static_assets_are_served() -> None:
    app = create_app(Settings(gate_env="test", database_url="sqlite+pysqlite:///:memory:"))
    client = app.test_client()

    for asset in (
        "/static/vendor/htmx.min.js",
        "/static/vendor/pico.min.css",
        "/static/css/custom.css",
        "/static/js/csrf.js",
    ):
        resp = client.get(asset)
        assert resp.status_code == 200, f"Missing static asset: {asset}"
        assert len(resp.data) > 0
