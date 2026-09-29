# Трассировка требований ТЗ

Документ помогает быстро проверить, что обязательные пункты кейса закрыты не только описанием, но и кодом, интерфейсом, API и тестами.

## Обязательная часть

| Требование | Реализация | Проверка |
|---|---|---|
| Данные берутся из SourceCraft, а не из локальной папки | `SourceCraftClient`, REST-коллекторы, RAW-файлы по commit sha, git-клон во временную директорию; исходники не сохраняются | `tests/test_client.py`, `tests/test_files_collector.py`, `tests/test_gitlog.py` |
| SourceCraft CLI | Read-only `verify-cli` проверяет профиль и доступ через `src api`; регулярный коллектор остаётся на REST | Локальный `src` 0.0.105 авторизован через IAM: проверка закрытого демо-репозитория прошла; на сервере повторить |
| Обход публичного каталога | `discover_catalog` обновляет метаданные, scheduler ставит новые/изменившиеся в ограниченную очередь через `analysis_claims` | `tests/test_screening.py`, `tests/test_queueing.py`, `/api/v1/stats`, `/api/v1/screening` |
| 6 категорий анализа | `methodology.yaml`: security, code_health, activity, docs, ci, issues | `docs/methodology.md`, `tests/scenarios/test_methodology.py` |
| Score 0-100, детерминированность, no-data отдельно | `score_snapshot` привязан к `collected_at`, хеш учитывает статусы источников, охват данных и `no_data` отделены от плохой оценки | `tests/test_snapshot.py`, `tests/scenarios/test_methodology.py` |
| Security только из проверяемых AppSec/SARIF | Коллектор подтверждает успешный скан текущего коммита через `/v1/scans/latest` и `/v1/scans/{scanUuid}`, затем читает группы конкретного скана. Критичность и тип выводятся по именованным фильтрам API, а не по недокументированным числовым enum; доля исправленных остаётся без данных. SARIF/SBOM допускаются для закрытых личных проектов | Личный API-прогон: последнее сканирование демо-репозитория относится к старому коммиту, поэтому Security остаётся `no_data`; `tests/test_security_collector.py` |
| Рекомендации с причиной, фактами, приоритетом и эффектом | `recommend/rules.yaml`, `recommend/engine.py`, what-if пересчёт | `tests/test_whatif.py`, страница репозитория |
| Страница анализа репозитория | `web/app/repo/[org]/[slug]/page.tsx`: score, категории, факты, история, отчёты, what-if | HTML smoke, API `/api/v1/repos/{org}/{slug}` |
| Публичный рейтинг | `web/app/page.tsx`, `/api/v1/leaderboard`: score, лайки, язык, активность, фильтры | API smoke, `/api/v1/languages` |
| Сравнение и история | `/compare`, `/api/v1/compare`, `/api/v1/repos/{org}/{slug}/history`; расчёт по общим категориям при различном охвате | `Sparkline`, `Radar`, leaderboard deltas, `tests/test_leaderboard_pagination.py` |
| Свой репозиторий после Яндекс ID | `/auth/yandex/*`, `/api/v1/me/repos`, user queue, visibility guard; служебные ключи задаются только на сервере | `tests/test_cabinet_integration.py`, `tests/test_access.py` |
| Персональные результаты видит только запросивший пользователь | `PrivateAnalysis`, `visibility_guard`, текущая проверка прав SourceCraft, персональные снапшоты/история/отчёты | `tests/test_access.py`, `tests/test_private_results.py`, `tests/test_cabinet_integration.py` |
| Markdown/PDF отчёты | `reports/render.py`, `reports/store.py`, `/report.md`, `/report.pdf` | `tests/test_reports.py`, `docs/examples/lucx-ui-report.md` и `.pdf` |
| Публичный API и badge | `/api/docs`, `/api/v1/repos/...`, `/badge/{org}/{slug}.svg` | `tests/test_badge.py`, API smoke |
| Периодический пересчёт и крупные репозитории | scheduler, ограничение очереди, постоянное резервирование задач, общий Redis-лимит API, default/user/heavy queues; известные счётчики файлов/коммитов/байтов включают shallow clone до дорогого клона | `tests/test_large_repo_routing.py`, `tests/test_screening.py`; живой `divkit/divkit`: 17 506 файлов, shallow git, `large`, 91,5 с; фоновые циклы ждут действующий серверный Bearer-токен SourceCraft |
| Воспроизводимый запуск и деплой | Docker Compose, prod compose, Caddy, `repohealth doctor` | `deploy/README.md`, `/api/v1/readiness` |

## Дополнительные направления

| Направление | Реализация |
|---|---|
| Рейтинг и сравнение | история Score/rank, фильтры CI/security/language/search, сравнение до 5 репозиториев |
| Углублённая аналитика | first response/close time по issues, review signals из PR, bus factor, authenticity index |
| Публичность | Markdown/PDF отчёты, badge SVG, публичный REST API |
| AI-ready контур | рекомендации и summary строятся поверх фактов; LLM можно подключать только как формулировщик, не как источник фактов |
| Защита рейтинга | лайки не входят в Score, логарифмические капы активности, фильтр ботов, залповые/пустые коммиты |

## Текущий smoke-статус

Проверка от 29.09.2026:

- каталог SourceCraft загружен: 27 847 публичных репозиториев;
- рассчитан Score для 259 репозиториев (0,9% каталога); ранги обновлялись командой `python -m repohealth refresh-ranks`;
- 259 публичных результатов пересчитаны по методике v1.6 (0 ошибок): расчёт привязан к дате снимка, частичные списки не дают точных долей, сетевой сбой чтения README не считается пустым файлом;
- при сравнении v1.5 и v1.6 изменились 239 из 259 оценок; разброс −5,0…+8,7 балла вызван исправлением временной привязки и исключением неподтверждённых показателей;
- динамика Score и позиции сравнивается только внутри одной версии методики;
- живые API-проверки прошли для `/api/v1/stats`, `/api/v1/leaderboard`, `/api/v1/compare`, `/report.md`, `/report.pdf`, `/badge/...svg`;
- интерфейс вручную открыт в браузере: рейтинг, страница репозитория, сравнение, методика, кабинет и подсказка входа;
- оставшаяся внешняя проверка перед публичным запуском: действующий серверный доступ SourceCraft (PAT либо обновляемый IAM/CI-токен) и Yandex OAuth keys на HTTPS-сервере, `doctor --production --network`, серверный `verify-cli` и живой отзыв прав на закрытый репозиторий. Локальные Yandex ID, персональный PAT, CLI и анализ закрытого репозитория работают; production OAuth пока не проверен.

Подробный аудит логики, исправления и оставшиеся риски: [`audit_2026-09-29.md`](audit_2026-09-29.md).

## Команды контрольного прогона

```bash
python -m repohealth doctor --production --network
python -m pytest
ruff check .
cd web && npm run lint && npm run build
```
