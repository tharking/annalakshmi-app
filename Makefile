# Annalakshmi developer shortcuts. Run `make help` for the list.
# Docker targets assume docker-compose.yml at the repo root and a
# backend service built from ./backend (see README quickstart).

.PHONY: help setup up down logs ps migrate seed backend-test backend-lint mobile-typecheck check

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

setup: ## First-time setup: create .env, check tools, install mobile deps
	@if [ ! -f .env ]; then cp .env.example .env; echo "Created .env from .env.example"; else echo ".env already exists, leaving it alone"; fi
	@command -v docker >/dev/null 2>&1 || echo "WARNING: docker not found - install Docker Desktop or use the local Python/Node path in README"
	@if [ -f mobile/package.json ]; then echo "Installing mobile dependencies..."; cd mobile && npm install; else echo "mobile/package.json not found yet, skipping mobile install"; fi
	@echo "Next: make up && make migrate && make seed"

up: ## Build and start Postgres, Redis, and the backend (detached)
	docker compose up --build -d
	@echo "Backend: http://localhost:8000/api/v1/  (docs: /api/docs/, schema: /api/schema/)"

down: ## Stop all services (database volume is kept)
	docker compose down

logs: ## Follow backend logs (Ctrl-C to stop following)
	docker compose logs -f backend

ps: ## Show service status
	docker compose ps

migrate: ## Apply Django database migrations
	docker compose run --rm backend python manage.py migrate --noinput

seed: ## Load fictional demo data (shelters, families, shifts, menus)
	@docker compose run --rm backend python manage.py seed_demo || { \
		echo ""; \
		echo "seed_demo command not available yet (or seeding failed)."; \
		echo "See README 'Seed / demo data' - demo data must be fictional only."; \
		exit 1; \
	}

backend-test: ## Run backend tests in the container
	docker compose run --rm backend python manage.py test

backend-lint: ## Lint backend Python with ruff (if configured/installed)
	@docker compose run --rm backend sh -c 'python -m ruff check . 2>/dev/null || ruff check . 2>/dev/null || { echo "ruff not installed in backend image - install it (pip install ruff) or see CONTRIBUTING.md"; exit 1; }'

mobile-typecheck: ## TypeScript check for the Expo app
	@if [ ! -f mobile/package.json ]; then \
		echo "mobile/package.json not found yet, skipping typecheck"; \
	elif node -e "process.exit(require('./mobile/package.json').scripts?.typecheck ? 0 : 1)" 2>/dev/null; then \
		cd mobile && npm run typecheck; \
	elif [ -f mobile/tsconfig.json ]; then \
		cd mobile && npx tsc --noEmit; \
	else \
		echo "No typecheck script or tsconfig.json in mobile/, skipping"; \
	fi

check: backend-test mobile-typecheck ## Run the checks CI runs (backend tests + mobile typecheck)
	@if command -v docker >/dev/null 2>&1; then docker compose config -q && echo "docker-compose.yml is valid"; fi
	@echo "All checks passed."
