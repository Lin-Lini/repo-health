# Архитектура (кратко)

См. полное ТЗ в `../docs/01_ТЗ_решения.md`. Процессы: `api` (FastAPI), `worker` (Dramatiq, очереди default/user),
`worker-heavy` (очередь heavy для крупных репозиториев), `scheduler` (APScheduler: discovery каждые 6 ч, tier-ы каждые 30 мин).
Хранилище: PostgreSQL (`repositories`, `analysis_runs`, `snapshots`, `scores`, `recommendations`, `score_history`, `users`,
`user_credentials`, `private_analyses`, `security_uploads`), Redis (очереди).

Пайплайн одного репозитория: `pipeline.analyze_repository` → `build_snapshot` (API-коллекторы параллельно, затем git-клон,
files/ci/git/code, security) → `Snapshot.content_hash` → сохранение → (при наличии `methodology.engine`) Score и рекомендации.
Виды анализа: `empty` (пустой репо), `light` (нет сигналов: без клона, файлы через RAW), `full` (с git-клоном).
