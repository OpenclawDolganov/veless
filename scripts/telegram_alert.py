#!/usr/bin/env python3
"""Алерты в Telegram о недоступности veles /health.

Проверяет GET {VELES_BASE_URL}/health; при сбое (и при первом восстановлении)
шлёт сообщение через Bot API sendMessage. Конфигурация из переменных окружения:
TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, VELES_BASE_URL (по умолчанию
http://127.0.0.1:8000). Без токена — пишет в лог (dry-run) и возвращает 0.

Режимы:
  --once   одна проверка (для cron): выход 0 — здоровье ok, 2 — сбой;
  (без флагов) демон: интервал VELES_CHECK_INTERVAL секунд (по умолчанию 30).
Файл состояния VELES_ALERT_STATE (по умолчанию /tmp/veles_alert_state.json)
предотвращает повторные сообщения об одном и том же событии.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = os.environ.get("VELES_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
INTERVAL = int(os.environ.get("VELES_CHECK_INTERVAL", "30"))
STATE = os.environ.get("VELES_ALERT_STATE", "/tmp/veles_alert_state.json")


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_state() -> dict:
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def save_state(st: dict) -> None:
    try:
        with open(STATE, "w") as f:
            json.dump(st, f)
    except Exception:  # noqa: BLE001
        pass


def send(text: str) -> None:
    if not TOKEN or not CHAT_ID:
        log(f"dry-run (нет TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID): {text}")
        return
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = json.dumps({"chat_id": CHAT_ID, "text": text}).encode()
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
        log(f"telegram: {text}")
    except Exception as e:  # noqa: BLE001
        log(f"telegram error: {type(e).__name__}: {e}")


def check_health() -> tuple[bool, str]:
    url = f"{BASE_URL}/health"
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            body = json.loads(r.read().decode())
        ok = r.status == 200 and body.get("status") == "ok"
        comps = body.get("components", {})
        bad = [k for k, v in comps.items() if not v.get("ok")]
        return ok and not bad, (f"компоненты с сбоем: {bad}" if bad else "ok")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def run_once() -> int:
    ok, detail = check_health()
    st = load_state()
    prev = st.get("ok")
    if not ok:
        log(f"FAIL: {detail}")
        if prev is not False:
            send(f"\U0001F534 veles /health: сбой ({detail}) — {BASE_URL}")
        st["ok"] = False
        save_state(st)
        return 2
    log("ok")
    if prev is False:
        send(f"\U0001F7E2 veles /health: восстановлено — {BASE_URL}")
    st["ok"] = True
    save_state(st)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--once", action="store_true", help="одна проверка (cron)")
    args = ap.parse_args()
    if args.once:
        return run_once()
    log(f"демон: интервал {INTERVAL} с, цель {BASE_URL}/health")
    while True:
        try:
            run_once()
        except Exception as e:  # noqa: BLE001
            log(f"loop error: {type(e).__name__}: {e}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
