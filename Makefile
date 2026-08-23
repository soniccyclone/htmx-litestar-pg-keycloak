.DEFAULT_GOAL := help
COMPOSE := podman compose
SERVICES := db keycloak app
VENV := .venv
PY := $(VENV)/bin/python

.PHONY: help setup build up down reset restart logs ps test clean

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

setup: ## Create the local venv and install the project with dev extras
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q --upgrade pip
	$(VENV)/bin/pip install -q -e '.[dev]'
	@echo "[setup] done"

build: ## Rebuild the app image (only needed when pyproject or the Dockerfile change --
       ## source is bind-mounted and the server reloads on its own)
	$(COMPOSE) build app

up: ## Start the stack and wait until it can actually serve a login
	@./scripts/seed-drift.sh check
	@$(COMPOSE) up -d
	@$(MAKE) --no-print-directory wait
	@./scripts/seed-drift.sh record
	@echo ""
	@echo "  app       http://localhost:8000"
	@echo "  keycloak  http://localhost:18080  (admin/devpassword)"
	@echo "  sign in   alice/devpassword (admin)   bob/devpassword (plain)"

wait: ## Block until every service reports healthy
	@echo -n "[wait] "
	@for s in $(SERVICES); do \
	  n=0; \
	  until [ "$$(podman inspect authscaffold_$$s\_1 --format '{{.State.Health.Status}}' 2>/dev/null)" = "healthy" ]; do \
	    n=$$((n+1)); \
	    if [ $$n -gt 200 ]; then echo ""; echo "[wait] $$s never became healthy"; podman logs --tail 40 authscaffold_$$s\_1 || true; exit 1; fi; \
	    sleep 1; \
	  done; \
	  echo -n "$$s "; \
	done
	@echo "ready"

down: ## Stop the stack, keeping data
	@$(COMPOSE) down --remove-orphans

reset: ## Stop the stack and discard all data, returning to the seeded baseline
	@$(COMPOSE) down -v --remove-orphans
	@./scripts/seed-drift.sh forget
	@echo "[reset] volumes discarded; next `make up` re-imports the realm seed"

restart: ## Restart the app alone (editing Python needs no restart -- it reloads)
	@./scripts/restart.sh

logs: ## Follow logs from every service
	@$(COMPOSE) logs -f

ps: ## Show service status
	@podman ps --filter name=authscaffold --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'

test: ## Run the test suite (needs the stack up for integration tests)
	@$(PY) -m pytest -q

clean: ## Remove the venv and build artefacts
	@rm -rf $(VENV) .pytest_cache src/*.egg-info
	@find . -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
