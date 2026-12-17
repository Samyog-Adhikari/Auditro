"""Celery application factory configured from Gate Settings."""
from __future__ import annotations

from celery import Celery

from gate.config import Settings


def make_celery(settings: Settings | None = None) -> Celery:
    """Create a Celery instance configured with Redis broker and queue routes."""
    cfg = settings or Settings()
    app = Celery(
        "gate",
        broker=cfg.redis_url,
        backend=cfg.redis_url,
    )
    app.conf.update(
        timezone=cfg.tz,
        enable_utc=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_soft_time_limit=180,
        task_time_limit=240,
        task_default_queue="default",
        task_routes={
            "gate.tasks.mail_tasks.*": {"queue": "mail"},
            "gate.tasks.drive_tasks.*": {"queue": "drive"},
            "gate.tasks.ocr_tasks.*": {"queue": "ocr"},
            "gate.tasks.notify_tasks.*": {"queue": "notify"},
            "gate.tasks.backfill_tasks.*": {"queue": "backfill"},
        },
        beat_schedule={},
    )
    return app


celery_app = make_celery()
