#!/bin/sh
# Apply database migrations, then run the worker (research R11, R13).
set -eu
alembic -c ingestor/alembic.ini upgrade head
exec python -m ingestor.worker
