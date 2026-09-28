# Развёртывание сервиса

Всё поднимается одной командой в контейнерах: интерфейс, API, воркеры, планировщик, PostgreSQL, Redis
и обратный прокси Caddy, который сам выпускает сертификат HTTPS.

Фронтенд и API живут на одном домене, поэтому cookie сессии не считается сторонней, а CORS не нужен:

| Путь | Куда идёт |
|---|---|
| `/api/*`, `/auth/*`, `/badge/*`, `/health` | API (FastAPI) |
| всё остальное | интерфейс (Next.js) |

## 1. Сервер

Timeweb Cloud, Ubuntu 24.04. Рекомендуемая конфигурация: **4 vCPU, 8 ГБ RAM, 80 ГБ NVMe**.
Минимум для показа: 2 vCPU, 4 ГБ, 40 ГБ — но анализ крупных репозиториев будет медленнее,
а места под временные клоны останется мало.

Почему столько: воркеры клонируют репозитории (divkit — 1.3 ГБ), а отчёты в PDF рендерит Chromium.

## 2. Домен

Нужен домен, указывающий на IP сервера: без него не выпустить сертификат, а Яндекс ID не примет `localhost`.

- **Свой домен**: A-запись на IP сервера.
- **Без покупки домена**: сервис `sslip.io` отдаёт имя по IP. Для `203.0.113.10` домен будет
  `203-0-113-10.sslip.io` — он уже указывает на ваш сервер, и Caddy выпустит для него сертификат.

## 3. Установка

```bash
ssh root@<IP сервера>

git clone <адрес репозитория> /opt/repo-health
cd /opt/repo-health

bash deploy/bootstrap.sh              # Docker и файрвол
bash deploy/make-env.sh <ваш-домен>   # .env с постоянными секретами
nano .env                             # вписать SOURCECRAFT_PAT

docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f caddy   # дождаться выпуска сертификата
```

Через минуту сервис доступен по `https://<ваш-домен>`.

## 4. Наполнение данными

```bash
cd /opt/repo-health
docker compose -f docker-compose.prod.yml exec api python -m repohealth discover
docker compose -f docker-compose.prod.yml exec api python -m repohealth screen --limit 400
docker compose -f docker-compose.prod.yml exec api python -m repohealth refresh-ranks
```

Обход каталога занимает около двух минут, анализ 400 репозиториев — порядка получаса.
Дальше планировщик обновляет данные сам: подтягивает каталог SourceCraft каждые 6 часов,
досчитывает скрининг каждые 20 минут и пересчитывает устаревшие репозитории по свежести каждые 30 минут.

## 5. Вход через Яндекс ID

1. Создайте приложение на <https://oauth.yandex.ru/client/new>.
2. Платформа «Веб-сервисы», права `login:info` и `login:email`.
3. **Redirect URI**: `https://<ваш-домен>/auth/yandex/callback`
4. Хост для кнопки или виджета (если поле обязательное): `<ваш-домен>`
5. Впишите `YANDEX_OAUTH_CLIENT_ID` и `YANDEX_OAUTH_CLIENT_SECRET` в `.env`, затем
   `docker compose -f docker-compose.prod.yml up -d api`.

## 6. Обслуживание

```bash
docker compose -f docker-compose.prod.yml ps                      # состояние
docker compose -f docker-compose.prod.yml logs -f worker          # ход анализа
docker compose -f docker-compose.prod.yml exec api python -m repohealth rescore   # пересчёт после правки методики
docker compose -f docker-compose.prod.yml pull && docker compose -f docker-compose.prod.yml up -d --build   # обновление
docker compose -f docker-compose.prod.yml exec postgres pg_dump -U repohealth repohealth | gzip > backup.sql.gz
```

Секреты `SESSION_SECRET` и `TOKEN_ENCRYPTION_KEY` менять нельзя: после смены слетят сессии,
а сохранённые токены пользователей перестанут расшифровываться. Файл `.env` в git не попадает.

## Если что-то не поднялось

| Симптом | Причина и что делать |
|---|---|
| Caddy не выпускает сертификат | домен не указывает на сервер или закрыты порты 80 и 443; проверьте `dig <домен>` и `ufw status` |
| Интерфейс пустой, рейтинг без строк | каталог ещё не проанализирован: выполните шаг 4 или проверьте `logs -f scheduler worker` |
| «Не подключён персональный токен» | в `.env` пустой `SOURCECRAFT_PAT` |
| Вход через Яндекс ID отдаёт `bad_state` | Redirect URI в приложении не совпадает с `https://<домен>/auth/yandex/callback` |
| Отчёт PDF отдаёт 501 | образ собран без Chromium: пересоберите `docker compose -f docker-compose.prod.yml build api` |
