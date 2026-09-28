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

# Пароль базы данных. Остальные служебные токены подключаются в кабинете сервиса.
POSTGRES_PASSWORD=$(rand 18)

SC_RATE_LIMIT_RPS=8
WORKDIR=/app/workdir
ENVEOF

chmod 600 .env
echo "Создан .env для $DOMAIN."
echo "После запуска откройте https://$DOMAIN/cabinet и заполните первичную настройку сервиса."
echo "Redirect URI для приложения Яндекс ID: https://$DOMAIN/auth/yandex/callback"
