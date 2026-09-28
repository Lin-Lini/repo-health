#!/usr/bin/env bash
# Создаёт .env сервиса с постоянными секретами.
# Использование:  bash deploy/make-env.sh repo-health.example.com
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" ]]; then
  echo "Укажите домен: bash deploy/make-env.sh repo-health.example.com" >&2
  exit 1
fi
if [[ -f .env ]]; then
  echo ".env уже существует — не перезаписываю. Удалите его, если нужно создать заново." >&2
  exit 1
fi

rand() { head -c "$1" /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_'; }

cat > .env <<ENVEOF
# --- сервис $DOMAIN ---
SITE_DOMAIN=$DOMAIN
PUBLIC_BASE_URL=https://$DOMAIN
API_BASE_URL=https://$DOMAIN

# Служебный токен SourceCraft: sourcecraft.dev → Домой → Доступ → Персональные токены доступа
SOURCECRAFT_PAT=

# Постоянные секреты: менять нельзя, иначе слетят сессии и сохранённые токены пользователей
POSTGRES_PASSWORD=$(rand 18)
SESSION_SECRET=$(rand 32)
TOKEN_ENCRYPTION_KEY=$(head -c 32 /dev/urandom | base64)

# Вход через Яндекс ID: oauth.yandex.ru/client/new
# Redirect URI: https://$DOMAIN/auth/yandex/callback
YANDEX_OAUTH_CLIENT_ID=
YANDEX_OAUTH_CLIENT_SECRET=

SC_RATE_LIMIT_RPS=8
WORKDIR=/app/workdir
ENVEOF

chmod 600 .env
echo "Создан .env для $DOMAIN."
echo "Осталось вписать SOURCECRAFT_PAT и, если нужен вход, ключи Яндекс ID."
echo "Redirect URI для приложения Яндекс ID: https://$DOMAIN/auth/yandex/callback"
