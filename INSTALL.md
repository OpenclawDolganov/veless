# Установка на сервер Ubuntu (кратко)

Релизный комплект «ВелесстройМонтаж» от 30.10.2026.
Полное руководство — **docs/DEPLOY.md**; этот файл — быстрый старт.

## Что в комплекте

* `backend/` — FastAPI + SQLAlchemy + Alembic (10 миграций), Celery-каркас;
* `frontend/dist/` — **готовая сборка SPA/PWA** (Node.js на сервере не нужен;
  основной бандл: `index-B9XnkNUu.js`);
* `frontend/src`, `package.json` — исходники фронтенда (для пересборки);
* `deploy/` — install-ubuntu.sh, veles.service (systemd), nginx-veles.conf;
* `scripts/` — тесты (`run_tests.sh`, 27 наборов / 2669 проверок), бэкапы,
  алерты, сбор логов реальных устройств;
* `loadtest/` — Locust-стенд (`run_loadtest.sh`);
* `monitoring/` — Prometheus/Grafana (compose-профиль monitoring);
* `docs/` — DEPLOY, FIRST_DEPLOY (пошаговая инструкция первого развёртывания),
  ARCHITECTURE, AI_ASSISTANT, PDN_MATRIX, INFRA_CHANGES, REAL_DEVICE_TESTING;
* `.env.example`, `docker-compose.yml`, `Dockerfile` — альтернативный Docker-контур.

## Требования

Ubuntu Server 22.04/24.04, 2+ ГБ ОЗУ, порты **80/443** открыты,
DNS A-запись `app.anatolydolganov.ru` → IP сервера (`dig +short app.anatolydolganov.ru`).

## Установка — 3 команды

```bash
tar xzf velesstroy-release-*.tar.gz && cd velesstroy
sudo bash deploy/install-ubuntu.sh        # домен по умолчанию app.anatolydolganov.ru
curl -s -o /dev/null -w '%{http_code}\n' https://app.anatolydolganov.ru/api/health   # ожидаем 200
# (HEAD /api/health не поддерживается и вернёт 405 — это не ошибка)
```

Скрипт идемпотентен: ставит пакеты (python3-venv, nginx, certbot), копирует код
в `/opt/veles`, создаёт `.env` (случайный SECRET_KEY, `CORS_ORIGINS=https://app.anatolydolganov.ru`,
`USE_ALEMBIC=1`), разворачивает venv, регистрирует systemd-сервис и сайт nginx,
выпускает TLS-сертификат. Фронтенд НЕ пересобирается — берётся готовый `dist`
(BUILD_FRONTEND=auto). БД и хранилище: `/opt/veles/backend/data` (создаётся сам).

## После установки

1. `systemctl status veles` — active (running);
2. Вход: `https://app.anatolydolganov.ru`, учётка `admin` (пароль из сидов —
   **сменить сразу**, страница «Пользователи»);
3. Импорт персонала/справочников: страница «Импорт» (шаблоны XLSX; режимы
   skip/update/delete);
4. Ежедневные бэкапы: cron → `30 3 * * * cd /opt/veles && BACKUPS_DIR=/var/backups/veles bash scripts/backup_cron.sh`;
5. Обновление версии: раздел 6 docs/DEPLOY.md (миграции Alembic применяются
   автоматически при рестарте, `USE_ALEMBIC=1`).

## Контроль целостности комплекта

```bash
sha256sum -c velesstroy-release-*.tar.gz.sha256
```

## Проверка на стенде (до боя)

```bash
python3 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt
bash scripts/run_tests.sh        # ожидается: 27 наборов, 2669/2669, 0 ошибок
```
