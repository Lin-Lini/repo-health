# Contributing

Thanks for improving Repo Health Demo.

## Workflow

1. Create a branch with a focused name, for example `feature/add-score-fixture`.
2. Keep changes small enough to review in one pass.
3. Run `make lint` and `make test` before opening a pull request.
4. Add or update tests for behavior changes.
5. Request review from a maintainer and wait for SourceCraft CI to pass.

## Review checklist

- The change has a clear user-facing or maintainability reason.
- Tests cover the path that could regress.
- No credentials, tokens, private URLs, or generated local files are committed.
- README or operational docs are updated when behavior changes.
