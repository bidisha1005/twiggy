.PHONY: help setup dev lint build migrate seed check-data \
	test-data test-auth test-search test-cart test-orders test-mcp test-agent test-web test-e2e test-evals \
	verify groq-smoke eval-live container-smoke release-check db-up db-down

PYTHON ?= $(shell if [ -x backend/.venv/bin/python ]; then echo backend/.venv/bin/python; else echo python3; fi)
PIP ?= $(shell if [ -x backend/.venv/bin/pip ]; then echo backend/.venv/bin/pip; else echo pip3; fi)
PYTEST ?= $(PYTHON) -m pytest
RUFF ?= $(shell if [ -x backend/.venv/bin/ruff ]; then echo backend/.venv/bin/ruff; else echo ruff; fi)
ALEMBIC ?= $(PYTHON) -m alembic
UVICORN ?= $(shell if [ -x backend/.venv/bin/uvicorn ]; then echo backend/.venv/bin/uvicorn; else echo uvicorn; fi)

help:
	@echo "Twiggy Genie targets:"
	@echo "  setup, dev, lint, build, migrate, seed, check-data"
	@echo "  test-data, test-auth, test-search, test-cart, test-orders, test-mcp, test-agent, test-web, test-e2e, test-evals"
	@echo "  verify, groq-smoke, eval-live, container-smoke, release-check"

db-up:
	docker compose up -d postgres

db-down:
	docker compose down

setup:
	python3 -m venv backend/.venv
	backend/.venv/bin/pip install --upgrade pip
	backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt
	if [ -f frontend/package-lock.json ]; then cd frontend && npm ci; fi
	@echo "Note: start PostgreSQL with 'make db-up' (or configure DATABASE_URL / TEST_DATABASE_URL in .env)."

dev: build
	$(UVICORN) backend.app.main:app --reload --host 0.0.0.0 --port $${PORT:-8000}

lint:
	$(RUFF) check backend/ evals/ 2>/dev/null || $(RUFF) check backend/
	if [ -f frontend/package.json ]; then cd frontend && npm run typecheck && npm run lint; fi

build:
	@test -f frontend/package.json || (echo "frontend/package.json missing" && exit 1)
	cd frontend && npm run build

migrate:
	$(ALEMBIC) -c alembic.ini upgrade head

seed:
	$(PYTHON) -m backend.app.seed

check-data:
	$(PYTHON) -m backend.app.seed --check-only

test-data:
	$(PYTEST) -q backend/tests/unit/test_data.py

test-auth:
	$(PYTEST) -q backend/tests/integration/test_auth.py

test-search:
	$(PYTEST) -q backend/tests/integration/test_search.py

test-cart:
	$(PYTEST) -q backend/tests/integration/test_cart.py

test-orders:
	$(PYTEST) -q backend/tests/integration/test_orders.py

test-mcp:
	$(PYTEST) -q backend/tests/contract/test_mcp.py

test-agent:
	$(PYTEST) -q backend/tests/agent/

test-web:
	@test -f frontend/package.json || (echo "frontend/package.json missing" && exit 1)
	cd frontend && npm run test

test-e2e:
	@test -f frontend/package.json || (echo "frontend/package.json missing" && exit 1)
	cd frontend && npm run test:e2e

test-evals:
	$(PYTEST) -q evals/test_evals.py

verify: lint migrate seed seed check-data test-data test-auth test-search test-cart test-orders test-mcp test-agent build test-web test-e2e test-evals
	@echo "PASS deterministic verification suite"

groq-smoke:
	$(PYTHON) -m backend.app.agent.groq_smoke

eval-live:
	$(PYTHON) -m evals.run

container-smoke:
	docker build -t twiggy-genie:local .
	docker run --rm -d --name twiggy-smoke -p 18000:8000 \
		-e APP_ENV=development \
		-e DATABASE_URL="$${DATABASE_URL:-postgresql+psycopg://twiggy:twiggy@host.docker.internal:5432/twiggy}" \
		-e JWT_SECRET="local-smoke-secret-do-not-use-in-prod-1234567890" \
		twiggy-genie:local
	sleep 4
	$(PYTHON) scripts/smoke.py http://127.0.0.1:18000; STATUS=$$?; docker stop twiggy-smoke >/dev/null 2>&1 || true; exit $$STATUS

release-check:
	bash scripts/verify_release.sh
