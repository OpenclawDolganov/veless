<!-- coderabbit-ai-generated:v1 -->

# Проверка РД КЖ

В меню инженера и администратора откройте **Проверка РД**. Загрузите векторный PDF, выберите лист и таблицу. Строка ведёт к месту на чертеже. Сверьте значения, внесите правки и примите листы. У замечания есть ссылка на источник и поле для обоснования закрытия. Публикация доступна после принятия всех листов и закрытия ошибок.

Ревизии одного шифра можно сравнить по позициям. XLSX доступен во время проверки; выгрузка для заказа доступна после публикации и исключает неопределённые позиции, их дочерние детали и состав каркасов. Опубликованная версия хранится в каталоге РД. <!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:34d4532b74205bceeee3f1aeea77ad21dad686df506a8ba8a398b335019f171b -->

Для записи в общий план откройте [импорт РД в альбоме «Древа объекта»](RD_ALBUM_IMPORT.md).

<!-- /coderabbit-ai-generated:v1 -->

## Запуск

API только принимает и сохраняет PDF. Разбор и подготовку WebP выполняет отдельный процесс с одной активной задачей. Запустите обычный API и во втором терминале из `backend/` выполните:

```bash
RD_DATA_DIR=/path/to/rd .venv/bin/python -m app.rd.worker
```

Укажите тот же `RD_DATA_DIR` для API. Локальное значение по умолчанию — `backend/data/rd`. На VPS юниты используют `/opt/veles/data/rd`. Скрипт `deploy/install-ubuntu.sh` устанавливает `veles-rd-worker`; при обновлении проверьте `systemctl status veles-rd-worker` и примените обновлённый конфиг nginx. Для установки вручную:

```bash
sudo install -d -o veles -g veles -m 0750 /opt/veles/data/rd
sudo install -m 0644 deploy/veles.service deploy/veles-rd-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart veles
sudo systemctl enable --now veles-rd-worker
```

<!-- coderabbit-ai-generated:v1 -->

<!-- coderabbit-ai-generated-section:v1:4ff331c8fd8e2d0c9dcce8027ec10ece379e7d588aa62f395ccd1e7c78673461 -->

В каталоге хранятся отдельная SQLite БД с WAL, оригиналы PDF по SHA-256 и WebP. Файлы до 50 МиБ принимаются одним запросом, большие — порциями по 8 МиБ, до 512 МиБ всего. Сканированные файлы и OCR не поддерживаются. Предпросмотр строится с разрешением до 150 DPI с ограничением числа пикселей.

Резервная копия РД создаётся командой scripts/backup_db.sh вместе с копией основной базы. Архив backups/db/rd_<дата>.tar.gz содержит согласованный снимок SQLite и все PDF, указанные в нём; WebP можно восстановить из оригиналов. Скрипт сообщает об ошибке, если PDF отсутствует. Для восстановления остановите API и воркер, распакуйте архив в пустой каталог РД и восстановите основную базу из бэкапа того же запуска. В Docker Compose API и отдельный rd-worker используют том rddata; его также необходимо включить в резервное копирование.


<!-- /coderabbit-ai-generated:v1 -->

## Проверка

В `backend/` установите pytest в локальное окружение и выполните:

```bash
ENVIRONMENT=development .venv/bin/python -m pytest -q app/rd/tests
```

Golden-тесты используют векторный PDF из корня репозитория; тесты очереди запускают отдельный процесс воркера с временной SQLite базой.
