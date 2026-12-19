#!/usr/bin/env bash
# OWNER: M1. Nightly logical backup of Postgres + MinIO mirror. Retains 14 days. Run from cron on the host:
#   15 2 * * *  cd /opt/civictrack && ./infra/backup/backup.sh >> /var/log/civictrack-backup.log 2>&1
# Restore: docker compose exec -T db pg_restore -U ct -d civictrack --clean --if-exists < backups/<file>.dump
set -euo pipefail
OUT="${BACKUP_DIR:-./backups}"; mkdir -p "$OUT"
TS=$(date -u +%Y%m%dT%H%M%SZ)
docker compose exec -T db pg_dump -U ct -Fc civictrack > "$OUT/civictrack-$TS.dump"
sha256sum "$OUT/civictrack-$TS.dump" > "$OUT/civictrack-$TS.dump.sha256"
# media derivatives (originals are deleted by design)
docker compose run --rm --entrypoint sh minio -c "mc alias set l http://minio:9000 ct ctctctct >/dev/null && mc mirror --overwrite l/ct-media /data/backup-media" || true
find "$OUT" -name 'civictrack-*.dump*' -mtime +14 -delete
echo "backup ok: $OUT/civictrack-$TS.dump"
