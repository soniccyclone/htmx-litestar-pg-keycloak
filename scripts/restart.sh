#!/bin/sh
# Restart the app container alone, leaving the database and the identity provider
# running. This is the dev loop for anything the bind mount does not already cover
# (dependency changes, environment changes) -- editing Python needs no restart at all,
# because the source is mounted and the server reloads itself.
#
# Restarting the whole stack is deliberately not offered as a "fast" path: Keycloak is a
# JVM service and takes most of ten seconds to come back however it is started. Use
# `make down && make up` when you really want everything recycled.
set -e
NAME=authscaffold_app_1

podman restart -t 5 "$NAME" >/dev/null
n=0
until [ "$(podman inspect "$NAME" --format '{{.State.Health.Status}}' 2>/dev/null)" = "healthy" ]; do
  n=$((n + 1))
  if [ "$n" -gt 240 ]; then
    echo "[restart] app never became healthy"
    podman logs --tail 40 "$NAME" || true
    exit 1
  fi
  sleep 0.5
done
echo "[restart] app ready"
