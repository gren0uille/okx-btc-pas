#!/bin/sh
# запуск Superset: служебная база, администратор, импорт дашбордов, веб-сервер
set -e
superset db upgrade
superset fab create-admin --username "$SUPERSET_ADMIN_USER" \
  --firstname Admin --lastname PAS \
  --email admin@example.com --password "$SUPERSET_ADMIN_PASSWORD" || true
superset init

python /app/prepare_import.py
superset import-dashboards --path /tmp/dashboards.zip \
  --username "$SUPERSET_ADMIN_USER" \
  || echo "ОШИБКА: дашборды не импортированы"

exec /usr/bin/run-server.sh
