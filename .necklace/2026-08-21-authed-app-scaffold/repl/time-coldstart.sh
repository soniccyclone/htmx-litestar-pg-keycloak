#!/bin/bash
# Measures: podman-compose up -> Keycloak /health/ready, from a cold volume.
# Falsifiable claim: KC 26.4 start-dev on postgres is ready in <60s.
set -u
cd "$(dirname "$0")"
podman-compose -f compose-probe.yml down -v >/dev/null 2>&1
START=$(date +%s.%N)
podman-compose -f compose-probe.yml up -d > up.log 2>&1
UP_DONE=$(date +%s.%N)
echo "compose-up-returned: $(echo "$UP_DONE - $START" | bc)s"
READY=""
for i in $(seq 1 300); do
  if curl -sf -m 2 http://localhost:19000/health/ready >/dev/null 2>&1; then
    READY=$(date +%s.%N); break
  fi
  sleep 0.5
done
if [ -z "$READY" ]; then echo "NEVER-READY after 150s"; else
  echo "keycloak-ready: $(echo "$READY - $START" | bc)s"
fi
