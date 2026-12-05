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
# An explicit RD_DATA_DIR selects the live API queue even when .env specifies
# an older location. Preserve the existing precedence for other settings.
RD_BACKUP_OVERRIDE=${RD_DATA_DIR-}
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a || true
[ -z "$RD_BACKUP_OVERRIDE" ] || RD_DATA_DIR=$RD_BACKUP_OVERRIDE
# Scheduled backups on the systemd deployment use the same queue as the API.
# With an ambiguous or unreadable active configuration, fail rather than back up
# a different database. Non-systemd installations keep their existing defaults.
if [ -z "$RD_BACKUP_OVERRIDE" ] && [ "$ROOT" = /opt/veles ] && command -v systemctl >/dev/null 2>&1; then
  source "$ROOT/scripts/rd-deploy.sh"
  RD_DATA_DIR=$(rd_api_dir /proc)
fi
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

# Копируем архив РД после основной БД: опубликованные PDF неизменяемы.
# Backup API включает данные WAL; снимок не требует остановки воркера.
if [ -n "${RD_DATA_DIR:-}" ]; then
  RD_BACKUP_ROOT="$RD_DATA_DIR"
elif [ -d "$ROOT/data/rd" ]; then
  RD_BACKUP_ROOT="$ROOT/data/rd"
else
  RD_BACKUP_ROOT="$ROOT/backend/data/rd"
fi
if [ -f "$RD_BACKUP_ROOT/rd.sqlite3" ]; then
  python3 - "$RD_BACKUP_ROOT" "$DB_DIR/rd_$TS.tar.gz" <<'PYRD'
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import sys
import tarfile
import tempfile

root, output = Path(sys.argv[1]), Path(sys.argv[2])
# Create temporary files on the backup filesystem and publish only a complete archive.
with tempfile.TemporaryDirectory(prefix=".rd-backup-", dir=output.parent) as scratch:
    snapshot = Path(scratch) / "rd.sqlite3"
    with sqlite3.connect((root / "rd.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as src:
        with sqlite3.connect(snapshot) as dst:
            src.backup(dst)
    with sqlite3.connect(snapshot) as snap:
        hashes = [row[0] for row in snap.execute("SELECT DISTINCT file_sha256 FROM rd_revision")]
    archive = Path(scratch) / "archive.tar.gz"
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        tar.add(snapshot, arcname="rd.sqlite3")
        for digest in hashes:
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError("Некорректный SHA-256 PDF в базе РД")
            pdf = root / digest[:2] / f"{digest}.pdf"
            if not pdf.is_file():
                raise FileNotFoundError(f"В архиве РД отсутствует PDF {digest}")
            checksum = hashlib.sha256()
            with pdf.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    checksum.update(block)
            if checksum.hexdigest() != digest:
                raise ValueError(f"Контрольная сумма PDF {digest} не совпадает")
            tar.add(pdf, arcname=f"{digest[:2]}/{digest}.pdf")
    os.replace(archive, output)
print(f"RD backup → {output} ({len(hashes)} PDF)")
PYRD
fi

# ротация: старше RETENTION дней
find "$DB_DIR" -type f \( -name 'veles_*.sql.gz' -o -name 'veles_*.sqlite.gz' -o -name 'rd_*.tar.gz' \) \
     -mtime +"$RETENTION" -print -delete || true
echo "backup_db: готово, ротация >${RETENTION}д выполнена"
