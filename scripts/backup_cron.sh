#!/usr/bin/env bash
# =============================================================================
#  Обёртка для cron: оба бэкапа (БД + хранилище) с журналом в backups/backup.log.
#
#  Crontab (ежедневно в 02:00):
#    0 2 * * * /opt/veles/scripts/backup_cron.sh >> /opt/veles/backups/cron.log 2>&1
#
#  Альтернатива без cron — сервис по расписанию в docker-compose.yml
#  (см. docs/DEPLOY.md, раздел «Резервное копирование»).
# =============================================================================
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="${VELES_BACKUP_LOG:-$ROOT/backups/backup.log}"
mkdir -p "$(dirname "$LOG")"
{
  echo "=== $(date '+%F %T') backup_cron start ==="
  bash "$ROOT/scripts/backup_db.sh"    && echo "db: ok"    || echo "db: FAIL ($?)"
  bash "$ROOT/scripts/backup_minio.sh" && echo "minio: ok" || echo "minio: FAIL ($?)"
  echo "=== $(date '+%F %T') backup_cron finish ==="
} | tee -a "$LOG"
