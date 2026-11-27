#!/usr/bin/env bash
# =============================================================================
#  Бэкап файлового хранилища архива (MinIO или filesystem) в backups/minio/<ts>/.
#
#  STORAGE_BACKEND=minio     : mc mirror alias/bucket → backups/minio/<ts>/
#                              (mc настраивается алиасом VELES_MC_ALIAS, по умолчанию veles)
#  STORAGE_BACKEND=filesystem: cp -a STORAGE_DIR → backups/minio/<ts>/
#  Ротация: каталоги backups/minio/* старше BACKUP_RETENTION_DAYS (30) удаляются.
# =============================================================================
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a || true
BACKUPS_DIR="${BACKUPS_DIR:-$ROOT/backups}"
RETENTION="${BACKUP_RETENTION_DAYS:-30}"
TS="$(date +%Y%m%d-%H%M%S)"
OUT="$BACKUPS_DIR/minio/$TS"
mkdir -p "$OUT"

if [ "${STORAGE_BACKEND:-filesystem}" = "minio" ]; then
  ALIAS="${VELES_MC_ALIAS:-veles}"
  BUCKET="${MINIO_BUCKET:-veles}"
  command -v mc >/dev/null 2>&1 || { echo "нужен mc (minio client)" >&2; exit 1; }
  mc alias set "$ALIAS" "http://${MINIO_ENDPOINT:-minio:9000}" \
     "${MINIO_ACCESS_KEY:-veles}" "${MINIO_SECRET_KEY:-veles-secret-key}" >/dev/null
  mc mirror "$ALIAS/$BUCKET" "$OUT" >/dev/null
  echo "mc mirror $ALIAS/$BUCKET → $OUT"
else
  SRC="${STORAGE_DIR:-$ROOT/backend/data/storage}"
  [ -d "$SRC" ] || { echo "Каталог хранилища не найден: $SRC" >&2; exit 1; }
  cp -a "$SRC/." "$OUT/"
  echo "filesystem $SRC → $OUT ($(du -sh "$OUT" | cut -f1))"
fi

find "$BACKUPS_DIR/minio" -mindepth 1 -maxdepth 1 -type d -mtime +"$RETENTION" \
     -print -exec rm -rf {} + || true
echo "backup_minio: готово, ротация >${RETENTION}д выполнена"
