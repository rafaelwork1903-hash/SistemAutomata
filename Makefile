.PHONY: help up down logs migrate test lint

help:
	@echo "SistemAutomata — Available commands:"
	@echo "  make up       - Start all services with Docker Compose"
	@echo "  make down     - Stop all services"
	@echo "  make logs     - Tail Docker Compose logs"
	@echo "  make migrate  - Run Alembic database migrations"
	@echo "  make test     - Run backend pytest suite"
	@echo "  make lint     - Run linters (ruff & frontend eslint)"

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

migrate:
	docker compose exec -T api alembic upgrade head

migrate-local:
	cd backend && alembic upgrade head

test:
	cd backend && pytest -v

lint:
	cd backend && ruff check .
	cd frontend && npm run lint
