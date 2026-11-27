# Диаграммы: ER и потоки

Исходники — Graphviz (`docs/diagrams/*.dot`), отрисовка — SVG (для просмотра
в браузере/документации) и PNG (для вставок). ER-диаграмма генерируется
из фактической схемы БД, поэтому не расходится с кодом.

## ER-диаграмма (44 таблицы, 103 внешних ключа)

![ER](diagrams/er.svg)

Кластеры: организации и персонал; структура объекта (сайты, проекты,
договоры, зоны, секции, альбомы РД, конструкции); нормативные справочники
(единицы, виды работ, материалы, техника, позиции арматуры); планы и факты
выполнения; ежедневный отчёт прораба (`shift_reports` и 6 дочерних таблиц);
подписи/аудит/уведомления; центр отчётов; Telegram-бот.
Стрелка «ворона лапа» (crow) — сторона «многие».

Ключевые связи цикла отчёта:
`shift_reports.foreman_id → users.id` (UNIQUE foreman+date+shift),
дочерние `shift_rollcall / shift_work_items / shift_material_items /
shift_machinery_items` → `shift_reports.id`, подпозиции
`shift_work_rebar_items → rebar_positions`, исполнители
`shift_work_workers → workers`, часы табеля хранятся в перекличке
и привязке часов к работам.

## Потоки: цикл отчёта, офлайн PWA, подписи

![Flows](diagrams/flows.svg)

* Прораб: вход сразу в «Ежедневный отчёт» → черновик → перекличка → работы →
  техника → материалы/табель → простая ЭП → отправка; день замораживается
  (правки → 409) до возврата офисом.
* Офис: проверка (отчёт уходит в численность/табель/центр отчётов/выгрузки)
  или возврат с причиной — черновик снова редактируется, заморозка снимается.
* Офлайн PWA: нет связи — факты/перекличка/табель пишутся в очередь
  IndexedDB; при появлении связи очередь уходит с дедупликацией
  по `client_uid`.
* Подписи: каждая ЭП даёт запись `signature_history` с `data_hash →
  chain_hash`; лента статусов `GET /api/reports/{id}/timeline` показывает
  события и целостность цепочки.

## Регенерация

```bash
# ER из живой схемы БД (после миграций):
backend/.venv/bin/python scripts/gen_er.py        # пересоздаёт docs/diagrams/er.dot
dot -Tsvg docs/diagrams/er.dot -o docs/diagrams/er.svg
dot -Tpng docs/diagrams/er.dot -o docs/diagrams/er.png
# Потоки правятся руками в flows.dot:
dot -Tsvg docs/diagrams/flows.dot -o docs/diagrams/flows.svg
dot -Tpng docs/diagrams/flows.dot -o docs/diagrams/flows.png
```
