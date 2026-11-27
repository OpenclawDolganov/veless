# Первое развёртывание «ВелесстройМонтаж» на сервере — пошагово

Целевая схема (Ubuntu Server 22.04/24.04, обычный ПК):

```
Интернет ──► nginx (80→443, TLS Let's Encrypt, gzip) ──► uvicorn 127.0.0.1:8000
                                                         ├─ /api/...  (FastAPI)
                                                         └─ /, /assets (SPA+PWA из frontend/dist)
                                                         БД: SQLite-файл /opt/veles/backend/data/veles.db
```

Итог: сайт работает по **https://app.anatolydolganov.ru**, сервисы `veles`
(API) и `veles-scheduler` (рассылки, напоминания, ночной бэкап) управляются
systemd и стартуют автоматически после перезагрузки.

---

## Шаг 0. Подготовка (до копирования)

1. **Сервер**: Ubuntu Server 22.04/24.04 LTS, от 2 ГБ ОЗУ, от 10 ГБ диска,
   белый IP (или проброс портов **80 и 443** с роутера на эту машину).
2. **DNS**: A-запись `app.anatolydolganov.ru` → белый IP сервера.
   Проверка с любого компьютера:
   ```bash
   dig +short app.anatolydolganov.ru        # или: nslookup app.anatolydolganov.ru
   ```
   Должен напечататься IP сервера. Без A-записи certbot не выпустит
   сертификат (установка пройдёт, TLS добавите позже — см. шаг 8).
3. **Узнать внешний IP сервера** (свериться с DNS), на сервере:
   ```bash
   curl -4 ifconfig.me
   ```
4. На своём компьютере нужен архив комплекта:
   `release/velesstroy-release-1.10.0.tar.gz` + файл контрольной суммы
   `release/velesstroy-release-1.10.0.tar.gz.sha256`.

---

## Шаг 1. Скопировать архив на сервер по SSH (со своего компьютера)

Обычный случай (пользователь `user`, адрес сервера `SERVER_IP`):

```bash
scp release/velesstroy-release-1.10.0.tar.gz \
    release/velesstroy-release-1.10.0.tar.gz.sha256 \
    user@SERVER_IP:~/
```

Если SSH на нестандартном порту (например 2222):

```bash
scp -P 2222 release/velesstroy-release-1.10.0.tar.gz \
            release/velesstroy-release-1.10.0.tar.gz.sha256 \
            user@SERVER_IP:~/
```

Запросят пароль пользователя сервера. На Windows 10/11 `scp` есть
в PowerShell/CMD из коробки; альтернативы — WinSCP или FileZilla (протокол
SFTP, тот же логин/пароль, файлы положить в домашний каталог).

---

## Шаг 2. Войти на сервер и проверить целостность

```bash
ssh user@SERVER_IP                 # тот же пользователь/пароль
sha256sum -c velesstroy-release-1.10.0.tar.gz.sha256
```

Ожидаем строку `velesstroy-release-1.10.0.tar.gz: OK`. Если `FAILED` — файл
повреждён при копировании, повторите шаг 1.

Распаковка:

```bash
tar xzf velesstroy-release-1.10.0.tar.gz
cd velesstroy
```

---

## Шаг 3. Установка одной командой

```bash
sudo bash deploy/install-ubuntu.sh
```

Если e-mail для Let's Encrypt другой:

```bash
sudo EMAIL=ivanov@anatolydolganov.ru bash deploy/install-ubuntu.sh
```

(домен другой — `sudo DOMAIN=app.anatolydolganov.ru EMAIL=… bash deploy/install-ubuntu.sh`)

Что скрипт сделает сам (вмешательство не нужно, ~3–7 минут):
1. поставит пакеты: python3, python3-venv, pip, nginx, certbot, rsync, openssl;
2. создаст системного пользователя `veles` и каталог `/opt/veles`;
3. скопирует код в `/opt/veles` (БД и `.env` не трогает);
4. создаст `/opt/veles/.env` со **случайным SECRET_KEY** и прод-настройками
   (`DEMO_DATA=0`, `DEMO_USERS=0`, `USE_ALEMBIC=1`, `RUN_SCHEDULER=0` …);
5. развернёт `/opt/veles/backend/.venv` и установит зависимости Python;
6. фронтенд собирать **не будет** — в комплекте готовый `frontend/dist`
   (Node.js ставится только если dist отсутствует);
7. зарегистрирует systemd-юниты `veles` и `veles-scheduler`, включит
   автозапуск;
8. настроит сайт nginx для домена (HTTP→HTTPS после сертификата);
9. если ufw активен — откроет порты nginx и SSH;
10. выпустит сертификат Let's Encrypt и включит редирект на HTTPS
    (при ошибке certbot установка продолжится — повторите выпуск позже,
    шаг 8);
11. применит миграции БД при первом старте (`alembic upgrade head`)
    и создаст администратора `admin` со случайным паролем.

В конце скрипт напечатает сводку и путь к файлу с временным паролем админа.

---

## Шаг 4. Проверки после установки

```bash
systemctl status veles veles-scheduler --no-pager   # оба: active (running)
journalctl -u veles -n 30 --no-pager                 # лог старта, миграций
curl -s http://127.0.0.1:8000/api/health | head -c 200; echo   # JSON: status ok + version
curl -s -o /dev/null -w '%{http_code}\n' https://app.anatolydolganov.ru/api/health   # 200 снаружи
```

Текущая ревизия схемы БД (ожидаем `f7a8b9c0d1e2 (head)`):

```bash
cd /opt/veles/backend && sudo -u veles \
  ALEMBIC_DATABASE_URL="$(grep ^DATABASE_URL /opt/veles/.env | cut -d= -f2-)" \
  .venv/bin/alembic current
```

Версия приложения 1.9.2 видна в ответе `/api/health` (поле `version`).

---

## Шаг 5. Первый вход и смена пароля администратора

1. Посмотреть временный пароль:
   ```bash
   sudo cat /opt/veles/backend/data/initial_admin_password.txt
   ```
2. Открыть в браузере **https://app.anatolydolganov.ru**, войти:
   логин `admin`, пароль из файла.
3. Система **обязательно** потребует сменить пароль (модальное окно) —
   задайте свой стойкий пароль.
4. Уничтожить файл с временным паролем:
   ```bash
   sudo shred -u /opt/veles/backend/data/initial_admin_password.txt
   ```

Демо-учёток в проде нет (`DEMO_USERS=0`) — дальше создаёте пользователей сами.

---

## Шаг 6. Первичное наполнение (под админом в веб-интерфейсе)

1. **«Пользователи»**: создать учётки прорабов (роль «прораб», код вида
   `ПС-01` — используется в шапках отчётов), инженера ПТО, руководителя;
   каждому при первом входе придётся сменить пароль.
2. **«Импорт»**: загрузить XLSX персонала и справочников. Файлы-первоисточники
   лежат на сервере в `/opt/veles/backend/imports/` (staff_workers.xlsx,
   rebar_svod.xlsx, concrete_svod.xlsx); можно загрузить свои с компьютера
   через страницу импорта (авто-сопоставление колонок, предпросмотр дублей,
   режимы skip/update/delete).
3. **«Древо объекта»**: проверить зоны/секции/альбомы РД (листики древа) после импорта.
4. Назначить прорабам участки и выдать ссылку на сайт; вход с телефона
   работает как PWA (можно «Установить как приложение»).

---

## Шаг 7. Резервное копирование

Ежедневный cron в 02:00 (БД + файловое хранилище, журнал в backups/):

```bash
sudo crontab -e
# добавить строку:
0 2 * * * /opt/veles/scripts/backup_cron.sh >> /opt/veles/backups/cron.log 2>&1
```

Копии уходят в `/opt/veles/backups/`. Держите копию вне сервера, например
раз в неделю со своего компьютера:

```bash
ssh user@SERVER_IP 'sudo tar czf - -C /opt/veles backups' > veles-backups-$(date +%F).tar.gz
```

Восстановление и проверка бэкапов — `scripts/restore_test.sh`,
инструкции в `docs/DEPLOY.md` («Резервное копирование»).

---

## Шаг 8. Если сертификат не выпустился сразу (не было DNS)

До выпуска Let's Encrypt сайт работает с **самоподписанным** сертификатом
(его генерирует установщик в `/etc/nginx/ssl/veles-selfsigned.pem`) —
браузер покажет предупреждение, это временно и не мешает функциональности.

После настройки A-записи:

```bash
sudo certbot --nginx -d app.anatolydolganov.ru
sudo systemctl reload nginx
```

**Домен за Cloudflare** («оранжевое облако»): на время выпуска переключите
A-запись `app` в режим **DNS only** (серое облако), подождите 1–2 минуты,
выпустите сертификат, затем верните проксирование и установите
**SSL/TLS mode: Full (strict)**. Без этого certbot может не пройти проверку
(мешают редиректы/кэш Cloudflare).

Автопродление certbot зарегистрирует сам (таймер `certbot.timer`).

---

## Шаг 8а. ИИ-помощник: локальная модель (опционально)

LLM-часть помощника («вопросы к данным», полировка черновиков) работает
только on-prem — внешний интернет-API не используется. На том же ПК
поднимается Ollama с моделью `qwen3:4b` (≈2,5 ГБ RAM; профиль рассчитан
на CPU без GPU и 8 ГБ ОЗУ). Два варианта (подробности — `docs/DEPLOY.md`,
«Обновление до 1.9.x»):

```bash
# установка Ollama (ставит systemd-юнит ollama.service) и модели:
curl -fsSL https://ollama.com/install.sh | sh
sudo -u ollama ollama pull qwen3:4b
```

Затем в `/opt/veles/.env`:

```bash
ASSISTANT_LLM=on
# вариант A (рекомендуется): Ollama — отдельный systemd-юнит (уже стоит) —
#   больше ничего не нужно;
# вариант B: автозапуск сайдкара самим веб-приложением при старте:
#   ASSISTANT_LLM_AUTOSTART=1
#   ASSISTANT_LLM_AUTOPULL=1   # первый старт: скачать модель фоново
sudo systemctl restart veles veles-scheduler
curl -s http://127.0.0.1:8000/healthz | grep -o '"ollama":[^}]*}'  # при варианте B
```

Без модели приложение полностью работоспособно: «вопросы к данным» скрыты,
черновики строятся детерминированным слоем (принцип offline-degrades).

---

## Шаг 9. Повседневная эксплуатация и обновления

* Логи: `journalctl -u veles -f` (JSON со сквозным request_id).
* Мониторинг: `GET /api/healthz` (лёгкий эндпоинт для внешних_checks).
* Проактивные напоминания помощника (этап 3) живут в юните `veles-scheduler`
  (тик каждые 30 минут): `systemctl status veles-scheduler`; глобальный
  выключатель — `ASSISTANT_REMINDERS_ON` в `.env`, у каждого пользователя
  есть персональный opt-out в профиле.
* Обновление версии: скопировать новый комплект (шаг 1), распаковать в любую
  папку и запустить установщик оттуда — он обновит код/конфиги, не тронув
  `.env` и БД, и перезапустит сервисы:
  ```bash
  tar xzf velesstroy-release-<версия>.tar.gz && cd velesstroy
  sudo bash deploy/install-ubuntu.sh
  ```
  Миграции применятся автоматически; PWA-клиенты обновят кэш сами (sw v16).
* Изменение `.env`: после правки `sudo systemctl restart veles veles-scheduler`.

---

## Мини-таблица неполадок

| Симптом | Что делать |
|---|---|
| `curl https://…` не отвечает снаружи | проверьте порты 80/443 на роутере/файрволе: `sudo ufw status`, `systemctl status nginx` |
| nginx не стартует: `no "ssl_certificate" is defined` | не сгенерирована заглушка: переустановите комплект ≥1.9.2 (`sudo bash deploy/install-ubuntu.sh` — генерирует заглушку сам) или сгенерируйте вручную: `sudo openssl req -x509 -nodes -newkey rsa:2048 -days 365 -keyout /etc/nginx/ssl/veles-selfsigned.pem -out /etc/nginx/ssl/veles-selfsigned.pem -subj "/CN=домен"` |
| 502 Bad Gateway | uvicorn не встал: `journalctl -u veles -n 50`, `systemctl restart veles` |
| certbot: ошибка домена | DNS A-запись ещё не разошлась: `dig +short app.anatolydolganov.ru`, повторите выпуск (шаг 8); за Cloudflare — временно «DNS only» |
| сайт открыт по HTTP, не редиректит | `sudo certbot --nginx -d app.anatolydolganov.ru --redirect` |
| рассылки/бэкапы не идут | `systemctl status veles-scheduler`; в `.env` API держите `RUN_SCHEDULER=0` |

Полные справки: `docs/DEPLOY.md` (устройство, ручная установка, troubleshooting),
`INSTALL.md` (быстрый старт и состав комплекта), `docs/ARCHITECTURE.md`.
