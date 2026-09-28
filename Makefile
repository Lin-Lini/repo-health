.PHONY: venv install up down db-init discover analyze api worker scheduler doctor test lint

VENV=.venv
PY=$(VENV)/bin/python

venv:
	python3.12 -m venv $(VENV)
	$(PY) -m pip install -U pip

install: venv
	$(PY) -m pip install -r requirements-dev.lock
	$(PY) -m pip install --no-deps -e .

up:            ## поднять Postgres и Redis
	docker compose up -d postgres redis

down:
	docker compose down

db-init:       ## создать схему БД
	$(PY) -m repohealth init-db

discover:      ## обойти каталог и положить репозитории в БД
	$(PY) -m repohealth discover

analyze:       ## make analyze REPO=org/slug
	$(PY) -m repohealth analyze $(REPO)

api:
	$(VENV)/bin/uvicorn repohealth.api.main:app --reload --port 8000

worker:
	$(VENV)/bin/dramatiq repohealth.worker.tasks --processes 2 --threads 4

scheduler:
	$(PY) -m repohealth.scheduler.main

doctor:        ## проверить готовность окружения
	$(PY) -m repohealth doctor

test:
	$(PY) -m pytest -q

docs:          ## пересобрать описание методики из YAML
	$(PY) -m repohealth.methodology.docgen

web-dev:       ## интерфейс в режиме разработки
	cd web && npm run dev

lint:
	$(VENV)/bin/ruff check repohealth tests
