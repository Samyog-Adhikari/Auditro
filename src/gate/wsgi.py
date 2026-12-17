"""WSGI entry point for Gunicorn / Flask production and local runs."""
from __future__ import annotations

from gate import create_app

app = create_app()
