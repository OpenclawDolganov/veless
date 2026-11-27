# INFRA_CHANGES.md — инфраструктурные изменения (этап 3)

Реестр изменений по файлу-заданию `AI_AGENT_TASK.md`. Подробности и результаты тестов —
в `AI_AGENT_LOG.md` (корень репозитория).

| № | Задача | Статус | Новые файлы | Изменённые файлы | Новые переменные окружения |
|---|---|---|---|---|---|
| 1 | Миграции БД (Alembic) | ✅ готово | `backend/alembic.ini`, `backend/alembic/*` | `backend/requirements.txt`, `backend/app/config.py`, `backend/app/database.py`, `docker-compose.yml`, `.env.example` | `USE_ALEMBIC` |
| 2 | Очереди задач (Celery + Redis) | ✅ готово | `backend/app/celery_app.py`, `backend/app/tasks/*`, `backend/app/routers/tasks.py` | `requirements.txt`, `models.py` (+`background_tasks`), `main.py`, `services/scheduler.py`, `services/exports.py` (sanitize имени листа), `docker-compose.yml`, `.env.example`, `scripts/run_tests.sh`, `.gitignore` | `REDIS_URL`, `CELERY_TASK_ALWAYS_EAGER` | — | — | `REDIS_URL`, `CELERY_TASK_ALWAYS_EAGER` |
| 3 | Мониторинг и алерты | ✅ готово | `backend/app/routers/health.py`, `monitoring/prometheus.yml`, `monitoring/rules.yml`, `monitoring/grafana/dashboard.json`, `monitoring/grafana-prov/*`, `scripts/telegram_alert.py` | `main.py` (/metrics, Sentry), `config.py`, `docker-compose.yml` (redis/worker уже в З.2; + профиль monitoring), `.env.example`, `deploy/install-ubuntu.sh` | `SENTRY_DSN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `REDIS_ENABLED` | — | — | `SENTRY_DSN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |
| 4 | Автоматические бэкапы | ✅ готово | `scripts/backup_db.sh`, `scripts/backup_minio.sh`, `scripts/backup_cron.sh`, `scripts/restore_test.sh` | `.gitignore` (backups/ уже был в З.1) | `BACKUPS_DIR`, `BACKUP_RETENTION_DAYS`, `VELES_MC_ALIAS`, `VELES_BACKUP_LOG` | — | — | — |
| 5 | Фотофиксация через Telegram-бота | ✅ готово | `backend/app/telegram_bot.py`, `backend/app/services/photo_archive.py` | `models.py` (+`telegram_links`, `telegram_link_codes`, relationship `Photo.created_by`), `docker-compose.yml` (профиль bot), `requirements.txt` | `TELEGRAM_BOT_TOKEN` (уже в З.3) | — | — | `TELEGRAM_BOT_TOKEN` (совместно с З.3) |
| 6 | Усиление электронной подписи | ✅ готово | `backend/app/services/signature_provider.py`, `scripts/tests/s16_signature_provider.py` | `models.py` (+`signature_certificates`, `signature_history`), миграция `9f908c0250e0`, `config.py` (+`signature_provider`), `routers/reports.py` (sign/verify через провайдера + история), `.env.example` | `SIGNATURE_PROVIDER` |
| 7 | Нагрузочное тестирование | ✅ готово | `loadtest/locustfile.py`, `loadtest/run_loadtest.sh`, `loadtest/requirements.txt`, `loadtest/README.md`, `loadtest/reports/*_summary.md` | `.gitignore` (артефакты отчётов) | `LOADTEST_USERS`, `LOADTEST_SPAWN`, `LOADTEST_DURATION`, `VELES_LOAD_PORT`, `LOADTEST_FOREMEN`, `LOADTEST_OFFICE`, `LOADTEST_PASSWORD` |
| 8 | Тестирование на реальных устройствах | ✅ готово | `docs/REAL_DEVICE_TESTING.md`, `scripts/real_device_logs.sh` | `.gitignore` (+`device_reports/`) | `DEVICE_REPORTS_DIR`, `DEVICE_PKG` (скрипт логов) |

---

## Задача 8. Тестирование на реальных устройствах — готово

Документирующая задача: код приложения не менялся.

* `docs/REAL_DEVICE_TESTING.md` — план и чек-листы (49 пунктов A1–F8):
  установка PWA (standalone, иконки/shortcuts, обновление sw), офлайн
  (IndexedDB-очередь фактов/перекличек, автосинхронизация, дедупликация
  client_uid, остаточная логика фото — в вебе загрузки нет, только архивная
  справка), простой режим (нижняя навигация, читаемость, перчатки),
  производительность на 3G (холодный старт, скролл 600+ строк, клавиатура,
  батарея), локализация (6 языков ru/sr/kk/uz/tg/ky, `prorab2` = kk из сида),
  сквозные сценарии прораба (вход сразу в «Ежедневный отчёт», перекличка,
  дозаполнение за два подхода, подпись/отправка, возврат офисом, офлайн
  посередине сценария, авто-позиция цеха).
* Устройства (зафиксированы в документе): Samsung Galaxy A06 (Android 14,
  One UI Core), Xiaomi Redmi 13C (Android 13, MIUI/HyperOS), Tecno Spark Go
  2024 (Android 13 Go) — минимум одно Go-устройство как худший случай.
* Автоматизация (опциональный шаг задачи): `scripts/real_device_logs.sh`
  (adb-обёртка: запись logcat, скриншоты по пунктам чек-листа, bugreport;
  артефакты в `device_reports/`, каталог в .gitignore). В песочнице adb нет —
  скрипт проверен синтаксически и на ветке «adb не найден».
* Регресс до ручного прогона уже автоматизирован: e2e pwa-e2e и flows-e2e
  в `bash scripts/run_tests.sh`.


## Задача 7. Нагрузочное тестирование — готово

Locust-стенд одной командой: `bash loadtest/run_loadtest.sh` поднимает бэкенд на
отдельной нагрузочной БД `backend/data/load_veles.db` (порт 8002, демо-данные;
боевая БД не затрагивается), прогоняет сценарии и складывает CSV/HTML/сводки в
`loadtest/reports/`. Код возврата отражает достижение целей.

* Сценарии (`loadtest/locustfile.py`): логин (прораб/инженер/менеджер), главный
  экран прораба, подача переклички, создание факта, сохранение черновика, отправка
  отчёта (полный цикл), экспорт `shift.xlsx`, дашборд офиса, сводка отчётности,
  headcount, журнал, проверка отчёта офисом. Веса прорабы:офис = 7:3.
* Цели (зафиксированы в `loadtest/README.md`): 50–100 пользователей, p95 < 1 с,
  ошибок < 1%.
* Прогоны 29.10.2026 в среде разработки (2 vCPU/1 ГБ, генератор и сервер на одних
  ядрах, SQLite WAL, 1 процесс uvicorn): **50 пользователей — 1308 запросов,
  0 ошибок (0.00%)**, p95 14 с (среда); **100 пользователей — коллапс среды**
  (98 запросов, 2 ошибки: исчерпан пул соединений + connection reset).
* Узкие места (подробно в `loadtest/README.md`): пул SQLAlchemy QueuePool 5+10
  (→ 500 на пике; рекомендация — env-тюнинг pool_size/max_overflow), тяжёлый
  `GET /api/dashboard` (индексы/кэш/сводные таблицы через Celery), bcrypt-логин
  (несколько воркеров), SQLite (→ PostgreSQL при 50+ пользователях).
  Код приложения не менялся — задача документирующая; на целевом Ubuntu-ПК
  прогон необходимо повторить.


## Задача 6. Усиление электронной подписи — готово

Подготовка к переходу на УЭП (Госуслуги) / КЭП (КриптоПро) без изменения текущего
поведения: простая подпись (ФИО + роль + метка времени + аудит) сохранена как есть.

* **Модели** (`backend/app/models.py`): `SignatureCertificate` (user_id, kind
  simple|uep|kep, data JSON, valid_until, status active|revoked|expired) и
  `SignatureHistory` (entity/entity_id, user_id, kind foreman|office, provider,
  data_hash sha256(64), signature JSON, certificate_id, created_at).
  Миграция Alembic `9f908c0250e0_add_signature_certificates_and_history`
  (upgrade/downgrade проверены на чистой БД).
* **Провайдеры** (`backend/app/services/signature_provider.py`): базовый класс
  `SignatureProvider` (sign/verify), `SimpleSignatureProvider` (точное прежнее
  поведение `make_signature`), каркасы `GosuslugiSignatureProvider` (УЭП/ЕСИА) и
  `CryptoProSignatureProvider` (КЭП/CSP) — raise `NotImplementedError` с понятным
  сообщением; выбор через `get_provider()` по `settings.signature_provider`.
  Helpers: `data_hash(payload)` — sha256 каноничного JSON (ключи отсортированы),
  `record_signature(...)` — строка истории на каждую подпись.
* **Хуки** (`backend/app/routers/reports.py`): `POST /api/reports/{rid}/sign`
  (подпись прораба, kind=foreman) и `POST /api/reports/{rid}/verify` (подпись офиса,
  kind=office) подписывают через провайдера и пишут историю с хэшем среза данных
  (report_id, дата, смена, статус, подпись). Формат ответов API не изменился.
* **Конфигурация**: `SIGNATURE_PROVIDER=simple|gosuslugi|cryptopro` (`.env.example`,
  `config.py`; по умолчанию `simple`).

Проверено: набор `scripts/tests/s16_signature_provider.py` (35 проверок: схема,
провайдеры и переключение, хэш, история подписей прораба/офиса через API,
ORM-цикл сертификатов, upgrade/downgrade миграции);
полный прогон `bash scripts/run_tests.sh` — 17 наборов, 2162/2162, 0 ошибок.


## Задача 5. Фотофиксация через Telegram-бота — готово

Компромисс заказчика: фото **вне веб-приложения** (веб не изменился: нет маршрута
`/photos`, нет пункта меню, архивный API помечен `enabled_in_ui=False`), но юридическая
защита скрытых работ есть: бот принимает фото и пишет в существующую таблицу
`photos_archive` + хранилище (MinIO/filesystem).

* `backend/app/telegram_bot.py`: long-polling бот (python-telegram-bot); команды
  `/start`, `/link <код>` (одноразовый код выдаёт админ: `python -m app.telegram_bot
  issue-code <login>`, 10 мин), `/myfacts [дата]`, `/photo <fact_id>` + фото в сообщении;
  без `TELEGRAM_BOT_TOKEN` завершается с кодом 0 (compose-сервис не крутится впустую).
* Права на уровне бота: только свои факты (`foreman_id` факта или его отчёта) либо админ;
  чужой факт — отказ «403». Маппинг telegram_id→user: таблица `telegram_links`
  (+ `telegram_link_codes`), миграция `dd3a2b3de951`.
* `backend/app/services/photo_archive.py`: issue_link_code / link_telegram /
  user_by_telegram / can_attach / attach_photo (storage.put + строка photos_archive,
  `is_hidden_work` из факта, `archived=True`).
* compose: сервис `telegram-bot` под профилем `bot`
  (`docker compose --profile bot up -d telegram-bot`).
* Попутно вылечен латентный дефект архивного API: у `Photo` не было relationship
  `created_by` — `GET /api/photos` падал 500 при непустой таблице (ORM-правка,
  схема БД не менялась).

Проверено: набор `scripts/tests/s15_photo_bot.py` (22 проверки: привязка кодом,
повторный код отклонён, права свои/чужие/админ, файл в хранилище совпадает побайтово,
403-логика, enabled_in_ui=False, отсутствие фото в вебе, бот без токена → 0);
полный прогон — 16 наборов, 2127/2127, 0 ошибок.

---

## Задача 4. Автоматические бэкапы — готово

* `scripts/backup_db.sh`: PostgreSQL → `pg_dump | gzip` в `backups/db/veles_<ts>.sql.gz`;
  SQLite → WAL-чекпоинт + `sqlite3.backup()` (согласованная копия) в `veles_<ts>.sqlite.gz`;
  ротация файлов старше `BACKUP_RETENTION_DAYS` (30).
* `scripts/backup_minio.sh`: `STORAGE_BACKEND=minio` → `mc mirror` бакета в
  `backups/minio/<ts>/`; `filesystem` → `cp -a` каталога хранилища; ротация каталогов 30 дней.
* `scripts/backup_cron.sh`: обёртка для cron (журнал `backups/backup.log`);
  пример строки crontab (ежедневно 02:00) — в шапке скрипта и docs/DEPLOY.md.
* `scripts/restore_test.sh`: разворачивает свежий бэкап во временную БД и сверяет
  счётчики ключевых таблиц (users, workers, work_facts, shift_reports, rebar_positions)
  с боевой БД; код 1 при расхождении.
* `backups/` исключён из git (добавлено в Задаче 1).

Проверено на демо-базе (SQLite/filesystem): бэкап 304 КБ, восстановление подтверждено
(7/652/154/42/2018 записей совпадают), файлы и каталоги старше 30 дней удалены ротацией,
cron-обёртка пишет журнал. Полный прогон после задачи — без ошибок.

---

## Задача 3. Мониторинг и алерты — готово

* `GET /health` (новый, публичный для мониторинга): компоненты db (`SELECT 1`),
  storage (filesystem probe / MinIO `bucket_exists`), redis (ping; пропускается при
  `CELERY_TASK_ALWAYS_EAGER=1` или `REDIS_ENABLED=0`), disk (свободно > 0.5 ГБ);
  200 `{"status":"ok",…}` / **503 при сбое любого компонента**. Прежний `/api/health` не тронут.
* `GET /metrics` — Prometheus (prometheus-fastapi-instrumentator): RPS, latency-гистограммы,
  статусы; эндпоинт скрыт из OpenAPI.
* Sentry: `sentry-sdk[fastapi]`, инициализация **только при непустом `SENTRY_DSN`**.
* Docker-профиль `monitoring`: `docker compose --profile monitoring up -d prometheus grafana`
  (scrape app:8000/metrics, правила `monitoring/rules.yml`: ApiDown, HighLatency p95>2с,
  ErrorRate>5%; Grafana с предзаполненным datasource и дашбордом
  «veles — обзор API»: RPS, p95/p99, доля 5xx, up).
* `scripts/telegram_alert.py`: проверка `/health` (`--once` для cron или демон),
  сообщение в Telegram при сбое и при восстановлении, state-файл против спама;
  без токена — dry-run в лог. Переменные: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`,
  `VELES_BASE_URL`, `VELES_CHECK_INTERVAL`, `VELES_ALERT_STATE`.
* Ubuntu-установка (`deploy/install-ubuntu.sh`): в `.env` по умолчанию
  `CELERY_TASK_ALWAYS_EAGER=1`, `REDIS_ENABLED=0` (одиночный сервер без Redis),
  `/health` остаётся зелёным; для воркера — переключить флаги и поднять redis (docs/DEPLOY.md).

Проверено: набор `scripts/tests/s14_infra_monitoring.py` (21 проверка: 200/503-ветки,
формат метрик, условный Sentry, код возврата алерт-скрипта); полный прогон —
15 наборов, 2105/2105, 0 ошибок.

---

## Задача 2. Очереди задач (Celery + Redis) — готово

**Суть:** рассылка центра отчётов по расписанию и тяжёлые экспорты вынесены в Celery
(брокер/бэкенд — Redis, `REDIS_URL`). Режим `CELERY_TASK_ALWAYS_EAGER=1` выполняет задачи
синхронно (тесты/разработка без Redis; проставлен в `scripts/run_tests.sh`).

* `app/tasks/mailing.py` — задача `veles.mailing.run_schedule`: тот же
  `services.scheduler.run_schedule_once` (форматы, роли+адресаты, SMTP/уведомления,
  журнал доставок — поведение сохранено); тик планировщика диспетчеризует через Celery,
  при недоступном брокере — синхронный фолбэк.
* `app/tasks/exports.py` — задача `veles.exports.build`: report_center (xlsx/csv/pdf),
  shift.xlsx, разрезы склада; файл складывается в `backend/data/exports/{task_id}.ext`.
* Новый API (синхронные выгрузки НЕ тронуты): `POST /api/tasks/export`,
  `GET /api/tasks`, `GET /api/tasks/{id}` (queued/running/success/failure),
  `GET /api/tasks/{id}/download` (409 пока не готов); доступ — владелец или админ.
* Состояние задач — таблица `background_tasks` (миграция `0496446c97bb`), работает
  и в eager-режиме, и с воркером; в compose добавлены сервисы `redis` (том redisdata)
  и `worker` (`celery -A app.celery_app worker`).
* Попутно исправлен существующий дефект: `generic_table` падал на отчёте «План / факт»
  (символ `/` в имени листа openpyxl) — имя листа санитизируется, в т.ч. в синхронных
  выгрузках и рассылках.

Проверено: набор `scripts/tests/s13_infra_tasks.py` (23 проверки: статусы, скачивание,
403/404/409/422, журнал доставок, выполнение рассылки Celery-задачей);
полный прогон `bash scripts/run_tests.sh` — 14 наборов, 2084/2084, 0 ошибок.

---

## Задача 1. Миграции БД (Alembic) — готово

**Создано:** `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`,
`backend/alembic/versions/fa2cc70cfb5e_initial_schema.py` (полная стартовая схема).
**Изменено:** `backend/requirements.txt` (+alembic), `backend/app/config.py` (+`use_alembic`),
`backend/app/database.py` (`init_db` ветвится по флагу), `docker-compose.yml` (сервис `migrate`
+ `USE_ALEMBIC=1` у `app`), `.env.example` (+`USE_ALEMBIC`).

Поведение:
* `USE_ALEMBIC=0` (по умолчанию) — прежний режим `Base.metadata.create_all`;
* `USE_ALEMBIC=1` — при старте `alembic upgrade head`; в Docker-контуре миграции применяет
  отдельный сервис `migrate` до старта `app` (`service_completed_successfully`);
* URL БД для alembic: `ALEMBIC_DATABASE_URL` → `DATABASE_URL` → конфиг приложения;
  для SQLite включён `render_as_batch` (корректные ALTER при будущих миграциях).

Проверено: схема после `upgrade head` идентична авто-созданию (39 таблиц, 56 индексов,
97 FK, PK/UNIQUE/nullable/default — без расхождений, кроме служебной `alembic_version`);
цикл `upgrade → downgrade base → upgrade`; `python -m app.seed` поверх мигрированной базы
(652 сотрудника, 503 записи цеха, 141 конструкция); старт приложения с `USE_ALEMBIC=1`
на пустой БД (схема + сиды); `bash scripts/run_tests.sh` — 2057/0.

---

## Этап D — UX (изменения инфраструктуры)

* Фронтенд: production-сборка обновлена — `dist/assets/index-BiL_zy5w.js`
  (289 КБ gzip-эквивалент ~90 КБ), react-DKSkctfE.js 164 КБ, CSS 13,8 КБ;
  service worker поднят до `veles-v6` (прекэш app-shell обновляется у клиентов
  автоматически при следующей загрузке).
* Новых runtime-зависимостей нет: график — рукописный SVG, дельта-кэш —
  localStorage (+6 КБ кода в `data.js`).
* `e2e/stage-d.mjs` — новый смоук UI (14 проверок, 3 скриншота); запуск:
  `cd e2e && BASE=http://127.0.0.1:8000 node stage-d.mjs`. Требует того же
  chrome-headless-shell, что и `flows-e2e.mjs`.
* Заметка для разработчиков (не прод): в песочницах без `unzip`
  `npx puppeteer browsers install` падает с IncompleteInstallationError —
  архив chrome-headless-shell распаковывается вручную (python zipfile) в
  `<home>/.cache/puppeteer/chrome-headless-shell/linux-<версия>/` + маркер
  `INSTALLATION_COMPLETE`; нужны системные библиотеки (libglib2.0-0, libnss3,
  libgbm1 и др.) и fonts-noto-color-emoji для корректных скриншотов.
  На прод-сервере Ubuntu эти пакеты ставятся скриптом `deploy/install-ubuntu.sh`.
* БД: новых миграций не требуется (timeline собирается из audit_log +
  signature_history, таблица не добавляется).

---

## Ребрендинг UI (фирменный логотип)

* Новые статические ассеты: `frontend/public/logo.svg`, `logo-mark.svg`;
  перегенерированы `icons/icon-192.png`, `icons/icon-512.png` (знак логотипа,
  белая подложка, safe-zone для maskable). Добавлены в прекэш sw (veles-v7).
* `manifest.webmanifest`: `theme_color #01509d`, `background_color #ffffff`;
  `index.html`: meta theme-color #01509d, favicon `logo-mark.svg`
  (png оставлен alternate для старых браузеров).
* Палитра SPA: brand #01509d / accent #ef7b00 (светлая тема: белый сайдбар,
  синяя навигация, оранжевый активный; тёмная: синий градиент сайдбара).
  Production-сборка обновлена: `index-aztb-cho.js`, CSS 13,95 КБ.
* nginx-конфиг не менялся (статика отдаётся бэкендом/nginx как прежде).

---

## Виртуальный помощник — этап 1 (1.6.0)

* Новая таблица `assistant_events` (миграция Alembic `c4a7e1d90b31`,
  down_revision `52eb7dff8db6`): user_id, scenario, item_key, target,
  accepted, created_at. Применяется на старте при `USE_ALEMBIC=1`.
* Новый роутер `backend/app/routers/assistant.py` (префикс
  `/api/assistant`: briefing, feedback), подключён в `main.py`.
  Существующие маршруты не изменены (backward compatible).
* Frontend: `components/AssistantCard.jsx` (рендерится в Layout над
  Outlet), `?tab=` в DailyReport; service worker `veles-v13`,
  production-сборка `index-Cle0gt0E.js`. Redis/Celery/nginx не затронуты.
* Эксплуатационная особенность: бэкенд фиксирует наличие
  `frontend/dist` на старте — после пересборки фронтенда процесс нужно
  перезапускать (иначе раздаётся заглушка «Фронтенд не собран»).
* Тесты: набор `s21_assistant` (50 проверок, прямой доступ к тестовой БД
  для контроля assistant_events/audit_log); `e2e/stage-d.mjs` — 8 проверок
  помощника (брифинг API, карточка «Помощник · Сменщик», пункт сверки,
  отзыв → feedback 200, исчезновение пункта после проставления часов,
  скриншот `stage-d-assistant.png`). Итог: 22 набора / 2484 проверки.

---

## Вопросы к данным (этап 1-LLM, 1.7.0)

* Новая таблица `assistant_chats` (миграция Alembic `d5e8f2a61b7c`,
  down_revision `c4a7e1d90b31`): user_id, role, question, answer,
  context_digest, model, ok, created_at. Head цепи — `d5e8f2a61b7c`.
* Новый модуль `backend/app/assistant_llm.py`: build_context (агрегаты
  недели/очереди/топ работ/арматура в scope роли), шлюз anonymize
  (ФИО сотрудников и пользователей → нумерованные плейсхолдеры),
  stub_answer, ollama_chat (Ollama /api/chat, stream=false,
  options: temperature 0.3, num_ctx 4096, num_predict 400).
* Новые настройки (env): ASSISTANT_LLM=off|stub|on (по умолчанию off),
  ASSISTANT_LLM_URL (http://127.0.0.1:11434), ASSISTANT_LLM_MODEL
  (qwen3:4b), ASSISTANT_LLM_TIMEOUT (30 с). Роутер читает их на запрос —
  режим переключается без пересборки.
* Эндпоинты: POST /api/assistant/ask (403 для ролей вне engineer/manager,
  503 llm_off / llm_unavailable), GET /api/assistant/chat; брифинг дополнен
  полем ask_available (additive). Аудит: assistant_ask + assistant_events
  (kind=ask, provider=ollama|stub).
* Frontend: панель «Вопросы к данным» в AssistantCard; sw veles-v14,
  dist index-Bxk_q0NI.js.
* Внедрение модели на проде: sidecar Ollama (systemd) на том же ПК,
  `ollama pull qwen3:4b`, ASSISTANT_LLM=on в /opt/veles/.env; при нехватке
  RAM — qwen3:1.7b или отдельный мини-ПК (профиль в docs/AI_ASSISTANT.md).
* Эксплуатационное предупреждение: на хостах с ~1 ГБ RAM полный прогон
  тестов и dev-сервер конкурируют за память (OOM/MemoryError у эфемерных
  серверов s22 в прошлом); набор s22 переведён на in-process TestClient
  (ноль дополнительных процессов), а на время полного прогона dev-сервер
  рекомендуется останавливать.

---

## Черновики текстов (этап 2, 1.8.0)

* Новый модуль `backend/app/assistant_drafts.py`: draft_deviation (факты
  дня: погода из BAD_WEATHER, простой техники machinery_items.hours_idle,
  неполная явка переклички), draft_return_reason (обязательные этапы
  rollcall/works/timesheet + замечания report_remarks), draft_reply_return
  (цитата причины возврата + состояние замечаний).
* Эндпоинт `POST /api/assistant/draft` (роутер assistant): гейты ролей
  (deviation/reply_return — foreman/admin; return_reason — офис+admin),
  гейты статусов (return_reason только submitted, reply_return только
  returned → 409), scope отчёта через ensure_report_access; при
  ASSISTANT_LLM=on — полировка текста assistant_llm.polish (provider=ollama),
  при недоступности модели — базовый текст (provider=rules).
* Аудит: действие assistant_draft + assistant_events (kind=draft,
  item_key=draft.<вид>); новых таблиц и миграций не требуется.
* Frontend: кнопки «✨ Черновик» в WorkItemModal (DailyReport), модалке
  возврата (ReportDetail), баннере возврата (DailyReport, принятие —
  PATCH /api/reports/{id} note); sw veles-v15, dist index-DeoW-vOi.js.
* Тесты: s23_assistant_drafts (30 проверок), stage-d +2 UI-проверки;
  итог 24 набора / 2547 проверок / 0 ошибок.

---

## Проактивные напоминания (этап 3, 1.9.0)

* Новый модуль `backend/app/assistant_reminders.py`: collect(db, user) —
  поводы по данным в scope пользователя (returned, rollcall_late,
  rollcall_deadline, yesterday_draft, shop_mismatch, queue_stale,
  week_digest, delivery_failure); dispatch(db) — прогон по активным
  пользователям, каналы web (notifications.notify kind=assistant_reminder)
  и telegram (бот sendMessage по telegram_links.telegram_id; без токена/
  связки — статус skipped/error, не ошибка прогона).
* Дедупликация: уникальный индекс (user_id, kind, occasion_key, channel) —
  повторный прогон не шлёт то же самое; суточный лимит на пользователя
  ASSISTANT_REMINDER_DAILY_CAP (5), глобальный флаг ASSISTANT_REMINDERS_ON,
  персональный opt-out users.assistant_reminders (колонка, server_default=1).
* Таблица `assistant_reminders` + колонка opt-out: миграция `e6f9a3b72c8d`
  (предыдущая голова `d5e8f2a61b7c`). Модель AssistantReminder в models.py.
* Планировщик: `_assistant_tick` в services/scheduler.py, интервал 30 минут
  (job id assistant_reminders), только при RUN_SCHEDULER=1 и
  settings.assistant_reminders_on.
* Эндпоинты (роутер assistant): GET /api/assistant/reminders (свой журнал),
  POST /api/assistant/reminders/{id}/ack (только своё, иначе 404),
  GET|POST /api/assistant/prefs (opt-out; вход принимает
  assistant_reminders или enabled; аудит assistant_prefs),
  POST /api/assistant/reminders/run (админ; аудит assistant_reminders_run),
  GET /api/assistant/reminders/stats?days (админ: sent/acked/by_kind/
  by_channel/drafts_open_now). Обратная совместимость API сохранена.
* Frontend: карточка «Проактивные напоминания помощника» в Profile.jsx
  (переключатель opt-out, оптимистичный с откатом); sw veles-v16,
  dist index-B9XnkNUu.js.
* Тесты: s24_assistant_reminders (34 проверки, in-process TestClient —
  без дополнительных серверов, память хоста), stage-d +6 API-проверок;
  итог 25 наборов / 2581 проверок / 0 ошибок.

---

## Системный автозапуск Ollama (1.9.1)

* Новый модуль `backend/app/ollama_autostart.py`: ensure_ollama() при старте
  приложения (lifespan в main.py, фоновый поток — не задерживает readiness)
  поднимает `ollama serve` дочерним процессом, если API на ASSISTANT_LLM_URL
  не отвечает; внешняя Ollama (systemd/docker) → статус already, не трогается.
  OLLAMA_HOST выводится из ASSISTANT_LLM_URL; env-профиль под 8 ГБ RAM:
  OLLAMA_NUM_PARALLEL=1, OLLAMA_KEEP_ALIVE=5m (setdefault — внешние значения
  приоритетны). Готовность — опрос GET /api/version до OLLAMA_AUTOSTART_WAIT с.
* Статусы: already | started | no_binary | failed; исключений не бросает —
  мягкая деградация (LLM-часть помощника отдаёт 503 llm_unavailable).
  stop_ollama() на shutdown гасит только дочерний процесс, который подняли мы.
* ASSISTANT_LLM_AUTOPULL=1 — фоновый `ollama pull ASSISTANT_LLM_MODEL`, если
  модели нет в /api/tags (поток daemon, старт не блокирует).
* Новые настройки (config.py + .env.example): ASSISTANT_LLM_AUTOSTART (0),
  OLLAMA_BIN (ollama), OLLAMA_AUTOSTART_WAIT (15), ASSISTANT_LLM_AUTOPULL (0).
* /healthz: additive-поле `ollama` (состояние автозапуска) только при
  включённом флаге; на status ok/degraded не влияет.
* Тесты: s25_ollama_autostart (23 проверки) — бинарь имитируется исполняемым
  python-скриптом (serve = HTTP /api/version + /api/tags), реальный Ollama
  не требуется; итог 26 наборов / 2604 проверки / 0 ошибок.

---

## Исправление деплой-контура (1.9.2)

* `deploy/install-ubuntu.sh`: генерация самоподписанной TLS-заглушки до
  `nginx -t` (иначе установка обрывалась на set -e, оставляя root-владельцев
  .env/data и упавший veles.service); `chown veles:veles` на .env при
  создании; `mkdir -p /var/www/html` (ACME webroot); подсказки по Cloudflare
  в ветке неудачи certbot.
* `deploy/nginx-veles.conf`: `ssl_certificate`/`ssl_certificate_key` →
  /etc/nginx/ssl/veles-selfsigned.pem (certbot --nginx заменяет на
  Let's Encrypt автоматически).
* Документация: FIRST_DEPLOY (Cloudflare-процедура выпуска, неполадки nginx,
  проверки health через GET), DEPLOY (ручная установка с заглушкой).
* Причина — боевое развёртывание 01.11.2026: детали в AI_AGENT_LOG.md.

---

## Паспорт площадки + фикс зависимости packaging (1.9.3)

* `backend/app/routers/structure.py`: `PATCH /api/sites/{id}` — частичное
  обновление паспорта площадки, только администратор (`require_roles(ADMIN)`),
  аудит-действие `site_update` со снимком «до/после» (даты приводятся к ISO
  перед записью в JSON-колонку `detail`). Чтение `/api/sites` сохранено
  без изменений (обратная совместимость).
* `backend/app/schemas.py`: `SiteUpdateIn` — все поля опциональны
  (`exclude_unset`), даты `date`.
* Фронтенд `pages/Structure.jsx`: у админа в карточке «Площадка» кнопка
  «Править паспорт» → модалка `SiteForm`; service worker `veles-v17`,
  бандл `index-C-PGPy8p.js`.
* `backend/requirements.txt`: явная зависимость **`packaging>=21.0`** —
  требуется kombu (redis-транспорт celery). На свежепересобранном venv её
  не оказалось → `POST /api/tasks/export` падал с
  `ModuleNotFoundError: No module named 'packaging'` (набор s13_infra_tasks).
  celery/redis не запинены, поэтому transitive-зависимость зафиксирована явно.
* Итог: **26 наборов / 2624 проверки / 0 ошибок** (s03_structure 100 → 120).

---

## «Древо объекта» и ведомость объёмов работ (1.10.0)

* Новая таблица **`album_work_items`** (миграция `f7a8b9c0d1e2`, down
  `e6f9a3b72c8d`): позиция ведомости объёмов работ альбома РД
  (album_id, work_type_id, unit_id, planned_volume, note, sort_order,
  is_active), уникальность (album_id, work_type_id). Факт не хранится —
  агрегируется из `work_facts`.
* `routers/work_places.py`: `GET /api/object-tree` (зоны → секции → альбомы),
  `GET /api/work-places/albums/{id}` (детали + ВОР), CRUD ВОР
  (`POST /api/work-places/albums/{id}/boq`, `PATCH|DELETE
  /api/work-places/album-work-items/{id}`); RBAC — правка только
  EDIT_REF_ROLES, чтение всем; аудит album_boq_*; каскад удаления ВОР
  при удалении альбома. Существующие `/api/zones`, `/api/sections`,
  `/api/work-places` сохранены (обратная совместимость).
* Фронтенд: единая страница `pages/Structure.jsx` («Древо объекта»);
  `/work-places` → редирект; WorkPlaces.jsx выведен из роутинга (файл оставлен).
* Демо-сид: `section.zone_id` привязаны к блокам; зон 14 → 7 (убраны дубли
  участков-зон); демо-позиции ВОР у 3 альбомов.
* Итог: **27 наборов / 2669 проверок / 0 ошибок**. Версия 1.10.0, sw veles-v18.

## Удаление демо-данных из БД и сида (к релизу, версия не менялась)

* **Сид** (`backend/app/seed.py`, `seed_all`): `load_concrete`, `load_rebar`
  (альбомы РД + позиции арматуры) и `load_shop` (цех) переведены под флаг
  `DEMO_DATA` (ранее вызывались безусловно). При `DEMO_DATA=0` демо-контент
  не создаётся; структура, справочники, рабочие и пользователи — всегда.
  Поведение при `DEMO_DATA=1` не изменилось (тесты проходят: 2669/0).
* **Скрипт очистки** `scripts/cleanup_demo_data.py` (stdlib): разовое удаление
  демо-данных из уже наполненной БД (прод). DRY-RUN по умолчанию, `--apply`
  с бэкапом и транзакцией. Удаляет drawing_albums, album_work_items,
  rebar_positions, shop_records, concrete_structures, work_facts, work_plans,
  shift_reports и все дочерние (fact_*, shift_*); зануляет ссылки в
  photos_archive. Порядок удаления — от детей к родителям, FK-целостность
  сохраняется. Структура/справочники/пользователи/рабочие не затрагиваются.
* **`.env.example`**: уточнён комментарий `DEMO_DATA` (теперь управляет и
  демо-контентом, не только операционными данными).
* Релиз не собирался — по отдельной команде пользователя.
