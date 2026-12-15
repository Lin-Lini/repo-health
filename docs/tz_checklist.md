# Реализация функций кейса 18

Документ связывает возможности Repo Health с кодом и проверками. Пользовательское описание функций приведено в [README](../README.md), правила оценки — в [методике](methodology.md).

| Функция | Реализация | Проверка |
|---|---|---|
| Сбор данных SourceCraft | REST API, RAW-файлы по SHA коммита и временный Git-клон; отдельная команда `verify-cli` проверяет доступ через SourceCraft CLI. | `tests/test_client.py`, `tests/test_files_collector.py`, `tests/test_gitlog.py` |
| Публичный каталог | Обнаружение репозиториев, сохранение курсора, очередь новых и изменившихся проектов. | `tests/test_screening.py`, `tests/test_queueing.py`, `/api/v1/stats` |
| Score по шести категориям | 16 метрик, веса, нормализация, ограничения и отдельный статус «нет данных». | `repohealth/methodology/methodology.yaml`, `tests/scenarios/test_evidence_methodology.py`, `tests/test_methodology_contract.py` |
| Подтверждение фактов безопасности | Проверка успешного AppSec-скана анализируемого коммита; чтение находок по типу и критичности. Пользовательская выгрузка SARIF/SBOM допускается в личном анализе. | `tests/test_security_collector.py`, `tests/test_cabinet_integration.py` |
| Рекомендации | Правила по фактам, приоритет и моделирование эффекта через повторный расчёт Score. | `repohealth/recommend/rules.yaml`, `tests/test_whatif.py` |
| Рейтинг и сравнение | Поиск, сортировка, фильтры и сравнение до пяти открытых репозиториев, с фиксированными весами и едиными правилами допуска и равных мест. | `/api/v1/leaderboard`, `/api/v1/compare`, `tests/test_leaderboard_pagination.py`, `tests/test_ranking_contract.py` |
| Личный кабинет | Яндекс ID, список доступных пользователю проектов SourceCraft, личная очередь и повторная проверка прав при чтении закрытых результатов. | `tests/test_access.py`, `tests/test_private_results.py`, `tests/test_cabinet_integration.py` |
| Отчёты и интеграции | Markdown, HTML, PDF и SVG-бейдж; публичные маршруты учитывают текущую видимость проекта. | `tests/test_reports.py`, `tests/test_badge.py` |
| Регулярное обновление | Планировщик, ограниченные очереди, повторная доставка заданий и отдельная обработка крупных проектов. | `tests/test_large_repo_routing.py`, `tests/test_screening.py`, [архитектура](architecture.md) |
| Портфель и раннее обновление | Портфель организации показывает Score, историю и доказанное снижение; push-вебхук направляет в очередь только изменённый публичный проект с проверкой HMAC-подписи. | `tests/test_portfolio_webhooks.py`, `/api/v1/portfolios/{org}` |
| AI-разбор и сверка README | Разбор по сохранённым публичным фактам, проверка ID оснований и отдельный резервный режим; точечная сверка заявлений README о тестах, CI и лицензии без влияния на Score. | `tests/test_ai_summary.py`, `tests/test_readme_check.py` |
| MCP для агентов | Семь публичных инструментов только для чтения сохранённых результатов; запуск анализа и изменение репозитория исключены. | `repohealth/mcp_server.py`, [инструменты](mcp.md) |

## Воспроизведение проверок

```bash
python -m pytest
ruff check .
cd web && npm run lint && npm run build
```

На работающем сервере состояние компонентов проверяется запросом `/api/v1/readiness?production=true` и командой `python -m repohealth doctor --production --network`. Число проанализированных проектов и состояние фоновых заданий доступны в `/api/v1/stats` и `/api/v1/screening`.
