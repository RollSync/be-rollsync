#!/usr/bin/env bash
# Database backup with pg_dump (system design §12.2, §12.4).
#   ./backup.sh hourly    on-prem, kept 48 hours
#   ./backup.sh nightly   on-prem, kept 30 days
#   ./backup.sh weekly    AWS (on top of RDS point-in-time restore); S3 keeps it 1 year
# Schedule with cron. Reads BACKUP_* and AGE_RECIPIENT from .env.
set -euo pipefail
cd "$(dirname "$0")"
set -a; source .env; set +a

KIND=${1:?usage: backup.sh hourly|nightly|weekly}
case "$KIND" in
  hourly)  KEEP_MINUTES=$((48 * 60)) ;;
  nightly) KEEP_MINUTES=$((30 * 24 * 60)) ;;
  weekly)  KEEP_MINUTES=$((14 * 24 * 60)) ;;
  *) echo "unknown kind: $KIND" >&2; exit 1 ;;
esac

: "${BACKUP_DATABASE_URL:?set BACKUP_DATABASE_URL in .env}"
OUT_DIR="${BACKUP_DIR:-/var/backups/rollsync}/$KIND"
mkdir -p "$OUT_DIR"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
FILE="$OUT_DIR/rollsync-$STAMP.dump"

# pg_dump runs in a postgres:16 container on the compose network, so it reaches
# the on-prem "postgres" container and RDS alike.
DUMP=(docker run --rm --network rollsync_default postgres:16 pg_dump --format=custom "$BACKUP_DATABASE_URL")
if [[ -n "${AGE_RECIPIENT:-}" ]]; then
  FILE="$FILE.age"
  "${DUMP[@]}" | age --recipient "$AGE_RECIPIENT" > "$FILE.partial"
else
  "${DUMP[@]}" > "$FILE.partial"
fi
mv "$FILE.partial" "$FILE"
echo "==> wrote $FILE ($(du -h "$FILE" | cut -f1))"

if [[ -n "${BACKUP_USB_DIR:-}" ]]; then
  mkdir -p "$BACKUP_USB_DIR/$KIND"
  cp "$FILE" "$BACKUP_USB_DIR/$KIND/"
  find "$BACKUP_USB_DIR/$KIND" -name 'rollsync-*.dump*' -mmin +"$KEEP_MINUTES" -delete
fi

if [[ -n "${BACKUP_S3_URI:-}" ]]; then
  aws s3 cp "$FILE" "$BACKUP_S3_URI/$KIND/" --only-show-errors
fi

# Local copies only; off-site retention is set by the bucket's lifecycle rule.
find "$OUT_DIR" -name 'rollsync-*.dump*' -mmin +"$KEEP_MINUTES" -delete
