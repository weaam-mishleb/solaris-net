#!/bin/sh
# Apply database migrations, then run the worker (research R11, R13). With a command (compose
# `command:`, e.g. the KPI publisher `python -m ingestor.kpi`), run that instead: no migrations, no worker.
set -eu
if [ "$#" -gt 0 ]; then
  exec "$@"
fi
alembic -c ingestor/alembic.ini upgrade head
exec python -m ingestor.worker
