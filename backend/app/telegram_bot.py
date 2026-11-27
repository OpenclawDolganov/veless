"""Telegram-бот фотофиксации скрытых работ (вне веб-приложения).

Запуск: `python -m app.telegram_bot` (нужен TELEGRAM_BOT_TOKEN; без токена —
печатает подсказку и завершается с кодом 0, чтобы compose-сервис не крутился впустую).

Команды:
  /start            — справка;
  /link <код>       — привязка telegram_id к пользователю системы
                      (код выдаёт администратор: `python -m app.telegram_bot issue-code <login>`);
  /myfacts [дата]   — список своих фактов за день (id для привязки);
  /photo <fact_id>  — привязать фото из этого же сообщения (или следующим
                      сообщением с подписью «/photo <id>») к факту.

Права: только свои факты (foreman_id факта/отчёта = пользователь) или администратор;
чужие факты — отказ («403-логика на уровне бота»). Фото пишется в хранилище
(MinIO/filesystem) и в таблицу `photos_archive`; веб-интерфейс не меняется.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import date as _date
from datetime import datetime

from sqlalchemy import select

from .config import settings
from .database import SessionLocal
from .models import User, WorkFact
from .services import photo_archive as pa

HELP = ("Фотофиксация скрытых работ (служебный архив, вне веб-интерфейса).\n"
        "/link <код> — привязать телеграм к учётной записи (код у администратора);\n"
        "/myfacts [ГГГГ-ММ-ДД] — мои факты за день;\n"
        "/photo <id_факта> + фото в том же сообщении — сохранить фото к факту.")


def _reply_text(msg, text):
    return msg.reply_text(text)


async def _on_start(update, context):
    with SessionLocal() as db:
        user = pa.user_by_telegram(db, update.effective_user.id)
    if user is None:
        await _reply_text(update.message, "Доступ не настроен: попросите администратора "
                                          "выдать код и выполните /link <код>.\n" + HELP)
    else:
        await _reply_text(update.message, f"Здравствуйте, {user.full_name}!\n" + HELP)


async def _on_link(update, context):
    code = (context.args or [""])[0].strip()
    if not code:
        await _reply_text(update.message, "Формат: /link <код>")
        return
    with SessionLocal() as db:
        try:
            user = pa.link_telegram(db, code, update.effective_user.id)
            await _reply_text(update.message, f"Привязано: {user.full_name} ({user.username})")
        except PermissionError as e:
            await _reply_text(update.message, f"Отказ: {e}")


async def _on_myfacts(update, context):
    arg = (context.args or [""])[0].strip()
    try:
        day = _date.fromisoformat(arg) if arg else _date.today()
    except ValueError:
        await _reply_text(update.message, "Формат даты: ГГГГ-ММ-ДД")
        return
    with SessionLocal() as db:
        user = pa.user_by_telegram(db, update.effective_user.id)
        if user is None:
            await _reply_text(update.message, "Сначала выполните /link <код>")
            return
        facts = db.scalars(select(WorkFact).where(
            WorkFact.foreman_id == user.id, WorkFact.fact_date == day
        ).order_by(WorkFact.id)).all()
        lines = [f"#{f.id} · {f.work_type.name if f.work_type else ''} · "
                 f"{f.volume} · {'скрытые' if f.is_hidden else 'обычные'}" for f in facts]
    await _reply_text(update.message, "\n".join(lines) if lines
                      else f"За {day} своих фактов нет")


async def _on_photo(update, context):
    msg = update.message
    with SessionLocal() as db:
        user = pa.user_by_telegram(db, update.effective_user.id)
        if user is None:
            await _reply_text(msg, "Сначала выполните /link <код>")
            return
        caption = (msg.caption or msg.text or "").strip()
        fid = None
        for part in caption.split():
            if part.isdigit():
                fid = int(part)
                break
        if fid is None:
            await _reply_text(msg, "Формат: /photo <id_факта> + фото в том же сообщении")
            return
        fact = db.get(WorkFact, fid)
        if fact is None:
            await _reply_text(msg, f"Факт #{fid} не найден")
            return
        if not pa.can_attach(db, user, fact):
            await _reply_text(msg, f"Отказ (403): факт #{fid} не ваш")
            return
        photo = msg.photo[-1] if msg.photo else None
        if photo is None:
            await _reply_text(msg, "Приложите фото к сообщению с /photo <id>")
            return
        file = await photo.get_file()
        blob = await file.download_as_bytearray()
        row = pa.attach_photo(db, user, fact, bytes(blob),
                              filename=f"tg_{photo.file_unique_id}.jpg",
                              caption=caption or None)
    await _reply_text(msg, f"Фото сохранено: факт №{row.fact_id}, "
                           f"дата {fact.fact_date:%d.%m.%Y}, архив #{row.id}")


def main() -> int:
    argv = sys.argv[1:]
    if argv and argv[0] == "issue-code":
        login = argv[1] if len(argv) > 1 else ""
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == login))
            if user is None:
                print(f"пользователь {login!r} не найден")
                return 1
            code = pa.issue_link_code(db, user)
            print(f"код привязки для {user.username} (10 минут): {code}")
        return 0
    if not settings.telegram_bot_token:
        print("TELEGRAM_BOT_TOKEN не задан — бот не запускается "
              "(веб-приложение фотофиксацию не использует).")
        return 0
    from telegram.ext import Application, CommandHandler, MessageHandler, filters

    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler("start", _on_start))
    app.add_handler(CommandHandler("link", _on_link))
    app.add_handler(CommandHandler("myfacts", _on_myfacts))
    app.add_handler(CommandHandler("photo", _on_photo))
    app.add_handler(MessageHandler(filters.PHOTO | filters.TEXT, _on_photo))
    print("бот фотофиксации запущен (long polling)")
    app.run_polling(drop_pending_updates=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
