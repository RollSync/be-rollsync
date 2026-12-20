#!/usr/bin/env bash
# Deploy one image tag, with automatic roll back (system design §12.3).
#   ./deploy.sh <tag>      e.g. ./deploy.sh 3f9c2ab
# Run on the server (through SSM on AWS, or SSH over the tunnel on-prem), next to .env.
set -euo pipefail
cd "$(dirname "$0")"

NEW_TAG=${1:?usage: deploy.sh <image-tag>}
STATE_FILE=.deployed_tag
PREV_TAG=$(cat "$STATE_FILE" 2>/dev/null || true)

# One value from .env, without sourcing the whole file.
envValue() {
  grep -E "^$1=" .env | tail -n 1 | cut -d= -f2-
}

# Create or update the rollsync_app database user and its grants (db/roles.sql).
# Secrets reach psql as environment variables, so they never show in `ps`.
applyDbRoles() {
  local ownerUrl appPassword
  ownerUrl=$(envValue MIGRATION_DATABASE_URL)
  appPassword=$(envValue APP_DB_PASSWORD)
  : "${ownerUrl:?set MIGRATION_DATABASE_URL in .env}"
  : "${appPassword:?set APP_DB_PASSWORD in .env}"
  OWNER_URL=${ownerUrl/postgresql+asyncpg:/postgresql:} APP_DB_PASSWORD=$appPassword \
    docker run --rm --network rollsync_default -e OWNER_URL -e APP_DB_PASSWORD \
      -v "$PWD/db:/db:ro" postgres:16 sh -c 'psql "$OWNER_URL" -q -f /db/roles.sql'
}

ready() {
  for _ in $(seq 1 30); do
    if docker compose exec -T api python -c \
      "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health/ready', timeout=3)" \
      >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo "==> deploying $NEW_TAG (previous: ${PREV_TAG:-none})"
export APP_TAG=$NEW_TAG
docker compose pull api worker
# Migrations are expand -> migrate -> contract, so the previous tag still runs on the new schema.
docker compose run --rm migrate
applyDbRoles
docker compose up -d --remove-orphans

if ready; then
  echo "$NEW_TAG" > "$STATE_FILE"
  docker image prune -f >/dev/null
  echo "==> $NEW_TAG is live"
  exit 0
fi

echo "!!  health check failed for $NEW_TAG" >&2
if [[ -z "$PREV_TAG" ]]; then
  echo "!!  no previous tag to roll back to" >&2
  exit 1
fi
echo "==> rolling back to $PREV_TAG" >&2
export APP_TAG=$PREV_TAG
docker compose up -d --remove-orphans
ready && echo "==> rolled back to $PREV_TAG" >&2
exit 1
