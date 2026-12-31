# Short commands for everyday work. Run `make help` to list them.
.DEFAULT_GOAL := help
.PHONY: help env install up down logs migrate migration seed test lint format check

help: ## Show this list
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

env: ## Create .env with random secrets (keeps an existing .env)
	python3 scripts/create_env.py

install: ## Install the Python libraries for tests and your editor
	uv sync

up: env ## Build and start everything
	docker compose up --build --detach --wait postgres redis mailpit api worker scheduler

down: ## Stop everything (your data is kept)
	docker compose down

logs: ## Follow the API, worker and scheduler logs
	docker compose logs --follow api worker scheduler

migrate: ## Apply database migrations
	uv run alembic upgrade head

migration: ## Create a migration: make migration name="add something"
	uv run alembic revision --autogenerate --message "$(name)"

seed: ## Add sample users, organizations and events
	docker compose exec api python -m scripts.seed

test: ## Run the automated tests (PostgreSQL must be running)
	uv run pytest

lint: ## Check code style and common mistakes
	uv run ruff check .
	uv run ruff format --check .

format: ## Fix code style automatically
	uv run ruff check --fix .
	uv run ruff format .

check: lint test ## Everything GitHub checks. Run before each commit
