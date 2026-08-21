# saturly — команды разработки.

VENV := .venv/bin

.PHONY: install dev test lint migrate etl-catalog etl-days etl-stats etl-halls etl-content etl-world etl-profiles etl-rankings etl-all tunnel db-up

install:
	python3.12 -m venv .venv && $(VENV)/pip install -e ".[dev]"

dev:
	$(VENV)/uvicorn saturly.main:app --reload --port 8010

test:
	$(VENV)/python -m pytest tests/ -q

lint:
	$(VENV)/ruff check saturly tests

migrate:
	$(VENV)/python manage.py migrate

# Локальная база приложения (Docker).
db-up:
	docker start saturly-pg 2>/dev/null || docker run -d --name saturly-pg \
	  -e POSTGRES_USER=saturly -e POSTGRES_PASSWORD=saturly_dev -e POSTGRES_DB=saturly \
	  -p 15432:5432 -v saturly_pgdata:/var/lib/postgresql/data --shm-size=512m postgres:16

# ETL по шагам. Полный прогон: make etl-all (часы).
etl-catalog:
	$(VENV)/python manage.py catalog
etl-days:
	$(VENV)/python manage.py days
etl-stats:
	$(VENV)/python manage.py stats
etl-halls:
	$(VENV)/python manage.py halls --only-missing
etl-content:
	$(VENV)/python manage.py content
etl-world:
	$(VENV)/python manage.py world
etl-profiles:
	$(VENV)/python manage.py profiles
etl-rankings:
	$(VENV)/python manage.py rankings
etl-all:
	$(VENV)/python manage.py all
