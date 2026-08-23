#!/bin/sh
# Migrations run in their own process, before the server starts. Doing this inside the
# app's startup hook fails: Alembic's env.py drives its own event loop and Litestar is
# already running one. Separate process, no conflict, and a migration failure stops the
# container instead of leaving a server that serves against the wrong schema.
set -e
echo "[entrypoint] applying migrations"
alembic upgrade head
echo "[entrypoint] starting server"
exec "$@"
