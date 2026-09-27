.PHONY: install lint test run

install:
	pip install -r requirements.lock

lint:
	ruff check .

test:
	pytest -q

run:
	python -m app.main
