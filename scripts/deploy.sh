#!/usr/bin/env bash
# Called under the shared VPS lock after checking out the verified revision.
set -euo pipefail
cd "$(dirname "$0")/.."
service=web
compose=(docker compose -f docker-compose.prod.yml)
revision=$(git rev-parse HEAD)
echo "Deploying $revision"
"${compose[@]}" config --quiet
current=$("${compose[@]}" ps -q "$service")
old_image=''
if [[ -n "$current" ]]; then
  old_image=$(docker inspect --format '{{.Image}}' "$current")
  docker image tag "$old_image" geolayers-previous:latest
fi

export RELEASE_IMAGE="geolayers-release:current"
"${compose[@]}" build "$service"
manage() {
  "${compose[@]}" run --rm --no-deps -T --entrypoint python "$service" manage.py "$@"
}
manage check
if ! manage migrate --check; then
  # Take a fresh database snapshot before applying any pending migrations.
  docker exec geo-postgis sh -ec 'umask 077; pg_dump -U postgres -Fc geolayers > /backups/geolayers-before-"$1".dump' sh "$revision"
fi

verify() {
  bash scripts/health.sh &&
    "${compose[@]}" exec -T "$service" python manage.py migrate --check &&
    "${compose[@]}" exec -T "$service" python manage.py shell -c "from django.db import connection; connection.ensure_connection()"
}

if "${compose[@]}" up -d --no-build "$service" && verify; then
  echo "Deployed $revision"
  exit 0
fi

echo "Deployment failed" >&2
if [[ -n "$old_image" ]]; then
  echo "Restoring previous application image"
  export RELEASE_IMAGE=geolayers-previous:latest
  "${compose[@]}" up -d --no-build "$service"
  verify
  echo "Previous image restored. Review any applied migrations separately."
fi
exit 1
