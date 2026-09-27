# Repo Health Demo

Small Python repository used to demonstrate how Repo Health finds maintainability risks and turns them into a clear improvement plan.

The project intentionally stays compact: it has a SQLite-backed user lookup handler, JSON helpers, SourceCraft CI, tests, linting, and repository governance files. That makes score changes easy to inspect during a live demo without hiding the signal inside a large codebase.

## Install

Use Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock
```

## Run

The app stores demo data in `~/.repo-health-demo/app.db` by default. Override it with `APP_DB_PATH` when needed.

```bash
APP_DB_PATH=./demo.db python -m app.main
```

## Test

```bash
pytest -q
ruff check .
```

or run the same commands through Make:

```bash
make test
make lint
```

## Build

There is no compiled artifact. The reproducible build step for this repository is dependency installation from `requirements.lock`, followed by the lint and test checks used in CI.

```bash
make install
make lint
make test
```

## Security

Configuration comes from environment variables. Secrets must not be committed to the repository; rotate any credential that was ever exposed in a public commit history. SQL queries use bound parameters, and JSON is used for local data loading instead of unsafe binary deserialization.

## Contributing

Open a pull request with a focused change, keep CI green, and include tests for behavior changes. See `CONTRIBUTING.md` for the full workflow.

## License

MIT. See `LICENSE`.
