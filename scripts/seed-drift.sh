#!/bin/sh
# The realm seed is a seed, not a source of truth. Keycloak's importer logs
# "Realm 'appdev' already exists. Import skipped" and moves on, so an edited seed has no
# effect on an existing volume and says nothing about it. That silence costs a confusing
# half hour, so `make up` compares and speaks up.
#
#   record  -- remember the seed as imported (called after a cold start)
#   check   -- warn if the seed has changed since it was recorded
set -e
STATE_DIR=".stack-state"
STATE_FILE="$STATE_DIR/seed.sha256"
current() { cat deploy/realm/*.json | sha256sum | cut -d' ' -f1; }

case "${1:-check}" in
  record)
    mkdir -p "$STATE_DIR"
    current > "$STATE_FILE"
    ;;
  forget)
    rm -f "$STATE_FILE"
    ;;
  check)
    [ -f "$STATE_FILE" ] || exit 0
    if [ "$(current)" != "$(cat "$STATE_FILE")" ]; then
      echo ""
      echo "  [warn] deploy/realm/ has changed since it was imported."
      echo "         Keycloak skips the import when the realm already exists, so this"
      echo "         edit has had no effect. Run 'make reset' to discard state and"
      echo "         re-import the seed."
      echo ""
    fi
    ;;
esac
