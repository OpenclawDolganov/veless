#!/usr/bin/env python3
"""Скриншоты всех ключевых экранов (desktop 1440×1000 + mobile 390×844).

Результат: docs/screenshots/*.png и галерея-превью docs/shots/index.html.
Внутри — обёртка над браузерным скриптом e2e/shots.mjs (Chromium headless).

    python3 scripts/screens.py                 # сервер на :8000 с DEMO_DATA=1
    BASE=http://10.0.0.5:8000 python3 scripts/screens.py

Требования: node ≥ 18 и установленный puppeteer (cd e2e && npm ci).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = os.environ.get("BASE", "http://127.0.0.1:8000")


def main() -> int:
    node = shutil.which("node")
    if not node:
        print("нужен Node.js ≥ 18: установите node и повторите")
        return 1
    if not (ROOT / "e2e" / "node_modules" / "puppeteer").exists():
        print("puppeteer не установлен: выполните  cd e2e && npm ci")
        return 1
    try:
        health = httpx.get(f"{BASE}/api/health", timeout=10)
    except Exception:
        health = None
    if health is None or health.status_code != 200:
        print(f"бэкенд не отвечает на {BASE}. Запустите:"
              "\n  cd backend && DEMO_DATA=1 .venv/bin/uvicorn app.main:app --port 8000")
        return 1
    if not health.json().get("demo_data"):
        print("внимание: сервер без DEMO_DATA=1 — экраны будут пустыми")
    env = {**os.environ, "BASE": BASE}
    return subprocess.call([node, "e2e/shots.mjs"], cwd=ROOT, env=env)


if __name__ == "__main__":
    sys.exit(main())
