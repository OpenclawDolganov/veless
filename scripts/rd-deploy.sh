#!/usr/bin/env bash
# Helpers for scripts/deploy.sh. The caller supplies the real systemd and proc paths.
rd_api_dir() {
  local proc_root=$1 pid value
  pid=$(systemctl show veles -p MainPID --value)
  if [[ "$pid" =~ ^[1-9][0-9]*$ ]]; then
    if [[ ! -r "$proc_root/$pid/environ" ]]; then
      echo "Не удалось прочитать окружение работающего API." >&2
      return 1
    fi
    value=$(tr '\0' '\n' < "$proc_root/$pid/environ" | sed -n 's/^RD_DATA_DIR=//p' | tail -n 1)
    # Repository default when RD_DATA_DIR was not present in the process.
    value=${value:-/opt/veles/backend/data/rd}
  elif [[ -f /opt/veles/backend/data/rd/rd.sqlite3 && -f /opt/veles/data/rd/rd.sqlite3 ]]; then
    echo 'Две базы РД, а API остановлен: невозможно определить активную очередь.' >&2
    return 1
  elif [[ -f /opt/veles/backend/data/rd/rd.sqlite3 ]]; then
    value=/opt/veles/backend/data/rd
  else
    value=/opt/veles/data/rd
  fi
  case "$value" in
    /opt/veles/backend/data/rd|/opt/veles/data/rd) printf '%s\n' "$value" ;;
    *) echo "Нестандартный RD_DATA_DIR API: $value. Проверьте конфигурацию." >&2; return 1 ;;
  esac
}

rd_write_overrides() {
  local systemd_root=$1 data_dir=$2 unit dir tmp
  case "$data_dir" in
    /opt/veles/backend/data/rd|/opt/veles/data/rd) ;;
    *) echo 'Недопустимый каталог РД.' >&2; return 1 ;;
  esac
  for unit in veles veles-rd-worker; do
    dir="$systemd_root/$unit.service.d"
    mkdir -p "$dir"
    tmp=$(mktemp "$dir/.veles-rd-queue.XXXXXX")
    printf '[Service]\nEnvironment="RD_DATA_DIR=%s"\nReadWritePaths="%s"\n' "$data_dir" "$data_dir" > "$tmp"
    chmod 0644 "$tmp"
    mv -f "$tmp" "$dir/zzzz-veles-rd-queue.conf"
  done
}

rd_verify_process() {
  local unit=$1 expected=$2 proc_root=$3 pid actual
  systemctl is-active --quiet "$unit"
  pid=$(systemctl show "$unit" -p MainPID --value)
  [[ "$pid" =~ ^[1-9][0-9]*$ && -r "$proc_root/$pid/environ" ]] || {
    echo "Нет работающего процесса $unit." >&2; return 1;
  }
  actual=$(tr '\0' '\n' < "$proc_root/$pid/environ" | sed -n 's/^RD_DATA_DIR=//p' | tail -n 1)
  [[ "$actual" == "$expected" ]] || {
    echo "$unit использует RD_DATA_DIR=$actual вместо $expected." >&2; return 1;
  }
}
