#!/bin/sh
set -e
.venv/bin/alembic -c alembic.ini upgrade head
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
