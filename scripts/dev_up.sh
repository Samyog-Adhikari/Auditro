#!/usr/bin/env bash
# Start Quality Review Gate services natively on Linux/macOS (No Docker)
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "Warning: .env missing. Copy .env.example to .env and configure PostgreSQL/Redis." >&2
fi

uv sync --python 3.12

cleanup() {
  jobs -p | xargs -r kill 2>/dev/null || true
}
trap cleanup EXIT INT TERM

uv run celery -A gate.celery_app:celery_app worker -Q default,mail,drive,rules,notify --loglevel=INFO &
uv run celery -A gate.celery_app:celery_app beat --loglevel=INFO &
exec uv run flask --app gate.wsgi:app run --host 127.0.0.1 --port 8000
