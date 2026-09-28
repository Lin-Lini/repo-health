# Архитектура (кратко)

См. полное ТЗ в `../docs/01_ТЗ_решения.md`. Процессы: `api` (FastAPI), `worker` (Dramatiq, очереди default/user),
`worker-heavy` (очередь heavy для крупных репозиториев), `scheduler` (APScheduler: discovery каждые 6 ч, screening каждые 5 мин, tier-ы каждые 30 мин).
Хранилище: PostgreSQL (`repositories`, `analysis_runs`, `snapshots`, `scores`, `recommendations`, `score_history`, `users`,
`user_credentials`, `private_analyses`, `security_uploads`, `analysis_claims`, `discovery_runs`, `catalog_requests`, `catalog_pins`), Redis (очереди).

Discovery только обновляет каталог. Screening берёт новые, изменившиеся и недостаточно изученные репозитории с квотой по tier-ам.
`discovery_runs` фиксирует прогресс и результат полного обхода; крупное внезапное сокращение списка не удаляет карточки из каталога.
Публичный запрос пропущенного репозитория проверяется служебным PAT, ограничивается по частоте через `catalog_requests`
и добавляет проверенный публичный проект в тот же цикл скрининга. `catalog_pins` обеспечивает независимую повторную
проверку добавленных проектов при каждом полном обходе.
Перед отправкой в Redis запись `analysis_claims` резервирует репозиторий; лимиты `MAX_PENDING_DEFAULT` и
`MAX_PENDING_HEAVY` ограничивают очередь. После успешного анализа слот освобождается; ошибки получают задержку повтора,
зависшая задача освобождается по TTL. Tier scheduler также использует резервирование и пересчитывает репозитории
после изменений или по расписанию. Всё это работает в серверных контейнерах без локального компьютера.

Пайплайн одного репозитория: `pipeline.analyze_repository` → `build_snapshot` (API-коллекторы параллельно, затем git-клон,
files/ci/git/code, security) → `Snapshot.content_hash` → сохранение → (при наличии `methodology.engine`) Score и рекомендации.
Виды анализа: `empty` (пустой репо), `light` (нет сигналов: без клона, файлы через RAW), `full` (с git-клоном).
