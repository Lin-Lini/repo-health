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

# Служебные ключи задаёт администратор в этом файле, пользовательский кабинет их не меняет.
POSTGRES_PASSWORD=$(rand 18)
SOURCECRAFT_API_TOKEN=
SOURCECRAFT_PAT=
SOURCECRAFT_WEBHOOK_KEYS={}
YANDEX_OAUTH_CLIENT_ID=
YANDEX_OAUTH_CLIENT_SECRET=
YANDEX_AI_API_KEY=
YANDEX_AI_FOLDER_ID=
YANDEX_AI_MODEL=yandexgpt/latest

SC_RATE_LIMIT_RPS=8
MAX_PENDING_DEFAULT=24
MAX_PENDING_HEAVY=4
WORKDIR=/app/workdir
ENVEOF

chmod 600 .env
echo "Создан .env для $DOMAIN."
echo "Перед запуском заполните в .env SOURCECRAFT_API_TOKEN или SOURCECRAFT_PAT и ключи Yandex OAuth."
echo "Redirect URI для приложения Яндекс ID: https://$DOMAIN/auth/yandex/callback"
