#!/usr/bin/env bash
# Подготовка чистого сервера Ubuntu 22.04/24.04 под сервис Repo Health.
# Запускать от root:  bash deploy/bootstrap.sh
set -euo pipefail

echo "==> Обновление пакетов"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl git ufw

if ! command -v docker >/dev/null; then
  echo "==> Установка Docker"
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
docker --version && docker compose version

echo "==> Файрвол: оставляем ssh, http, https"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
ufw status | head -8

echo
echo "Готово. Дальше:"
echo "  1) git clone <репозиторий> /opt/repo-health && cd /opt/repo-health"
echo "  2) bash deploy/make-env.sh <домен>"
echo "  3) docker compose -f docker-compose.prod.yml up -d --build"
