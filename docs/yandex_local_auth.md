# Вход через Яндекс ID: локальная настройка

Для локальной установки и внешнего сервера используйте разные OAuth-приложения. Redirect URI каждого приложения должен точно совпадать с адресом API в соответствующем окружении.

## Приложение Яндекс ID

1. В [кабинете разработчика Яндекс ID](https://oauth.yandex.ru/client/new/id/) создайте приложение **«Для авторизации пользователей» → «Веб-сервисы»**.
2. Укажите контактную почту и Redirect URI вида `http://localhost:8000/auth/yandex/callback`. Если API запущено на другом порту, замените `8000` на фактический порт.
3. Разрешите `login:info`, `login:email` и `login:avatar`. Последнее право требуется для отображения портрета пользователя. После изменения прав уже созданного приложения войдите в сервис заново.
4. Запишите Client ID и Client secret в локальный `.env`:

```dotenv
PUBLIC_BASE_URL=http://localhost:3000
API_BASE_URL=http://localhost:8000
YANDEX_OAUTH_CLIENT_ID=<Client ID>
YANDEX_OAUTH_CLIENT_SECRET=<Client secret>
```

Адреса в `.env` должны соответствовать фактическим портам интерфейса и API. Файл `.env` исключён из Git; не помещайте его содержимое в коммиты, отчёты и снимки экрана.

Для внешнего сервера создайте отдельное приложение с Redirect URI `https://<домен>/auth/yandex/callback` и укажите его ключи в серверном `.env`. Пример серверной конфигурации приведён в [руководстве развёртывания](../deploy/README.md).

Яндекс ID подтверждает личность пользователя. Доступ к его репозиториям SourceCraft определяется отдельно: пользователь подключает свой SourceCraft PAT в личном кабинете Repo Health.

Документация Яндекса: [регистрация приложения](https://yandex.ru/dev/id/doc/ru/register-client), [настройка Redirect URI](https://yandex.ru/dev/id/doc/ru/register-auth), [поля профиля](https://yandex.ru/dev/id/doc/ru/user-information).
