#!/usr/bin/env bash
# =============================================================================
#  Сбор артефактов теста на реальных устройствах (Задача 8 этапа 3).
#  Требует adb (Android platform-tools) на ПК тестировщика и телефон с
#  включённой отладкой по USB. См. docs/REAL_DEVICE_TESTING.md, раздел 9.
#
#    bash scripts/real_device_logs.sh start    # начать запись logcat
#    bash scripts/real_device_logs.sh shot A3  # скриншот с меткой пункта
#    bash scripts/real_device_logs.sh bug      # полный bugreport (при падении)
#    bash scripts/real_device_logs.sh stop     # остановить запись, сложить всё
# =============================================================================
set -uo pipefail

OUT="${DEVICE_REPORTS_DIR:-$(cd "$(dirname "$0")/.." && pwd)/device_reports}"
STAMP_FILE="$OUT/.current_stamp"
PKG_FILTER="${DEVICE_PKG:-veles}"   # подстрока фильтра logcat (имя пакета/Chromium)

need_adb() {
  command -v adb >/dev/null 2>&1 || {
    echo "adb не найден. Установите Android platform-tools и повторите."; exit 2; }
  adb get-state >/dev/null 2>&1 || {
    echo "Устройство не подключено (adb get-state). Включите отладку по USB."; exit 2; }
}

case "${1:-}" in
  start)
    need_adb
    mkdir -p "$OUT"
    STAMP="$(date +%Y%m%d_%H%M%S)"
    echo "$STAMP" > "$STAMP_FILE"
    adb logcat -c
    ( adb logcat -v time | grep --line-buffered -iE "$PKG_FILTER|chromium|cr_" \
        > "$OUT/logcat_$STAMP.txt" ) &
    echo $! > "$OUT/.logcat_pid"
    echo "Запись logcat начата: $OUT/logcat_$STAMP.txt (pid $(cat "$OUT/.logcat_pid"))"
    ;;
  shot)
    need_adb
    [ -f "$STAMP_FILE" ] || { echo "Сначала: start"; exit 2; }
    STAMP="$(cat "$STAMP_FILE")"
    LABEL="${2:-manual}"
    adb exec-out screencap -p > "$OUT/shot_${STAMP}_${LABEL}.png"
    echo "Скриншот: $OUT/shot_${STAMP}_${LABEL}.png"
    ;;
  bug)
    need_adb
    mkdir -p "$OUT"
    STAMP="$(date +%Y%m%d_%H%M%S)"
    adb bugreport "$OUT/bugreport_$STAMP.zip"
    echo "Bugreport: $OUT/bugreport_$STAMP.zip"
    ;;
  stop)
    if [ -f "$OUT/.logcat_pid" ]; then
      kill "$(cat "$OUT/.logcat_pid")" 2>/dev/null
      rm -f "$OUT/.logcat_pid" "$STAMP_FILE"
      echo "Запись остановлена. Артефакты: $OUT"
    else
      echo "Активная запись не найдена."
    fi
    ;;
  *)
    echo "Использование: $0 {start|shot [пункт]|bug|stop}"; exit 2
    ;;
esac
