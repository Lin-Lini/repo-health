# Развёртывание Repo Health из SourceCraft

Инструкция рассчитана на Ubuntu 24.04 и доступ на чтение к приватному репозиторию решения. Текущий стенд работает по адресу `https://89.23.102.94.sslip.io/`. Для другого сервера замените домен и IP в приведённых командах.

Docker Compose запускает интерфейс, API, воркеры, планировщик, PostgreSQL, Redis, MCP-сервер только для чтения и обратный прокси Caddy. Caddy получает сертификат HTTPS для указанного домена.

Фронтенд и API живут на одном домене, поэтому cookie сессии не считается сторонней, а CORS не нужен:

| Путь | Куда идёт |
|---|---|
| `/api/*`, `/auth/*`, `/badge/*`, `/health` | API (FastAPI) |
| `/mcp` | MCP-сервер по готовым публичным результатам |
| всё остальное | интерфейс (Next.js) |

## 1. Сервер

Linux-сервер с Docker Compose (инструкция ниже рассчитана на Ubuntu 24.04; провайдер выбирается при развёртывании). Ориентир для первого прогона: **4 vCPU, 8 ГБ RAM, 80 ГБ SSD**. Минимум для показа: 2 vCPU, 4 ГБ, 40 ГБ — но анализ крупных репозиториев будет медленнее, а места под временные клоны останется мало.

Почему столько: воркеры клонируют репозитории (divkit — 1.3 ГБ), а отчёты в PDF рендерит Chromium.

## 2. Домен

Для публичного стенда нужен домен, указывающий на IP сервера, чтобы получить HTTPS-сертификат.

- **Свой домен**: A-запись на IP сервера.
- **Без покупки домена**: `sslip.io` связывает имя с IP. Для этого стенда используется `89.23.102.94.sslip.io`; Caddy получает HTTPS-сертификат для этого имени.

## 3. Доступ к приватному репозиторию

У аккаунта SourceCraft, чей SSH-ключ используется на сервере, должна быть роль «Просмотр репозитория» или выше для `repo-health-team/case-18-repo-health-score-itimka`. Ссылка-приглашение позволяет человеку принять роль, но не служит паролем для Git. SourceCraft [поддерживает клонирование на виртуальную машину по SSH или HTTPS](https://sourcecraft.dev/portal/docs/ru/sourcecraft/operations/repo-clone). Приватному проекту нужны SSH-ключ или PAT. Ниже — SSH-вариант, при котором токен не попадает в URL Git remote.

На сервере сначала установите Git и создайте отдельный ключ. Команда спросит, защищать ли закрытый ключ парольной фразой; если она задана, перед клонированием добавьте ключ в `ssh-agent`.

```bash
ssh root@89.23.102.94
apt-get update
apt-get install -y git ca-certificates curl
mkdir -p /root/.ssh
chmod 700 /root/.ssh
ssh-keygen -t ed25519 -f /root/.ssh/repo-health-sourcecraft -C repo-health-deploy
cat /root/.ssh/repo-health-sourcecraft.pub
```

Содержимое файла с окончанием `.pub` добавьте в профиль SourceCraft → SSH-ключи аккаунта с правом чтения итогового репозитория. Закрытый ключ — файл без `.pub` — не отправляйте в сообщения и не кладите в Git. Проверка доступа и клонирование:

```bash
ssh -T -i /root/.ssh/repo-health-sourcecraft -o IdentitiesOnly=yes ssh://ssh.sourcecraft.dev
git -c core.sshCommand='ssh -i /root/.ssh/repo-health-sourcecraft -o IdentitiesOnly=yes' clone ssh://ssh.sourcecraft.dev/repo-health-team/case-18-repo-health-score-itimka.git /opt/repo-health
cd /opt/repo-health
git config --local core.sshCommand 'ssh -i /root/.ssh/repo-health-sourcecraft -o IdentitiesOnly=yes'
git remote -v
```

В `git remote -v` должен быть SSH-адрес итогового репозитория. Если у провайдера закрыт порт SSH, [инструкция SourceCraft](https://sourcecraft.dev/portal/docs/ru/sourcecraft/quickstart) допускает порт 443: `ssh://ssh.sourcecraft.dev:443/repo-health-team/case-18-repo-health-score-itimka.git`. Не добавляйте PAT прямо в Git URL.

## 4. Установка Docker и запуск

Для собственного домена создайте A-запись на IP сервера. Для `89.23.102.94.sslip.io` отдельная DNS-запись не требуется. Разрешите входящие TCP 80/443 у провайдера: Caddy использует их для выдачи сертификата. Скрипт `bootstrap.sh` устанавливает Docker и настраивает UFW.

```bash
cd /opt/repo-health
bash deploy/bootstrap.sh
bash deploy/make-env.sh 89.23.102.94.sslip.io
chmod 600 .env
```

Откройте `.env` в редакторе **на сервере**. Заполните `SOURCECRAFT_API_TOKEN`, `YANDEX_OAUTH_CLIENT_ID` и `YANDEX_OAUTH_CLIENT_SECRET`. Первый токен — собственный токен экземпляра сервиса для открытого каталога; он не даёт доступа ко всем закрытым репозиториям. Пользовательский PAT вводится отдельно в личном кабинете. `.env` игнорируется Git и не должен появиться в документации, истории команд или скриншотах. Для непрерывного фонового анализа срок серверного токена должен оставаться действующим.

В OAuth-приложении Яндекс ID типа «Веб-сервисы» укажите права `login:info`, `login:email` и `login:avatar`. Redirect URI для этого стенда: `https://89.23.102.94.sslip.io/auth/yandex/callback`. Client ID и Client secret записываются только в серверный `.env`. Для внешнего стенда используется отдельное приложение Яндекс ID.

AI-разбор использует YandexGPT через Yandex AI Studio, отдельно от входа через Яндекс ID. Создайте сервисный аккаунт с ролью `ai.languageModels.user`, API-ключ с областью `yc.ai.languageModels.execute` и впишите в серверный `.env` `YANDEX_AI_API_KEY` и `YANDEX_AI_FOLDER_ID`. Модель по умолчанию — `gpt://<folder-id>/yandexgpt/latest`. При отсутствии ключа работает явно помеченный разбор по правилам. Модель получает только короткие тезисы из сохранённой публичной оценки и возвращает связное объяснение с ID выбранных фактов. Новые числовые утверждения в ответе отклоняются; исходный код и служебные токены модели не передаются. Разборы генерируются по нажатию и кешируются по ID Score; автоматического обхода всех репозиториев ради AI нет.

```bash
docker compose -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f caddy
```

После выпуска сертификата откройте сайт, `https://89.23.102.94.sslip.io/health` и `https://89.23.102.94.sslip.io/api/docs`. Затем проверьте готовность и соединения:

```bash
docker compose -f docker-compose.prod.yml exec api python -m repohealth doctor --production --network
curl -fsS https://89.23.102.94.sslip.io/health
curl -fsS 'https://89.23.102.94.sslip.io/api/v1/readiness?production=true'
```

Проверка `doctor` должна подтвердить БД, Redis, методику, PDF и SourceCraft. В браузере проверьте вход через Яндекс ID, подключение личного PAT и список доступных репозиториев. Интерфейс и API работают на одном домене.

## 5. Наполнение данными

```bash
cd /opt/repo-health
docker compose -f docker-compose.prod.yml exec api python -m repohealth doctor --production --network
docker compose -f docker-compose.prod.yml exec api python -m repohealth discover
docker compose -f docker-compose.prod.yml exec api python -m repohealth screen --limit 400
docker compose -f docker-compose.prod.yml exec api python -m repohealth refresh-ranks
```

Для отдельной проверки SourceCraft CLI установите и настройте `src` на машине оператора по [официальной инструкции](https://sourcecraft.dev/portal/docs/ru/sourcecraft/operations/cli-quickstart), затем выполните из каталога проекта с установленными Python-зависимостями:

```bash
python -m repohealth verify-cli your-org/your-repo
```

Команда делает два запроса через `src api`: к профилю и указанному репозиторию. Она не выводит ответы CLI и токены. Проверка CLI отдельна от серверного REST-коллектора.

Планировщик подтягивает каталог SourceCraft каждые 6 часов, скрининг запускается каждые 5 минут, а устаревшие оценки направляются на повторный анализ. `screen --limit 400` использует только свободные слоты очереди. Остальные проекты подхватят следующие циклы. Мониторинг: `/api/v1/stats` и `/api/v1/screening`. Для проверки регулярности выполните два завершённых анализа одного тестового проекта и сравните время, статус и факты на вкладке истории.

### Push-вебхуки для управляемых публичных репозиториев

После push в основную ветку подписанное событие ставит **только этот репозиторий** в обычную очередь. Уже сохранённые Score остальных репозиториев остаются доступными. Для репозитория, который уже анализируется, дополнительная проверка повторяет постановку после освобождения резерва. При отсутствии вебхука остаются плановый скрининг и обновление каталога.

Администратор каждого публичного репозитория добавляет в его основную ветку `.sourcecraft/webhooks.yaml` ([формат SourceCraft](https://sourcecraft.dev/portal/docs/ru/sourcecraft/concepts/webhooks)):

```yaml
webhooks:
  hooks:
    - slug: repo-health-push
      name: Repo Health after push
      url: https://89.23.102.94.sslip.io/api/v1/webhooks/sourcecraft
      ssl_verification: true
      active: true
  on:
    repository.push:
      - hooks: [repo-health-push]
```

В SourceCraft откройте **Автоматизации → Вебхуки**, скопируйте ID вебхука и его **ключ подписи**. Запишите их парой в существующий серверный `.env`, например `SOURCECRAFT_WEBHOOK_KEYS='{"123456":"длинный-ключ-из-интерфейса"}'`. Для нескольких вебхуков добавьте пары в тот же JSON. Ключ не добавляйте в Git и не отправляйте в чат. Обновите только API: `docker compose -f docker-compose.prod.yml up -d --no-deps api`. Затем нажмите «Тестовая отправка»: для `webhook.ping` ожидается ответ `ignored`; реальный push основной ветки должен вернуть `queued` и создать запуск с `trigger=webhook`. В SourceCraft можно проверить код ответа и историю отправок. Вебхуки чужих репозиториев могут подключить только их администраторы; наш сервис не получает права делать это за них.

Портфель открытой организации доступен по `/portfolio/<org>`. Его история берётся из уже сохранённых ежедневных Score, а предупреждения появляются только при подтверждённом снижении на 5 и более пунктов между сопоставимыми анализами. В каталоге у каждого проекта есть видимый сигнал здоровья и переход к портфелю.

## 6. Обслуживание

```bash
docker compose -f docker-compose.prod.yml ps                      # состояние
docker compose -f docker-compose.prod.yml logs -f worker          # ход анализа
docker compose -f docker-compose.prod.yml exec api python -m repohealth rescore   # пересчёт после правки методики
docker compose -f docker-compose.prod.yml up -d --build   # пересобрать и обновить локальный код
docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U repohealth repohealth | gzip > backup.sql.gz
```

Обычное обновление — `git pull --ff-only` из `/opt/repo-health`, затем `docker compose -f docker-compose.prod.yml up -d --build` и повторная проверка `doctor`. Если развёрнутый экземпляр зафиксирован для внешней оценки, обновляйте его по правилам этой оценки.

Для обновления этой версии на существующем стенде сначала сохраните резервную копию PostgreSQL, затем пересоберите и обновите сервисы приложения. PostgreSQL и Redis при таком обновлении остаются запущенными; опубликованные Score и история не очищаются:

```bash
cd /opt/repo-health
docker compose -f docker-compose.prod.yml exec -T postgres pg_dump -U repohealth repohealth | gzip > backup-before-ai.sql.gz
git pull --ff-only
# Впишите YANDEX_AI_API_KEY и YANDEX_AI_FOLDER_ID в существующий .env, не пересоздавая его.
docker compose -f docker-compose.prod.yml config --quiet
docker compose -f docker-compose.prod.yml build api worker worker-heavy scheduler web mcp
docker compose -f docker-compose.prod.yml up -d --no-deps api worker worker-heavy scheduler web mcp
docker compose -f docker-compose.prod.yml exec caddy caddy reload --config /etc/caddy/Caddyfile
docker compose -f docker-compose.prod.yml ps
```

API при старте создаст новые таблицы кеша AI и ожидания push-вебхуков. Старые снимки и Score не удаляются. Воркеры во время пересоздания могут прервать текущий анализ; публичные зарезервированные задания восстанавливаются из записей PostgreSQL после истечения lease. На карточке публичного репозитория раскройте «Разбор состояния репозитория» и создайте разбор. Рядом можно по нажатию сверить README на SHA сохранённого снимка с фактами о тестах, CI и лицензии; это не запускает новый анализ. MCP доступен по `https://<домен>/mcp`; он предлагает только чтение рейтинга, Score, фактов, истории, методики, сравнения и моделирование what-if без записи. Портфель откройте по `/portfolio/<org>`.

Для восстановления нужны дамп PostgreSQL, постоянный volume `workdir` с ключами экземпляра и серверный `.env`. Один дамп БД без ключа шифрования не позволит прочитать сохранённые пользовательские токены. `workdir` и `pgdata` нельзя удалять обычным `docker compose down -v`, если данные ещё нужны.

## Если что-то не поднялось

| Симптом | Причина и что делать |
|---|---|
| Caddy не выпускает сертификат | домен не указывает на сервер или закрыты порты 80 и 443; проверьте `dig <домен>` и `ufw status` |
| Нужно понять, готов ли сервис | выполните `docker compose -f docker-compose.prod.yml exec api python -m repohealth doctor --production --network` |
| Git отвечает «Permission denied (publickey)» | проверьте роль просмотра, регистрацию публичного SSH-ключа и SSH-подключение из шага 3 |
| Интерфейс пустой, рейтинг без строк | не подключён служебный SourceCraft PAT или каталог ещё не проанализирован; проверьте серверный `.env`, `/api/v1/readiness?production=true` и `logs -f scheduler worker` |
| Вход через Яндекс ID отдаёт `bad_state` | Redirect URI в приложении не совпадает с `https://<домен>/auth/yandex/callback` |
| Отчёт PDF отдаёт 501 | образ собран без Chromium: пересоберите `docker compose -f docker-compose.prod.yml build api` |
