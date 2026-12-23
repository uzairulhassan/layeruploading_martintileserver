#!/usr/bin/env bash
# Run on a disposable runner, with no production credentials or volumes.
set -euo pipefail
bash -n scripts/deploy.sh
bash scripts/health.sh --test
id="verify-${GITHUB_RUN_ID:-$$}"
password=$(openssl rand -hex 20)
docker run --rm -v "$PWD:/app:ro" -w /app node:22-slim node --test sdk_tests/sdk.test.mjs
docker build -t "$id" .
docker network create "$id" >/dev/null
cleanup() {
  docker rm -fv "$id" >/dev/null || true
  docker network rm "$id" >/dev/null || true
}
trap cleanup EXIT
docker run -d --name "$id" --network "$id" --network-alias postgis \
  -e POSTGRES_PASSWORD="$password" postgis/postgis:18-3.6 >/dev/null
for _ in {1..60}; do
  if docker exec "$id" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
docker exec "$id" psql -U postgres -v ON_ERROR_STOP=1 -c 'CREATE ROLE martin_reader'
docker exec "$id" createdb -U postgres geolayers
docker run --rm --network "$id" --entrypoint sh \
  -e DEBUG=False -e SECURE_SSL_REDIRECT=False -e SESSION_COOKIE_SECURE=False -e CSRF_COOKIE_SECURE=False -e SECRET_KEY="$(openssl rand -hex 40)" -e ALLOWED_HOSTS=localhost,testserver \
  -e TILE_AUTH_SHARED_SECRET="$(openssl rand -hex 32)" \
  -e DATABASE_URL="postgis://postgres:$password@postgis:5432/geolayers" \
  "$id" -ec '
    python manage.py check
    python manage.py makemigrations --check --dry-run
    python manage.py collectstatic --noinput
    python manage.py test --noinput
  '
