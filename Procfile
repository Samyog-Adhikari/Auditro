web: uv run flask --app gate.wsgi:app run --host 127.0.0.1 --port 8000
worker: uv run celery -A gate.celery_app:celery_app worker -Q default,mail,drive,rules,notify --loglevel=INFO
ocr-worker: uv run celery -A gate.celery_app:celery_app worker -Q ocr --concurrency=2 --loglevel=INFO
beat: uv run celery -A gate.celery_app:celery_app beat --loglevel=INFO
