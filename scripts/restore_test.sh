#!/usr/bin/env bash
# =============================================================================
#  Тест восстановления: свежий бэкап разворачивается во временную БД и
#  проверяется целостность (счётчики ключевых таблиц сверяются с боевой БД).
#
#  Ключевые таблицы: users, workers, work_facts, shift_reports, rebar_positions.
#  Выход: 0 — восстановление подтверждено; 1 — ошибка/расхождение.
# =============================================================================
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a || true
BACKUPS_DIR="${BACKUPS_DIR:-$ROOT/backups}"
URL="${DATABASE_URL:-sqlite:///$ROOT/backend/data/veles.db}"
TABLES="users workers work_facts shift_reports rebar_positions"

LATEST="$(ls -1 "$BACKUPS_DIR"/db/veles_*.sql.gz "$BACKUPS_DIR"/db/veles_*.sqlite.gz 2>/dev/null | sort | tail -1 || true)"
[ -n "$LATEST" ] || { echo "Нет ни одного бэкапа в $BACKUPS_DIR/db" >&2; exit 1; }
echo "Свежий бэкап: $LATEST"

TMP="$(mktemp -d /tmp/veles_restore.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

counts() { # $1 — sqlite-файл или "pg:<dbname>"
  if [ "${1#pg:}" != "$1" ]; then
    psql -At -d "${1#pg:}" -c "select 'users='||(select count(*) from users)||' workers='||(select count(*) from workers)||' work_facts='||(select count(*) from work_facts)||' shift_reports='||(select count(*) from shift_reports)||' rebar_positions='||(select count(*) from rebar_positions)"
  else
    python3 - "$1" <<'PY'
import sqlite3, sys
c = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
print(" ".join(f"{t}={c.execute(f'select count(*) from {t}').fetchone()[0]}"
               for t in "users workers work_facts shift_reports rebar_positions".split()))
PY
  fi
}

if [[ "$LATEST" == *.sql.gz ]] && [[ "$URL" == postgres* ]]; then
  RESTORE_DB="veles_restore_test"
  dropdb --if-exists "$RESTORE_DB" 2>/dev/null || true
  createdb "$RESTORE_DB"
  gunzip -c "$LATEST" | psql -q -d "$RESTORE_DB" >/dev/null
  GOT="$(counts "pg:$RESTORE_DB")"
  WANT="$(counts "pg:${URL#*://}" 2>/dev/null || echo "")"
  [ -n "$WANT" ] && PURE="${URL#*://}"; PURE="${PURE#*@}"; DBNAME="${PURE#*/}"
  WANT="$(counts "pg:${DBNAME%%\?*}")"
  dropdb --if-exists "$RESTORE_DB" || true
else
  gunzip -c "$LATEST" > "$TMP/restored.sqlite"
  GOT="$(counts "$TMP/restored.sqlite")"
  DBFILE="${URL#sqlite:///}"; [ "${DBFILE:0:1}" != "/" ] && DBFILE="$ROOT/$DBFILE"
  WANT="$(counts "$DBFILE")"
fi

echo "восстановлено : $GOT"
echo "боевая база   : $WANT"
[ "$GOT" = "$WANT" ] || { echo "РАСХОЖДЕНИЕ счётчиков — восстановление не подтверждено" >&2; exit 1; }
for t in $TABLES; do
  v="$(echo "$GOT" | tr ' ' '\n' | grep "^$t=" | cut -d= -f2)"
  echo "  ✓ $t: $v записей"
done
echo "restore_test: целостность подтверждена"
