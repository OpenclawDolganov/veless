# -*- coding: utf-8 -*-
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

DARK   = RGBColor(0x1F, 0x3A, 0x5F)
ACCENT = RGBColor(0xE8, 0x7A, 0x1E)
GREEN  = RGBColor(0x2E, 0x7D, 0x32)
RED    = RGBColor(0xB3, 0x26, 0x1E)
GRAY   = RGBColor(0x55, 0x5F, 0x6D)
LIGHT  = RGBColor(0xF2, 0xF5, 0xF9)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)

prs = Presentation()
prs.slide_width  = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]
SW, SH = prs.slide_width, prs.slide_height


def add_slide(title=None, subtitle=None):
    s = prs.slides.add_slide(BLANK)
    if title:
        bar = s.shapes.add_shape(1, 0, 0, SW, Inches(0.95))
        bar.fill.solid(); bar.fill.fore_color.rgb = DARK; bar.line.fill.background()
        tf = bar.text_frame; tf.margin_left = Inches(0.4); tf.margin_top = Inches(0.12)
        p = tf.paragraphs[0]; r = p.add_run(); r.text = title
        r.font.size = Pt(28); r.font.bold = True; r.font.color.rgb = WHITE
        ln = s.shapes.add_shape(1, 0, Inches(0.95), SW, Inches(0.06))
        ln.fill.solid(); ln.fill.fore_color.rgb = ACCENT; ln.line.fill.background()
    if subtitle:
        tb = s.shapes.add_textbox(Inches(0.45), Inches(1.05), SW - Inches(0.9), Inches(0.5))
        p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = subtitle
        r.font.size = Pt(15); r.font.italic = True; r.font.color.rgb = GRAY
    return s


def bullets(slide, items, left=0.5, top=1.6, width=12.3, height=5.5, size=16):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame; tf.word_wrap = True
    first = True
    for it in items:
        lvl = 0
        if isinstance(it, tuple):
            it, lvl = it
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.level = lvl
        r = p.add_run(); r.text = ("\u2022 " if lvl == 0 else "\u2013 ") + it
        r.font.size = Pt(size if lvl == 0 else size - 2)
        r.font.color.rgb = DARK if lvl == 0 else GRAY
        p.space_after = Pt(6)
    return tb


def table(slide, rows, cols, data, left=0.4, top=1.5, width=12.5, col_widths=None,
          font=12, header_font=13, row_h=0.42):
    shp = slide.shapes.add_table(rows, cols, Inches(left), Inches(top),
                                 Inches(width), Inches(row_h * rows))
    t = shp.table
    if col_widths:
        total = sum(col_widths)
        for i, w in enumerate(col_widths):
            t.columns[i].width = Emu(int(Inches(width) * w / total))
    for ri, row in enumerate(data):
        t.rows[ri].height = Inches(row_h)
        for ci, val in enumerate(row):
            cell = t.cell(ri, ci)
            cell.margin_left = Inches(0.06); cell.margin_right = Inches(0.04)
            cell.margin_top = Inches(0.02); cell.margin_bottom = Inches(0.02)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame; tf.word_wrap = True
            p = tf.paragraphs[0]; r = p.add_run(); r.text = str(val)
            if ri == 0:
                cell.fill.solid(); cell.fill.fore_color.rgb = DARK
                r.font.color.rgb = WHITE; r.font.bold = True; r.font.size = Pt(header_font)
            else:
                cell.fill.solid()
                cell.fill.fore_color.rgb = LIGHT if ri % 2 else WHITE
                r.font.size = Pt(font); r.font.color.rgb = DARK
                v = str(val)
                if v.startswith("\u2705"):
                    r.font.color.rgb = GREEN
                elif v.startswith("\u274c"):
                    r.font.color.rgb = RED
                if ci == 0:
                    r.font.bold = True
    return shp


# ===== 1. Титульный =====
s = prs.slides.add_slide(BLANK)
bg = s.shapes.add_shape(1, 0, 0, SW, SH)
bg.fill.solid(); bg.fill.fore_color.rgb = DARK; bg.line.fill.background()
strip = s.shapes.add_shape(1, 0, Inches(4.9), SW, Inches(0.08))
strip.fill.solid(); strip.fill.fore_color.rgb = ACCENT; strip.line.fill.background()
tb = s.shapes.add_textbox(Inches(0.8), Inches(2.0), Inches(11.7), Inches(2.8))
tf = tb.text_frame; tf.word_wrap = True
p = tf.paragraphs[0]; r = p.add_run(); r.text = "ВелесстройМонтаж"
r.font.size = Pt(52); r.font.bold = True; r.font.color.rgb = WHITE
p = tf.add_paragraph(); r = p.add_run()
r.text = "Система учёта строительных работ — обзор возможностей по ролям"
r.font.size = Pt(24); r.font.color.rgb = RGBColor(0xCF, 0xDC, 0xEA)
p = tf.add_paragraph(); r = p.add_run()
r.text = "Объект: Аэровокзальный комплекс «Аэропорт Горно-Алтайск»"
r.font.size = Pt(18); r.font.italic = True; r.font.color.rgb = ACCENT
tb2 = s.shapes.add_textbox(Inches(0.8), Inches(6.6), Inches(11.7), Inches(0.5))
p = tb2.text_frame.paragraphs[0]; r = p.add_run()
r.text = "FastAPI + React PWA · RBAC на 4 роли · декабрь 2026"
r.font.size = Pt(14); r.font.color.rgb = RGBColor(0x9F, 0xB3, 0xC8)

# ===== 2. О системе =====
s = add_slide("О системе",
              "Веб-приложение для ежедневного учёта строительно-монтажных работ на объекте")
bullets(s, [
    "Ежедневный цикл прораба: перекличка бригады → работы / техника / табель → простая ЭП → отправка в офис",
    "Контроль офисом: проверка, подпись, возврат с причиной; заморозка дня (HTTP 409) после отправки",
    "Форма «Отчёт за смену» по эталону заказчика — выгрузка XLSX, печать A4, машино-часы, табель",
    "Учёт материалов: бетон (253 конструкции, 12 881 м³), арматура (2 018 позиций, журнал цеха, складской остаток)",
    "Центр отчётов: 17 отчётов-конструкторов, шаблоны, рассылки по расписанию, выгрузки XLSX / CSV / PDF",
    "PWA-офлайн на телефоне прораба: кэш справочников, очередь в IndexedDB, автоотправка при появлении связи",
    "i18n на 6 языках (ru, sr, kk, uz, tg, ky), виртуальный помощник и проактивные напоминания",
    "Технологии: FastAPI (156 маршрутов API), React SPA, PostgreSQL / SQLite, JWT, аудит всех действий",
])

# ===== 3. Роли =====
s = add_slide("Четыре роли доступа (RBAC)",
              "Роль задаётся при создании пользователя; права проверяются на каждом эндпоинте и дублируются guard'ами интерфейса")
table(s, 5, 3, [
    ["Роль", "Кто это", "Стартовая страница"],
    ["Прораб (foreman)", "Производители работ участков и мастер арматурного цеха (ПС-01, ПС-02, ЦЕХ-01)",
     "Сразу «Ежедневный отчёт» — без дашборда"],
    ["Инженер (engineer)", "Инженер ПТО / офис: приёмка отчётов, ведение справочников и импортов",
     "Дашборд объекта"],
    ["Руководитель (manager)", "Руководитель проекта: контроль хода работ и дисциплины отчётности",
     "Дашборд объекта"],
    ["Администратор (admin)", "Администрирование системы: пользователи, шаблоны рассылок, аудит",
     "Дашборд + раздел администрирования"],
], top=1.8, col_widths=[2.6, 6.2, 3.7], row_h=0.85, font=14, header_font=15)
tb = s.shapes.add_textbox(Inches(0.5), Inches(6.6), Inches(12.3), Inches(0.6))
p = tb.text_frame.paragraphs[0]; r = p.add_run()
r.text = ("Закреплённое ограничение заказчика: роль «Заказчик» в системе отсутствует; "
          "офис не правит чужие факты и отчёты.")
r.font.size = Pt(13); r.font.italic = True; r.font.color.rgb = ACCENT

# ===== 4. Прораб =====
s = add_slide("Прораб (foreman)",
              "Основной пользователь системы: формирует ежедневный отчёт с телефона, в том числе офлайн")
bullets(s, [
    "Перекличка бригады: подбор по ФИО, отметки «вышел / не вышел», дозаполнение за несколько подходов, быстрое добавление сотрудника прямо из подбора",
    "Работы смены: виды работ с арматурными подпозициями (шт → кг), привязка к секции, альбому РД и месту выполнения",
    "Техника: учёт машин с машино-часами и простоем; табель — привязка отработанных часов к конкретным работам",
    "Свод материалов за смену; погода и условия производства работ (автосохранение вкладки через 2 с)",
    "Простая электронная подпись (ФИО + время + аудит) и отправка отчёта офису; после отправки день заморожен до возврата",
    "Работа с возвратами: баннер с причиной, лента статусов и подписей с хеш-цепочкой, черновик ответа на возврат (LLM)",
    "Цех (для мастера ЦЕХ-01): экран «Цех: мой день» и журнал изготовления арматуры (свой день ±3 дня)",
    "PWA-офлайн: работа без связи, очередь фактов / переклички / табеля в IndexedDB с автоотправкой, баннер «Нет связи»",
    "Помощник прораба: чек-лист «что осталось сделать», предпроверка отчёта (табель ↔ явка, часы, простой), напоминания о дедлайне переклички",
], size=14)

# ===== 5. Инженер =====
s = add_slide("Инженер (engineer)",
              "Офисный контур: приёмка отчётов прорабов, нормативная база и аналитика объекта")
bullets(s, [
    "Проверка и возврат отчётов прорабов с указанием причины (без правки чужих данных — 403); офисная подпись — отдельным полем",
    "Дашборд объекта, прогресс работ, приоритизация очереди проверки отчётов",
    "Численность (/headcount): люди на работах за дату по секциям и альбомам, разрез по прорабам, предупреждение «перекличка не подана», печать",
    "Табель персонала (/timesheet): часы и дни по смене / неделе / месяцу / периоду, места работ, разбивка по дням, экспорт XLSX",
    "Журнал фактов выполнения (/facts) с фильтрами и выгрузкой; сменное задание инженера",
    "Бетон и арматура: своды по конструкциям и альбомам РД, журнал цеха, складской остаток; несоответствия цеха с запросом причины",
    "Справочники и планы: CRUD сотрудников, видов работ, секций, альбомов РД, дерева зон (оптимистичная блокировка по version)",
    "Импорт Excel: 13 ресурсов с авто-сопоставлением колонок по синонимам, предпросмотром дублей, режимами skip/update/delete",
    "Центр отчётов: запуск 17 отчётов-конструкторов, выгрузки XLSX / CSV / PDF с кириллицей",
    "Виртуальный помощник: брифинг «Эксперт очереди», вопросы к данным (LLM), черновики причин возврата и отклонения объёма",
], size=13)

# ===== 6. Руководитель =====
s = add_slide("Руководитель проекта (manager)",
              "Контроль хода работ и дисциплины отчётности без операционного редактирования")
bullets(s, [
    "Дашборд объекта: ключевые показатели и график «Отчётность прорабов по дням» (проверено / отправлено / возвращено / черновик / не подано)",
    "Прогресс работ, численность офиса и табель персонала — все аналитические экраны офисного контура",
    "Структура объекта, места работ, свод по бетону и арматуре, складские остатки",
    "Журнал фактов и отчётов прорабов: просмотр по всем участкам",
    "Проверка и возврат чужих отчётов (как инженер) — но без правки фактов и отчётов (403)",
    "Центр отчётов: конструкторы отчётов и выгрузки XLSX / CSV / PDF для совещаний",
    "Помощник руководителя: дайджесты состояния объекта, вопросы к данным (LLM) в обезличенном виде (ФИО → «сотрудник №N»)",
    "Нет доступа: справочники и импорт Excel, шаблоны и рассылки, пользователи, журнал аудита",
], size=15)

# ===== 7. Администратор =====
s = add_slide("Администратор (admin)",
              "Полный доступ ко всем модулям плюс administration и безопасность")
bullets(s, [
    "Все возможности инженера и руководителя, включая работу с ежедневными отчётами",
    "Пользователи: создание, отключение (без удаления), сброс пароля, назначение роли, авто-шифр прораба; принудительная смена пароля при первом входе",
    "Журнал аудита (/api/audit): вход/выход, все изменения отчётов, фактов, цеха, справочников и пользователей (entity + payload + IP + UA)",
    "Шаблоны отчётов и расписания рассылок (APScheduler), журнал доставок, алерты о недоставленных отчётах",
    "Гибкая настройка доступа: собственные страницы (page builder), режимы работы и стартовые страницы ролей",
    "Настройки помощника: режим LLM (off / stub / on), автозапуск Ollama-сайдкара, антишум напоминаний, метрики и ручной прогон",
    "Ограничения те же: используемые записи справочников не удаляются, а деактивируются (409); финансового контура в системе нет",
], size=14)

# ===== 8. Матрица прав =====
s = add_slide("Матрица прав (RBAC)", "Источник: docs/ARCHITECTURE.md — закреплена заказчиком")
data = [
    ["Возможность", "Прораб", "Инженер", "Руковод.", "Админ"],
    ["Ежедневный отчёт, перекличка, свои факты", "\u2705", "просмотр", "просмотр", "\u2705"],
    ["Вход сразу в «Ежедневный отчёт» (без дашборда)", "\u2705", "—", "—", "—"],
    ["Цех: мой день / журнал изготовления", "\u2705 свой ±3 дня", "\u2705", "просмотр", "\u2705"],
    ["Дашборд, прогресс, численность, журнал фактов", "\u274c 403", "\u2705", "\u2705", "\u2705"],
    ["Структура, бетон, арматура, места работ", "\u274c 403", "\u2705", "\u2705", "\u2705"],
    ["Проверка / возврат чужих отчётов (без правки)", "\u274c", "\u2705", "\u2705", "\u2705"],
    ["Правка чужих фактов и отчётов", "\u274c", "\u274c 403", "\u274c 403", "\u274c 403"],
    ["Справочники, планы, зоны, импорт Excel", "\u274c 403", "\u2705", "\u274c 403", "\u2705"],
    ["Центр отчётов (запуск, выгрузки)", "\u274c 403", "\u2705", "\u2705", "\u2705"],
    ["Шаблоны и расписания рассылок", "\u274c", "\u274c", "\u274c", "\u2705"],
    ["Пользователи и журнал аудита", "\u274c", "\u274c", "\u274c", "\u2705"],
]
table(s, len(data), 5, data, top=1.6, col_widths=[5.6, 1.9, 1.7, 1.7, 1.5],
      row_h=0.42, font=12, header_font=13)

# ===== 9. Сквозной процесс =====
s = add_slide("Суточный цикл: как взаимодействуют роли", "")
steps = [
    ("Утро смены", "Прораб", "Перекличка бригады: кто вышел, распределение по местам работ"),
    ("В течение смены", "Прораб / Мастер цеха", "Факты: работы, техника, табель, материалы; цех — изготовление арматуры"),
    ("Конец смены", "Прораб", "Чек-лист помощника, простая ЭП, отправка → день заморожен (409)"),
    ("Следующее утро", "Инженер", "Очередь проверки: сверка табеля и явки, часов, простоя; подпись или возврат с причиной"),
    ("При возврате", "Прораб", "Баннер с причиной, черновик ответа, дозаполнение и повторная отправка"),
    ("Ежедневно", "Руководитель", "Дашборд, дисциплина отчётности по участкам, дайджест помощника"),
    ("По расписанию", "Инженер / Админ", "Центр отчётов: выгрузки и рассылки XLSX / CSV / PDF заинтересованным"),
    ("Постоянно", "Админ", "Аудит всех действий, управление пользователями и страницами доступа"),
]
y = 1.35
for time, who, what in steps:
    b1 = s.shapes.add_shape(1, Inches(0.45), Inches(y), Inches(1.85), Inches(0.62))
    b1.fill.solid(); b1.fill.fore_color.rgb = DARK; b1.line.fill.background()
    tf = b1.text_frame; tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = time
    r.font.size = Pt(12); r.font.bold = True; r.font.color.rgb = WHITE
    b2 = s.shapes.add_shape(1, Inches(2.4), Inches(y), Inches(2.2), Inches(0.62))
    b2.fill.solid(); b2.fill.fore_color.rgb = ACCENT; b2.line.fill.background()
    tf = b2.text_frame; tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = who
    r.font.size = Pt(12); r.font.bold = True; r.font.color.rgb = WHITE
    b3 = s.shapes.add_textbox(Inches(4.8), Inches(y + 0.05), Inches(8.1), Inches(0.62))
    tf = b3.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]
    r = p.add_run(); r.text = what
    r.font.size = Pt(13); r.font.color.rgb = DARK
    y += 0.72

# ===== 10. Безопасность и ограничения =====
s = add_slide("Безопасность и закреплённые ограничения", "")
col1 = [
    "JWT (HS256), TTL 12 ч; bcrypt-совместимые хэши паролей; rate-limit логина (429 + Retry-After)",
    "Простая электронная подпись: ФИО + время + запись аудита (без криптографии — требование заказчика); хеш-цепочка подписей",
    "Полный аудит действий; security-заголовки, request_id в JSON-логах, телеметрия SPA",
    "Персональные данные: матрица обработки по 152-ФЗ (docs/PDN_MATRIX.md)",
    "Обезличивание ФИО при вопросах к данным через LLM",
]
col2 = [
    "Прораб работает без дашборда — вход сразу в «Ежедневный отчёт»",
    "Фотофиксация исключена из веб-интерфейса, API и отчётов",
    "Финансового контура нет (бюджеты, сметы, 1С); интеграции BIM / IoT / QR и нативные приложения вне объёма",
    "Роли «Заказчик» нет; офис только просматривает и возвращает отчёты, не правит их",
    "Используемые записи справочников не удаляются, а деактивируются (409 на delete)",
]
tb = s.shapes.add_textbox(Inches(0.5), Inches(1.25), Inches(6.0), Inches(0.4))
p = tb.text_frame.paragraphs[0]; r = p.add_run(); r.text = "Защита"
r.font.size = Pt(18); r.font.bold = True; r.font.color.rgb = ACCENT
bullets(s, col1, left=0.5, top=1.75, width=6.1, height=4.6, size=14)
tb = s.shapes.add_textbox(Inches(6.9), Inches(1.25), Inches(6.0), Inches(0.4))
p = tb.text_frame.paragraphs[0]; r = p.add_run()
r.text = "Ограничения объёма (по требованию заказчика)"
r.font.size = Pt(18); r.font.bold = True; r.font.color.rgb = ACCENT
bullets(s, col2, left=6.9, top=1.75, width=6.0, height=4.8, size=14)

# ===== 11. Итоги =====
s = add_slide("Итоги", "")
bullets(s, [
    "Система покрывает полный суточный цикл учёта СМР: от переклички бригады до сводной отчётности руководства",
    "Чёткое разграничение 4 ролей: прораб создаёт, инженер принимает, руководитель контролирует, админ обслуживает",
    "Работоспособность в поле: PWA-офлайн, интерфейс на 6 языках, мобильная форма прораба",
    "Прозрачность: аудит всех действий, хеш-цепочка подписей, лента статусов отчёта",
    "Развитие: виртуальный помощник — брифинг по ролям, вопросы к данным (LLM), черновики текстов, проактивные напоминания",
    "Зрелость продукта: 27 наборов тестов (2 669 проверок), E2E под 6 ролями, CI/CD, развёртывание на Ubuntu/VPS и в Docker",
], size=17, top=1.6)
tb = s.shapes.add_textbox(Inches(0.5), Inches(6.5), Inches(12.3), Inches(0.6))
p = tb.text_frame.paragraphs[0]; r = p.add_run()
r.text = ("Подробности: README.md · docs/DAILY_REPORT.md · docs/ARCHITECTURE.md (матрица прав) · "
          "демо-пользователи (пароль demo123) в README")
r.font.size = Pt(13); r.font.italic = True; r.font.color.rgb = GRAY

OUT = "/workspace/presentation/ВелесстройМонтаж_возможности_по_ролям.pptx"
prs.save(OUT)
print("OK:", OUT, "| slides:", len(prs.slides._sldIdLst))
