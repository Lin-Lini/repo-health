# Развёртывание сервиса

Всё поднимается одной командой в контейнерах: интерфейс, API, воркеры, планировщик, PostgreSQL, Redis
и обратный прокси Caddy, который сам выпускает сертификат HTTPS.

Фронтенд и API живут на одном домене, поэтому cookie сессии не считается сторонней, а CORS не нужен:

| Путь | Куда идёт |
|---|---|
| `/api/*`, `/auth/*`, `/badge/*`, `/health` | API (FastAPI) |
| всё остальное | интерфейс (Next.js) |

## 1. Сервер

Linux-сервер с Docker Compose (инструкция ниже рассчитана на Ubuntu 24.04; провайдер выбирается при развёртывании). Ориентир для первого прогона: **4 vCPU, 8 ГБ RAM, 80 ГБ SSD**.
Минимум для показа: 2 vCPU, 4 ГБ, 40 ГБ — но анализ крупных репозиториев будет медленнее,
а места под временные клоны останется мало.

Почему столько: воркеры клонируют репозитории (divkit — 1.3 ГБ), а отчёты в PDF рендерит Chromium.

## 2. Домен

Для публичного стенда нужен домен, указывающий на IP сервера, чтобы получить HTTPS-сертификат.

- **Свой домен**: A-запись на IP сервера.
- **Без покупки домена**: сервис `sslip.io` отдаёт имя по IP. Для `203.0.113.10` домен будет
  `203-0-113-10.sslip.io` — он уже указывает на ваш сервер, и Caddy выпустит для него сертификат.

## 3. Установка

```bash
ssh root@<IP сервера>

# Для приватного репозитория заранее настройте SSH-ключ аккаунта
# с ролью «Просмотр репозитория» или выше в SourceCraft.
# Пригласительная ссылка сама по себе не является Git-учётными данными.
git clone ssh://ssh.sourcecraft.dev/repo-health-team/case-18-repo-health-score-itimka.git /opt/repo-health
cd /opt/repo-health

bash deploy/bootstrap.sh              # Docker и файрвол
bash deploy/make-env.sh <ваш-домен>   # домен, БД и базовые параметры сервера
# Заполните в .env SOURCECRAFT_API_TOKEN или SOURCECRAFT_PAT, а также ключи Yandex OAuth.

docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f caddy   # дождаться выпуска сертификата
```

Перед запуском заполните в `.env` серверную переменную `SOURCECRAFT_API_TOKEN` (или `SOURCECRAFT_PAT`),
`YANDEX_OAUTH_CLIENT_ID`, `YANDEX_OAUTH_CLIENT_SECRET`; файл создаёт `deploy/make-env.sh` с правами `0600`.
Для постоянного фонового анализа токен должен оставаться действующим или автоматически обновляться.
После старта сервис доступен по `https://<ваш-домен>`. В кабинете пользователи вводят только свой
персональный SourceCraft PAT после входа через Яндекс ID. Запись служебных настроек через публичный API отключена.

## 4. Наполнение данными

```bash
cd /opt/repo-health
docker compose -f docker-compose.prod.yml exec api python -m repohealth doctor --production --network
docker compose -f docker-compose.prod.yml exec api python -m repohealth discover
docker compose -f docker-compose.prod.yml exec api python -m repohealth screen --limit 400
docker compose -f docker-compose.prod.yml exec api python -m repohealth refresh-ranks
```

Для отдельной проверки SourceCraft CLI установите и настройте `src` на машине оператора по
[официальной инструкции](https://sourcecraft.dev/portal/docs/ru/sourcecraft/operations/cli-quickstart),
затем выполните из каталога проекта с установленными Python-зависимостями:

```bash
python -m repohealth verify-cli your-org/your-repo
```

Команда делает два запроса через `src api`: к профилю и к указанному репозиторию. Она не выводит
ответы CLI и токены. Этот smoke подтверждает CLI отдельно от серверного REST-коллектора;
проверка должна пройти на целевом окружении перед сдачей.

Первичное наполнение и все последующие проверки выполняют серверные контейнеры. Планировщик подтягивает каталог
SourceCraft каждые 6 часов, ставит новые/изменившиеся репозитории в ограниченную очередь каждые 5 минут
и пересчитывает устаревшие каждые 30 минут. `screen --limit 400` заполняет только свободные слоты очереди,
а остальное автоматически подхватят следующие циклы. Смотрите `/api/v1/screening`: `scored`,
`needs_screening`, `pending_default`, `pending_heavy` и `coverage_pct`.

## 5. Вход через Яндекс ID

1. Создайте приложение на <https://oauth.yandex.ru/client/new>.
2. Платформа «Веб-сервисы», права `login:info`, `login:email` и `login:avatar` для портрета в кабинете. После добавления права в существующее приложение пользователям нужно войти заново.
3. **Redirect URI**: `https://<ваш-домен>/auth/yandex/callback`
4. Хост для кнопки или виджета (если поле обязательное): `<ваш-домен>`
5. Вставьте Client ID и Client secret в серверный `.env` как `YANDEX_OAUTH_CLIENT_ID` и `YANDEX_OAUTH_CLIENT_SECRET`, затем перезапустите контейнеры. Пользователю эти настройки недоступны.

## 6. Обслуживание

```bash
docker compose -f docker-compose.prod.yml ps                      # состояние
docker compose -f docker-compose.prod.yml logs -f worker          # ход анализа
docker compose -f docker-compose.prod.yml exec api python -m repohealth rescore   # пересчёт после правки методики
docker compose -f docker-compose.prod.yml pull && docker compose -f docker-compose.prod.yml up -d --build   # обновление
docker compose -f docker-compose.prod.yml exec postgres pg_dump -U repohealth repohealth | gzip > backup.sql.gz
```

Технические ключи экземпляра сервис создаёт сам в `/app/workdir/instance_secrets.env`; volume `workdir`
нужно сохранять между рестартами. Служебные OAuth/PAT-секреты храните в серверном `.env` с правами `0600`.

## Если что-то не поднялось

| Симптом | Причина и что делать |
|---|---|
| Caddy не выпускает сертификат | домен не указывает на сервер или закрыты порты 80 и 443; проверьте `dig <домен>` и `ufw status` |
| Нужно понять, готов ли сервис | выполните `docker compose -f docker-compose.prod.yml exec api python -m repohealth doctor --production --network` |
| Интерфейс пустой, рейтинг без строк | не подключён служебный SourceCraft PAT или каталог ещё не проанализирован; проверьте серверный `.env`, `/api/v1/readiness?production=true` и `logs -f scheduler worker` |
| Вход через Яндекс ID отдаёт `bad_state` | Redirect URI в приложении не совпадает с `https://<домен>/auth/yandex/callback` |
| Отчёт PDF отдаёт 501 | образ собран без Chromium: пересоберите `docker compose -f docker-compose.prod.yml build api` |
