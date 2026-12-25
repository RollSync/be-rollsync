#!/usr/bin/env bash
# Deploy one image tag of the API or the web, with automatic roll back (system design §12.3).
#   ./deploy.sh api <tag>     the api and worker containers, e.g. ./deploy.sh api 3f9c2ab…
#   ./deploy.sh web <tag>     Caddy with the React files,    e.g. ./deploy.sh web 3f9c2ab…-production
# Run on the server next to .env: by the pipeline through aws/remote-deploy.sh on AWS, or by
# hand over SSH on-prem.
set -euo pipefail
cd "$(dirname "$0")"

USAGE="usage: deploy.sh <api|web> <image-tag>"
COMPONENT=${1:?$USAGE}
NEW_TAG=${2:?$USAGE}
case "$COMPONENT" in
  api) TAG_VAR=APP_TAG; SERVICES=(api worker) ;;
  web) TAG_VAR=WEB_TAG; SERVICES=(caddy) ;;
  *) echo "$USAGE" >&2; exit 1 ;;
esac
STATE_FILE=.deployed_${COMPONENT}_tag
PREV_TAG=$(cat "$STATE_FILE" 2>/dev/null || true)
CADDYFILE_STATE=.caddyfile_sha

# One deploy at a time on this server: the API and the web pipelines can finish together.
exec 9>"${TMPDIR:-/tmp}/rollsync-deploy.lock"
flock --wait 900 9

# One value from .env, without sourcing the whole file.
envValue() {
  grep -E "^$1=" .env | tail -n 1 | cut -d= -f2-
}

# Both tags are always set, so deploying one never moves the other back to .env's default.
APP_TAG=$(cat .deployed_api_tag 2>/dev/null || envValue APP_TAG)
WEB_TAG=$(cat .deployed_web_tag 2>/dev/null || envValue WEB_TAG)
export APP_TAG WEB_TAG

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

# Caddy reads the Caddyfile when it starts, and a replaced file isn't seen by a running
# container, so an API deploy that brings a changed Caddyfile gives Caddy a new container
# (once the web has been deployed at all; a web deploy makes a new one anyway).
caddyfileSha() {
  sha256sum Caddyfile | cut -d' ' -f1
}

refreshCaddy() {
  if [[ -s .deployed_web_tag && "$(caddyfileSha)" != "$(cat "$CADDYFILE_STATE" 2>/dev/null || true)" ]]; then
    docker compose up -d --force-recreate caddy
  fi
}

apiReady() {
  docker compose exec -T api python -c \
    "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health/ready', timeout=3)" \
    >/dev/null 2>&1
}

# Caddy is up and has loaded its config (its admin endpoint answers inside the container).
# Caddy depends on the api, so the API has to be deployed first, once.
webReady() {
  docker compose exec -T caddy wget -q -O /dev/null http://127.0.0.1:2019/config/ >/dev/null 2>&1
}

ready() {
  for _ in $(seq 1 30); do
    if { [[ "$COMPONENT" == api ]] && apiReady; } || { [[ "$COMPONENT" == web ]] && webReady; }; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo "==> deploying $COMPONENT $NEW_TAG (previous: ${PREV_TAG:-none})"
export "$TAG_VAR=$NEW_TAG"
docker compose pull "${SERVICES[@]}"
if [[ "$COMPONENT" == api ]]; then
  # Migrations are expand -> migrate -> contract, so the previous tag still runs on the new schema.
  docker compose run --rm migrate
  applyDbRoles
fi
docker compose up -d "${SERVICES[@]}"
if [[ "$COMPONENT" == api ]]; then
  refreshCaddy
fi

if ready; then
  echo "$NEW_TAG" > "$STATE_FILE"
  caddyfileSha > "$CADDYFILE_STATE"
  docker image prune -f >/dev/null
  echo "==> $COMPONENT $NEW_TAG is live"
  exit 0
fi

echo "!!  health check failed for $COMPONENT $NEW_TAG" >&2
if [[ -z "$PREV_TAG" ]]; then
  echo "!!  no previous tag to roll back to" >&2
  exit 1
fi
echo "==> rolling back to $PREV_TAG" >&2
export "$TAG_VAR=$PREV_TAG"
docker compose up -d "${SERVICES[@]}"
ready && echo "==> rolled back to $PREV_TAG" >&2
exit 1
