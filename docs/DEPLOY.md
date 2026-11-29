# Развёртывание «ВелесстройМонтаж» на Ubuntu (app.anatolydolganov.ru)

Целевая схема: сервер на Ubuntu (обычный ПК), приложение доступно в интернете по
адресу **https://app.anatolydolganov.ru**. Бэкенд FastAPI (uvicorn) слушает
`127.0.0.1:8000` и раздаёт **и API, и собранный SPA**; nginx принимает внешний
трафик на 80/443 и проксирует его на uvicorn; TLS — бесплатный сертификат
Let's Encrypt (certbot) с автопродлением.

```
Интернет ──► nginx (80→443, TLS, gzip) ──► uvicorn 127.0.0.1:8000
                                            ├─ /api/...   (FastAPI)
                                            └─ /, /assets (frontend/dist, SPA+PWA)
                                            БД: SQLite-файл (или PostgreSQL)
```

Содержимое каталога `deploy/`:

| Файл | Назначение |
|---|---|
| `install-ubuntu.sh` | автоматическая установка/обновление (запускается из корня репозитория под sudo) |
| `veles.service` | единица systemd для uvicorn (`--proxy-headers`, рестарт, hardening) |
| `nginx-veles.conf` | сайт nginx для `app.anatolydolganov.ru` (HTTP→HTTPS, TLS, gzip, proxy) |

---

## 1. Требования

- Ubuntu Server 22.04 LTS или 24.04 LTS, от 2 ГБ ОЗУ, от 10 ГБ диска.
- Открытые порты **80** и **443** (проброшены на роутере до этой машины, если она за NAT).
- **DNS**: A-запись `app.anatolydolganov.ru` → белый IP сервера. Без A-записи
  certbot не выдаст сертификат (проверка: `dig +short app.anatolydolganov.ru`).
- Исходный код системы (этот репозиторий) — скопировать на сервер
  (`git clone`, `rsync` или флешка).

## 2. Быстрая установка (скрипт)

```bash
# на сервере, из корня репозитория:
sudo bash deploy/install-ubuntu.sh

# если домен/e-mail другие:
sudo DOMAIN=app.anatolydolganov.ru EMAIL=admin@anatolydolganov.ru \
     bash deploy/install-ubuntu.sh
```

Скрипт: ставит пакеты (python3-venv, nginx, certbot, при необходимости Node 20),
создаёт системного пользователя `veles`, копирует код в `/opt/veles`, создаёт
`/opt/veles/.env` со случайным `SECRET_KEY`, разворачивает venv и зависимости,
собирает фронтенд (если нет готового `frontend/dist`), регистрирует
`veles.service` и сайт nginx, выпускает сертификат и делает редирект на HTTPS.

Повторный запуск скрипта = **обновление**: код и зависимости обновляются,
а `/opt/veles/.env` и `/opt/veles/backend/data` (БД, хранилище) не трогаются.

Проверка после установки:

```bash
systemctl status veles            # active (running)
curl -s -o /dev/null -w '%{http_code}\n' https://app.anatolydolganov.ru/api/health   # 200
```

## 3. Ручная установка (если скрипт не подходит)

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:c821034fffed70d4aaf6614d51047a82605b65f315d5dc82aa01acab609b7d70 -->

```bash
# 1) пакеты
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nginx certbot python3-certbot-nginx

# 2) пользователь и код
sudo useradd --system --home /opt/veles --shell /usr/sbin/nologin veles
sudo mkdir -p /opt/veles && sudo cp -a . /opt/veles/    # из корня репозитория
sudo mkdir -p /opt/veles/backend/data/storage

# 3) окружение Python
sudo python3 -m venv /opt/veles/backend/.venv
sudo /opt/veles/backend/.venv/bin/pip install -r /opt/veles/backend/requirements.txt

# 4) production-сборка фронтенда (Node.js 20.19+ или 22.12+)
cd /opt/veles/frontend && npm ci && npm run build

# 5) .env — см. раздел 4 (создать /opt/veles/.env, chmod 600)

# 6) systemd + nginx
sudo cp /opt/veles/deploy/veles.service /etc/systemd/system/
sudo cp /opt/veles/deploy/veles-scheduler.service /etc/systemd/system/
# самоподписанная заглушка TLS (без неё nginx -t падает: listen 443 ssl
# требует ssl_certificate; certbot позже заменит пути на Let's Encrypt)
sudo mkdir -p /etc/nginx/ssl /var/www/html
sudo openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout /etc/nginx/ssl/veles-selfsigned.pem -out /etc/nginx/ssl/veles-selfsigned.pem \
  -subj "/CN=app.anatolydolganov.ru" && sudo chmod 600 /etc/nginx/ssl/veles-selfsigned.pem
sudo cp /opt/veles/deploy/nginx-veles.conf /etc/nginx/sites-available/veles
sudo ln -s /etc/nginx/sites-available/veles /etc/nginx/sites-enabled/veles
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl daemon-reload
sudo systemctl enable --now veles veles-scheduler && sudo systemctl reload nginx

# 7) права и TLS
sudo chown -R veles:veles /opt/veles
sudo certbot --nginx -d app.anatolydolganov.ru   # домен за Cloudflare: временно «DNS only»
sudo ufw allow 'Nginx Full' && sudo ufw allow OpenSSH   # если ufw включён
```

<!-- /coderabbit-ai-generated:v1 -->

## 4. Ключевые значения `/opt/veles/.env`

```ini
ENVIRONMENT=production
SECRET_KEY=<случайные 64 hex — openssl rand -hex 32>
CORS_ORIGINS=https://app.anatolydolganov.ru
DATABASE_URL=sqlite:////opt/veles/backend/data/veles.db   # абсолютный путь!
STORAGE_BACKEND=filesystem
STORAGE_DIR=/opt/veles/backend/data/storage
FRONTEND_DIST=/opt/veles/frontend/dist
DEMO_DATA=0            # прод без демо-данных; справочники сидируются всегда
DEMO_USERS=0           # без демо-учёток: bootstrap-админ со случайным паролем
RUN_SCHEDULER=0        # планировщик — отдельный юнит veles-scheduler.service
LOGIN_RATE_LIMIT=1     # блокировка логина после 10 неудач (429 + Retry-After)
LOG_JSON=1             # структурированные JSON-логи со сквозным request_id
MAX_UPLOAD_MB=10
USE_ALEMBIC=1          # схема БД управляется миграциями (ставится скриптом)
SIGNATURE_PROVIDER=simple   # простая ЭП; gosuslugi/cryptopro — каркасы на будущее
```

После изменения `.env`: `sudo systemctl restart veles veles-scheduler`.

**Планировщик** (просроченные отчёты, ночной бэкап, алерты о недоставленных
уведомлениях каждые 30 мин) работает отдельной единицей
`deploy/veles-scheduler.service` — `python -m app.services.scheduler` с
`RUN_SCHEDULER=1`. В API-процессе держите `RUN_SCHEDULER=0`: иначе при
нескольких воркерах uvicorn задачи выполнялись бы повторно.

## 5. Первый вход и данные

- **`DEMO_USERS=0` (прод-установка по умолчанию):** демо-учётки не создаются.
  При первом старте `bootstrap_admin` заводит пользователя `admin`
  (ФИО «Администратор системы») со **случайным паролем**:
  - пароль записывается в `/opt/veles/backend/data/initial_admin_password.txt`
    (права 600) и один раз печатается в лог (`journalctl -u veles`);
  - при первом входе система требует сменить пароль (модальное окно,
    флаг `must_change_password`); после смены удалите файл с паролем:
    `sudo shred -u /opt/veles/backend/data/initial_admin_password.txt`.
- **`DEMO_USERS=1` (разработка/демо):** создаются учётки из сидов
  (`admin`, `manager`, `prorab`, `prorab2`, `shop_foreman`, `engineer`;
  пароль `demo123`) — смените пароли или отключите учётки перед боевым
  использованием.
- Импорт персонала/справочников: страница «Импорт» (XLSX из `backend/imports`).
- `DEMO_DATA=1` — только для демонстрации; в проде не включать.

## 6. Обновление версии

```bash
cd /opt/veles            # (или свежая копия репозитория)
sudo rsync -a --delete --exclude backend/.venv --exclude backend/data \
     --exclude frontend/node_modules ./ /opt/veles/
sudo /opt/veles/backend/.venv/bin/pip install -r /opt/veles/backend/requirements.txt
cd /opt/veles/frontend && sudo npm ci && sudo npm run build
sudo chown -R veles:veles /opt/veles && sudo systemctl restart veles
```

При `USE_ALEMBIC=1` миграции схемы применяются автоматически на старте
(`alembic upgrade head` внутри `init_db`). Проверить текущую ревизию вручную:

```bash
cd /opt/veles/backend && sudo -u veles ALEMBIC_DATABASE_URL="$(grep ^DATABASE_URL /opt/veles/.env | cut -d= -f2-)" \
    .venv/bin/alembic current
```

### Обновление с комплекта 20261029 (1.0.0) до 1.5.0

Особенностей переноса нет: схема БД расширялась миграциями Alembic
(Head `52eb7dff8db6`), при `USE_ALEMBIC=1` они применятся на первом старте
автоматически. Данные (`backend/data`, `.env`) не трогаются ни установщиком,
 ни обновлением. Новые статические ассеты (логотипы, иконки) приезжают
в комплекте в `frontend/dist`; service worker `veles-v12` обновит кэш
у клиентов сам. После обновления проверьте: `curl -s https://app.anatolydolganov.ru/api/health` (GET; HEAD маршрут не поддерживает — 405)
(200, версия 1.5.0) и `alembic current` = `52eb7dff8db6`.

PWA-клиенты подтянут новую версию автоматически: при следующем запуске
service worker (`public/sw.js`, версия `veles-vN`) сверяет кэш и обновляет
ассеты; офлайн-очередь неотправленных отчётов при этом сохраняется (IndexedDB).

### Обновление до 1.6.0 (виртуальный помощник)

Схема БД: одна новая миграция Alembic `c4a7e1d90b31` (таблица
`assistant_events`), при `USE_ALEMBIC=1` применяется на первом старте.
После обновления проверьте: `/api/healthz` (200, версия 1.6.0) и
`alembic current` = `c4a7e1d90b31`. Service worker `veles-v13` обновит кэш
клиентов сам. Важно: бэкенд определяет наличие `frontend/dist` на старте —
если фронтенд пересобирается на сервере, после `npm run build` нужен
`systemctl restart veles`.

### Обновление до 1.9.x (помощник: LLM, напоминания, автозапуск Ollama)

Схема БД: миграции `d5e8f2a61b7c` (assistant_chats) и `e6f9a3b72c8d`
(assistant_reminders + opt-out), при `USE_ALEMBIC=1` применяются на первом
старте; после обновления проверьте `/api/health` (200, версия 1.9.3) и
`alembic current` = `e6f9a3b72c8d`. Service worker `veles-v17`.

**1.9.3** (паспорт площадки — редактирование администратором) — чисто кодовый
релиз: **новых миграций нет**, `alembic upgrade head` — no-op. Обновление:

```bash
# на сервере, из распакованного комплекта 1.9.3 (код + собранный frontend/dist)
sudo rsync -a --exclude='.env' --exclude='backend/data' --exclude='backend/.venv' \
  ./ /opt/veles/                                  # .env и данные БД не трогаем
sudo /opt/veles/backend/.venv/bin/pip install -r /opt/veles/backend/requirements.txt
sudo chown -R veles:veles /opt/veles
sudo systemctl restart veles
curl -s localhost:8000/api/health | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["version"],d["status"])'
```

### Обновление до 1.10.0 («Древо объекта» + ведомость объёмов работ альбома РД)

Схема БД: добавлена миграция **`f7a8b9c0d1e2`** (таблица `album_work_items` —
позиции ведомости объёмов работ альбома). При `USE_ALEMBIC=1` применяется на
старте автоматически; после обновления проверьте `/api/health` (200, версия
**1.10.0**) и `alembic current` = **`f7a8b9c0d1e2`**. Service worker `veles-v18`
(сбросит кэш клиента; пользователь увидит новую страницу «Древо объекта»).

```bash
# из распакованного комплекта 1.10.0 (код + собранный frontend/dist)
sudo rsync -a --exclude='.env' --exclude='backend/data' --exclude='backend/.venv' \
  ./ /opt/veles/                                  # .env и данные БД не трогаем
sudo /opt/veles/backend/.venv/bin/pip install -r /opt/veles/backend/requirements.txt
sudo chown -R veles:veles /opt/veles
sudo systemctl restart veles                       # alembic применит f7a8b9c0d1e2 на старте
curl -s localhost:8000/api/health | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["version"],d["status"])'
sudo -u veles bash -c 'cd /opt/veles/backend && DATABASE_URL=$(grep ^DATABASE_URL /opt/veles/.env | cut -d= -f2-) .venv/bin/alembic current'
```

Страницы «Структура объекта» и «Место выполнения работ» объединены в
**«Древо объекта»** (`/structure`); старый маршрут `/work-places` — редирект.
Данные зон/секций/альбомов сохраняются; секции отображаются как уровень
дерева между зонами и альбомами-листиками (привязка `section.zone_id`).

Локальная модель (on-prem, docs/AI_ASSISTANT.md) — два контура на выбор:

```bash
# A) рекомендуется: отдельный systemd-юнит Ollama
curl -fsSL https://ollama.com/install.sh | sh     # ставит ollama.service
sudo -u ollama ollama pull qwen3:4b               # ≈2,5 ГБ
# в /opt/veles/.env: ASSISTANT_LLM=on

# B) системный автозапуск из веб-приложения (1.9.1): бэкенд сам поднимет
# `ollama serve` на старте, если API ещё не отвечает; внешний сервис не
# трогается, без бинаря приложение деградирует в 503 (LLM-часть скрыта).
# в /opt/veles/.env:
#   ASSISTANT_LLM=on
#   ASSISTANT_LLM_AUTOSTART=1
#   ASSISTANT_LLM_AUTOPULL=1   # первый старт: скачать модель фоново
#   # OLLAMA_BIN=/usr/local/bin/ollama — если бинарь вне PATH
sudo systemctl restart veles
# контроль: curl -s localhost:8000/healthz | jq .ollama   # status: started|already
```

Профиль памяти под 8 ГБ RAM задаётся автозапуском: `OLLAMA_NUM_PARALLEL=1`,
`OLLAMA_KEEP_ALIVE=5m` (модель выгружается в простое); swap 4 ГБ — страховка.

## 7. Резервное копирование

SQLite + файловое хранилище — всё состояние в `/opt/veles/backend/data`:

Готовые скрипты (поставляются с репозиторием, Задача 4 этапа 3):

```bash
bash scripts/backup_db.sh       # согласованная копия БД + ротация старше 30 дней
bash scripts/backup_minio.sh    # зеркальное копирование файлового хранилища
bash scripts/backup_cron.sh     # оба бэкапа одним вызовом (для cron)
bash scripts/restore_test.sh    # контроль: восстановление копии и сверка счётчиков
```

Cron (ежедневно в 03:30): `sudo crontab -e` →
`30 3 * * * cd /opt/veles && BACKUPS_DIR=/var/backups/veles bash scripts/backup_cron.sh`

Бэкапьте также `/opt/veles/.env` (SECRET_KEY — сессии пользователей).

## 8. Альтернатива: PostgreSQL

Для SQLite нагрузка офиса (~600 сотрудников, десятки одновременных пользователей)
не проблема. Если всё же нужен PostgreSQL:

```bash
sudo apt install -y postgresql
sudo -u postgres psql -c "CREATE USER veles PASSWORD 'veles-secret';" \
     -c "CREATE DATABASE veles OWNER veles;"
# в /opt/veles/.env:
# DATABASE_URL=postgresql+psycopg2://veles:veles-secret@127.0.0.1:5432/veles
sudo /opt/veles/backend/.venv/bin/pip install psycopg2-binary
sudo systemctl restart veles
```

В `deploy/veles.service` тогда можно поднять `--workers 4` (для SQLite — только 1).
Вариант «всё в контейнерах» (PostgreSQL + MinIO) — см. `docker-compose.yml`
и корневой `README.md`.

## 9. Диагностика

| Симптом | Причина / лечение |
|---|---|
| `502 Bad Gateway` | uvicorn не запущен: `journalctl -u veles -n 50`, `systemctl restart veles` |
| Пустая страница `/` | Не собран фронтенд или неверный `FRONTEND_DIST` в `.env` |
| Ошибка CORS в консоли | `CORS_ORIGINS` должен содержать ровно `https://app.anatolydolganov.ru` |
| certbot: «DNS problem» | A-запись домена не указывает на сервер / порт 80 закрыт |
| PWA не работает офлайн | Service Worker требует **HTTPS** — проверьте сертификат |
| Большие XLSX не импортируются | `client_max_body_size 25m` уже в конфиге nginx; проверьте, что сайт включён |
| Медленные ответы | `sudo journalctl -u veles -f` во время запроса; для PostgreSQL добавьте `--workers` |
| Рассылки/бэкапы не выполняются | `systemctl status veles-scheduler`; в `.env` API должен быть `RUN_SCHEDULER=0`, юнит сам ставит `RUN_SCHEDULER=1` |
| Вход отвечает `429` | Сработала защита от перебора: 10 неудач на учётку (или 100 на IP) за 15 мин. Ждите окно или `systemctl restart veles` (счётчики в памяти). Аудит: действие `login_rate_limited` в журнале |
| Пользователь «не может сохранить справочник», ошибка 409 «изменена другим пользователем» | Оптимистичная блокировка (version): запись правили параллельно. Обновите список и повторите правку |
| Нужно разобрать ошибку запроса в логах | Каждый ответ несёт `X-Request-ID`; при `LOG_JSON=1`: `journalctl -u veles \| jq 'select(.request_id=="…")'` |

Полезные команды:

```bash
systemctl status veles veles-scheduler   # состояние сервисов
journalctl -u veles -f                   # лог бэкенда в реальном времени
journalctl -u veles-scheduler -f         # лог планировщика
sudo nginx -t                            # проверка конфига nginx
sudo certbot renew --dry-run             # проверка автопродления сертификата
curl -s https://app.anatolydolganov.ru/api/health    # подробный JSON
curl -s https://app.anatolydolganov.ru/healthz       # alias (мониторинг/LB)
```


## 10. Версионирование API и CI/CD (этап C)

**`/api/v1`** — версионный алиас: те же маршруты и контракты, что и `/api`
(v0). Контур указывается ответным заголовком `X-API-Version: v0|v1`.
Существующие клиенты продолжают ходить в `/api`; новые интеграции
рекомендуется писать против `/api/v1` — при будущих изменениях контракта
старый контур останется нетронутым. OpenAPI/Swagger описывает только `/api`.

**Delta-синхронизация справочников**: `GET /api/refs/{resource}?since=<ISO-метка UTC>`
возвращает только записи, изменённые после метки, плюс `server_time` —
сохраните его и передавайте следующим запросом. Физически удалённые записи
в дельту не попадают — периодически сверяйтесь полным списком.

**CI/CD (GitHub Actions)**:
* `.github/workflows/ci.yml` — на каждый push/PR: полный прогон
  `scripts/run_tests.sh` на SQLite + сборка фронтенда; отдельная джоба —
  PostgreSQL 16 (сервис-контейнер): `alembic upgrade head` и контрольные
  наборы s01/s02/s13/s14 против API на PG.
* `.github/workflows/release.yml` — на push тега `v*`: production-сборка
  фронтенда и релизный комплект `velesstroy-release-<версия>.tar.gz`
  (+ sha256) артефактом. На сервере: распаковать и
  `sudo bash deploy/install-ubuntu.sh`.

**Стриминговые XLSX-экспорты**: выгрузки центра отчётов собираются в
write-only режиме openpyxl (константная память на строку) — большие отчёты
(десятки тысяч строк) не рискуют исчерпать 1 ГБ RAM сервера.
