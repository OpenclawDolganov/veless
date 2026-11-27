#!/usr/bin/env bash
# =============================================================================
#  Нагрузочный тест «ВелесстройМонтаж» (Задача 7 этапа 3) — одной командой:
#
#    bash loadtest/run_loadtest.sh                 # 50 пользователей, 3 минуты
#    LOADTEST_USERS=100 LOADTEST_DURATION=5m bash loadtest/run_loadtest.sh
#
#  Скрипт поднимает бэкенд на ОТДЕЛЬНОЙ нагрузочной БД (backend/data/load_veles.db,
#  порт 8002) — боевая/демо-база и дев-сервер не затрагиваются, — прогоняет Locust
#  и складывает отчёты (CSV, HTML, лог, сводка) в loadtest/reports/.
#  Код возврата: 0 — цели достигнуты (ошибок < 1%, p95 агрегированный < 1 с),
#  1 — цели не достигнуты, 2 — инфраструктурная ошибка.
# =============================================================================
set -uo pipefail

cd "$(dirname "$0")/.." || exit 2
ROOT="$(pwd)"
BACKEND="$ROOT/backend"
PORT="${VELES_LOAD_PORT:-8002}"
USERS="${LOADTEST_USERS:-50}"
SPAWN="${LOADTEST_SPAWN:-10}"
DURATION="${LOADTEST_DURATION:-3m}"
DB="$BACKEND/data/load_veles.db"
REPORTS="$ROOT/loadtest/reports"
STAMP="$(date +%Y%m%d_%H%M%S)"
PREFIX="$REPORTS/load_${STAMP}_u${USERS}"
LOG="${PREFIX}_server.log"

if [ -x "$BACKEND/.venv/bin/python" ]; then
  PY="$BACKEND/.venv/bin/python"; PIP="$BACKEND/.venv/bin/pip"; UV="$BACKEND/.venv/bin/uvicorn"
else
  echo "Нет backend/.venv — создайте окружение (см. README)."; exit 2
fi
"$PY" -c "import locust" >/dev/null 2>&1 || {
  echo "Устанавливаю locust..."; "$PIP" install -q -r loadtest/requirements.txt || exit 2; }

mkdir -p "$REPORTS" "$BACKEND/data"
rm -f "$DB" "$DB-wal" "$DB-shm"
rm -rf "$BACKEND/data/load_storage"

echo "Нагрузочная БД : $DB (создаётся заново, демо-данные)"
echo "Порт           : $PORT"
echo "Пользователи   : $USERS (spawn $SPAWN/s), длительность $DURATION"
echo "Отчёты         : $PREFIX*"

cd "$BACKEND" || exit 2
DATABASE_URL="sqlite:///$DB" \
DEMO_DATA=1 \
CELERY_TASK_ALWAYS_EAGER=1 \
REDIS_ENABLED=0 \
STORAGE_DIR="$BACKEND/data/load_storage" \
  "$UV" app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning > "$LOG" 2>&1 &
SERVER_PID=$!
cd "$ROOT" || exit 2

cleanup() { kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null; }
trap cleanup EXIT

# --- ждать готовности (демо-сиды занимают время) ------------------------------
READY=0
for _ in $(seq 1 120); do
  if "$PY" - "$PORT" <<'PYWAIT' >/dev/null 2>&1
import sys, httpx
r = httpx.get(f"http://127.0.0.1:{sys.argv[1]}/health", timeout=3)
sys.exit(0 if r.status_code in (200, 503) else 1)
PYWAIT
  then READY=1; break; fi
  sleep 1
done
[ "$READY" = 1 ] || { echo "Сервер не поднялся, см. $LOG"; exit 2; }

# --- прогон Locust ------------------------------------------------------------
"$BACKEND/.venv/bin/locust" -f loadtest/locustfile.py \
  --headless --host "http://127.0.0.1:$PORT" \
  -u "$USERS" -r "$SPAWN" -t "$DURATION" \
  --csv "$PREFIX" --html "${PREFIX}_report.html" \
  --exit-code-on-error 0 --loglevel WARNING 2>&1 | tee "${PREFIX}_console.txt"
LOCUST_RC=${PIPESTATUS[0]}
[ "$LOCUST_RC" = 0 ] || { echo "Locust завершился с кодом $LOCUST_RC"; exit 2; }

# --- сводка и вердикт ----------------------------------------------------------
"$PY" - "$PREFIX" "$USERS" "$DURATION" <<'PYSUM'
import csv, sys
prefix, users, duration = sys.argv[1], sys.argv[2], sys.argv[3]
rows = list(csv.DictReader(open(prefix + "_stats.csv", encoding="utf-8")))
agg = next(r for r in rows if r["Name"] == "Aggregated")
reqs = int(agg["Request Count"]); fails = int(agg["Failure Count"])
p95 = int(agg["95%"]); p99 = int(agg["99%"]); avg = float(agg["Average Response Time"])
rate = (fails / reqs * 100) if reqs else 100.0
ok_err = rate < 1.0
ok_p95 = p95 < 1000
lines = [
    f"# Сводка нагрузочного прогона {prefix.rsplit('/', 1)[-1]}",
    "",
    f"* Пользователей: {users}, длительность: {duration}, spawn: 10/с.",
    f"* Запросов: {reqs}, ошибок: {fails} ({rate:.2f}%).",
    f"* Среднее: {avg:.0f} мс, p95: {p95} мс, p99: {p99} мс, RPS: {float(agg['Requests/s']):.1f}.",
    f"* Цель «ошибок < 1%»: {'достигнута' if ok_err else 'НЕ достигнута'}.",
    f"* Цель «p95 < 1000 мс»: {'достигнута' if ok_p95 else 'НЕ достигнута'}.",
    "",
    "| Операция | Запросов | Ошибок | Среднее, мс | p95, мс |",
    "|---|---|---|---|---|",
]
for r in rows:
    if r["Name"] == "Aggregated":
        continue
    lines.append(f"| {r['Name']} | {r['Request Count']} | {r['Failure Count']} "
                 f"| {float(r['Average Response Time']):.0f} | {r['95%']} |")
open(prefix + "_summary.md", "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines[:8]))
sys.exit(0 if (ok_err and ok_p95) else 1)
PYSUM
SUM_RC=$?
echo
[ "$SUM_RC" = 0 ] && echo "ВЕРДИКТ: целевые показатели достигнуты." \
                  || echo "ВЕРДИКТ: целевые показатели НЕ достигнуты (см. сводку)."
exit "$SUM_RC"
