#!/usr/bin/env bash
# Starts everything each time the codespace starts; the first time takes a few minutes.
# "start.sh info" only shows the address and the first password.
set -euo pipefail
cd "$(dirname "$0")/.."

start() {
  if [ ! -f .env ]; then
    (umask 077 && printf 'POSTGRES_PASSWORD=%s\nEMS_ADMIN_PASSWORD=%s\n' \
      "$(openssl rand -hex 24)" "$(openssl rand -hex 6)" > .env)
  fi
  mkdir -p import
  sudo chown 10001 import   # the user the api container runs as
  sudo chmod 1777 import    # and files can be dropped in from the editor

  for _ in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
  docker compose up -d --build
  for _ in $(seq 60); do curl -fs http://localhost:8080/api/health >/dev/null && break; sleep 2; done
  curl -fsS http://localhost:8080/api/health >/dev/null
}

[ "${1:-}" = info ] || start

if [ -n "${CODESPACE_NAME:-}" ]; then
  url="https://${CODESPACE_NAME}-8080.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
else
  url="http://localhost:8080"
fi
cat <<TEXT

──────────────────────────────────────────────
  EMS VEE：$url

  帳號：admin
  第一次登入的密碼：$(sed -n 's/^EMS_ADMIN_PASSWORD=//p' .env)
  （登入後會請你改成自己的密碼）
──────────────────────────────────────────────
TEXT
