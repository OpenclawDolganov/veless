#!/usr/bin/env bash
# =============================================================================
#  Бэкап БД «ВелесстройМонтаж» в backups/db/ с ротацией 30 дней.
#
#  PostgreSQL (DATABASE_URL=postgresql…) : pg_dump | gzip → veles_<ts>.sql.gz
#  SQLite     (DATABASE_URL=sqlite…)    : WAL-чекпоинт + копия файла → veles_<ts>.sqlite.gz
#
#  Переменные: DATABASE_URL (или .env в корне), BACKUPS_DIR (по умолчанию <repo>/backups),
#  BACKUP_RETENTION_DAYS (по умолчанию 30), PGPASSWORD для pg_dump.
# =============================================================================
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a || true
BACKUPS_DIR="${BACKUPS_DIR:-$ROOT/backups}"
RETENTION="${BACKUP_RETENTION_DAYS:-30}"
TS="$(date +%Y%m%d-%H%M%S)"
DB_DIR="$BACKUPS_DIR/db"
mkdir -p "$DB_DIR"

URL="${DATABASE_URL:-sqlite:///$ROOT/backend/data/veles.db}"

if [[ "$URL" == postgres* ]]; then
  # postgresql+psycopg2://user:pass@host:port/dbname → параметры для pg_dump
  PURE="${URL#*://}"; PURE="${PURE#*@}"           # host:port/db
  HOSTPORT="${PURE%%/*}"; DBNAME="${PURE#*/}"; DBNAME="${DBNAME%%\?*}"
  AUTH="${URL#*://}"; AUTH="${AUTH%%@*}"
  PGUSER="${AUTH%%:*}"; export PGPASSWORD="${AUTH#*:}"
  export PGHOST="${HOSTPORT%%:*}"
  PGPORT_PART="${HOSTPORT#*:}"; [ "$PGPORT_PART" != "$HOSTPORT" ] && export PGPORT="$PGPORT_PART"
  OUT="$DB_DIR/veles_$TS.sql.gz"
  pg_dump -U "$PGUSER" -d "$DBNAME" --no-owner --no-privileges | gzip -9 > "$OUT"
  echo "pg_dump → $OUT ($(du -h "$OUT" | cut -f1))"
else
  DBFILE="${URL#sqlite:///}"
  [ "${DBFILE:0:1}" != "/" ] && DBFILE="$ROOT/$DBFILE"
  [ -f "$DBFILE" ] || { echo "Файл БД не найден: $DBFILE" >&2; exit 1; }
  OUT="$DB_DIR/veles_$TS.sqlite.gz"
  # согласованная копия: WAL-чекпоинт + sqlite backup API (или cp, если нет python3)
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$DBFILE" "$BACKUPS_DIR/.tmp_$TS.sqlite" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
dst = sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()
PY
    gzip -9 -c "$BACKUPS_DIR/.tmp_$TS.sqlite" > "$OUT"
    rm -f "$BACKUPS_DIR/.tmp_$TS.sqlite"
  else
    gzip -9 -c "$DBFILE" > "$OUT"
  fi
  echo "sqlite backup → $OUT ($(du -h "$OUT" | cut -f1))"
fi

# ротация: старше RETENTION дней
find "$DB_DIR" -type f \( -name 'veles_*.sql.gz' -o -name 'veles_*.sqlite.gz' \) \
     -mtime +"$RETENTION" -print -delete || true
echo "backup_db: готово, ротация >${RETENTION}д выполнена"
