# SourceCraft Repo Health

Сервис оценки здоровья открытых репозиториев SourceCraft: **Repo Health Score 0–100** по шести категориям,
объяснение каждой цифры, приоритизированные рекомендации с честным пересчётом эффекта, публичный рейтинг,
анализ собственных репозиториев и выгрузка отчётов в Markdown и PDF.

## Что умеет

- **Score 0–100** по шести категориям: безопасность, состояние кода, активность, документация, CI/CD, issues.
  Методика описана в `repohealth/methodology/methodology.yaml` — активной конфигурации расчёта.
- **Объяснимость.** Каждая метрика показана с сырым значением, нормализацией, весом и вкладом; от любой цифры
  есть переход к подтверждающему факту со ссылкой в SourceCraft.
- **«Нет данных» ≠ «плохо».** Недоступный источник исключается из расчёта, вес перераспределяется,
  достоверность оценки снижается. Установленный факт отсутствия (нет лицензии, нет CI) — это ноль, а не пробел.
- **Рекомендации с what-if.** Ожидаемый эффект считается пересчётом методики; в интерфейсе можно отметить
  несколько рекомендаций и увидеть итоговый Score.
- **Рейтинг** с фильтрами по языку, наличию CI и статусу безопасности. Оценки сообщества не входят в Score.
- **Свои репозитории** после входа через Яндекс ID: персональный анализ без изменения публичного Score; для закрытых проектов доступна загрузка выгрузок AppSec (SARIF/SBOM).
- **API и бейдж** для README, отчёты в Markdown, HTML и PDF.
- **Регулярный пересчёт**: обход каталога каждые 6 часов, скрининг недопокрытой выборки каждые 20 минут,
  анализ по tier-ам свежести, отдельная очередь для крупных репозиториев.

## Быстрый старт

```bash
cp .env.example .env            # локальные адреса и БД; токены можно подключить в кабинете сервиса
make install                    # venv + зависимости
make up                         # Postgres + Redis в Docker
make db-init                    # схема БД
make analyze REPO=divkit/divkit # анализ одного репозитория из терминала
make discover                   # обход каталога (27k репозиториев, около минуты)
python -m repohealth screen     # сбалансированная прошерстка каталога и постановка кандидатов в очередь
python -m repohealth doctor     # проверка окружения перед запуском или деплоем
make api                        # API на http://localhost:8000/api/docs
make worker                     # воркеры очередей (в другом терминале)
make scheduler                  # планировщик (в другом терминале)
cd web && npm install && npm run dev   # интерфейс на http://localhost:3000
```

Локальное окружение в контейнерах: `docker compose up --build` (API :8000, веб :3000, воркеры, планировщик).

Продакшн-развёртывание с HTTPS на одном домене: `docker compose -f docker-compose.prod.yml up -d --build`,
пошаговая инструкция в [deploy/README.md](deploy/README.md).

## Команды

| Команда | Назначение |
|---|---|
| `python -m repohealth discover [--limit N] [--enqueue]` | обход каталога публичных репозиториев |
| `python -m repohealth screen [--limit N] [--dry-run]` | сбалансированно выбрать неоценённые/низкодостоверные репозитории для анализа |
| `python -m repohealth analyze org/slug [--full]` | полный цикл анализа одного репозитория |
| `python -m repohealth snapshot org/slug` | собрать снапшот и вывести JSON без записи в БД |
| `python -m repohealth score org/slug` | посчитать Score по сохранённому снапшоту |
| `python -m repohealth rescore [org/slug]` | пересчитать Score после изменения методики, без повторного сбора |
| `python -m repohealth report org/slug --format md\|html\|pdf` | сформировать отчёт |
| `python -m repohealth refresh-ranks` | проставить места в рейтинге за сегодня |
| `python -m repohealth doctor [--production] [--network]` | проверить окружение, БД, Redis, методику, PDF и доступ к SourceCraft |
| `python -m repohealth.methodology.docgen` | сгенерировать `docs/methodology.md` из YAML |

## Структура

```
repohealth/
  config.py        базовые настройки и стабильные ключи экземпляра
  sourcecraft/     клиент REST API (keep-alive, лимитер, ретраи), RAW-файлы, git
  snapshot/        неизменяемая модель фактов + хеш содержимого
  collectors/      meta, issues, pulls, ci, releases, tree, files, gitstats, code, security
  pipeline.py      Collect → Snapshot → Score → Recommend → Publish
  methodology/     methodology.yaml, расчёт Score, метрики, генератор документации
  recommend/       rules.yaml, рекомендации, what-if
  reports/         шаблоны Markdown/HTML, рендер PDF
  security_import/ разбор выгрузок SARIF и SBOM
  api/             FastAPI: публичный API, кабинет, бейджи
  worker/          акторы очередей (default, user, heavy)
  scheduler/       обход каталога и пересчёт по tier-ам
web/               Next.js: рейтинг, страница анализа, сравнение, методика, кабинет
tests/             юнит-тесты, контрольные сценарии методики, интеграционные проверки
```

## Проверки

```bash
make test    # 80 тестов: клиент, discovery, снапшот, методика, отчёты, доступ
make lint    # ruff
```

Контрольные сценарии методики (`tests/scenarios/`) проверяют её поведение: критическая уязвимость заметно
снижает Score, исправление возвращает, красный CI ограничивает категорию, спам пустых коммитов не поднимает
активность, отсутствие данных не считается дефектом, второстепенный показатель не сдвигает итог.

## Документация

- `docs/methodology.md` — методика целиком, генерируется из YAML
- `docs/architecture.md` — процессы, хранилище, пайплайн
- `docs/tz_checklist.md` — трассировка требований ТЗ до кода, UI, API и тестов
- `docs/tz_audit_2026-09-28.md` — фактический аудит демо, пробелы и план до сдачи
- `docs/yandex_local_auth.md` — отдельное OAuth-приложение Яндекс ID для локальной проверки
- `../docs/01_ТЗ_решения.md` — техническое задание команды
