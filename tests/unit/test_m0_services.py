"""Unit tests for M0-T2 WSGI and Celery entry points."""
from __future__ import annotations

from gate.celery_app import make_celery
from gate.config import Settings
from gate.wsgi import app as wsgi_app


def test_wsgi_exposes_flask_app() -> None:
    assert wsgi_app.name == "gate"
    client = wsgi_app.test_client()
    assert client.get("/api/v1/health").status_code == 200


def test_celery_routes_and_timezone() -> None:
    celery = make_celery(Settings(gate_env="test"))
    assert celery.conf.timezone == "Asia/Kathmandu"
    assert celery.conf.task_acks_late is True
    assert celery.conf.task_routes["gate.tasks.ocr_tasks.*"]["queue"] == "ocr"
