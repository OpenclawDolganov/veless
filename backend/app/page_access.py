"""Access policy for configurable pages. Legacy modules keep their existing policy."""
from sqlalchemy import func, select, update
from fastapi import HTTPException

from .models import AccessRole, User

STAFFING = "staffing.summary"
PERMISSIONS = {STAFFING: "Сводная численность по сменам"}
OFFICE = ("admin", "engineer", "manager")
# Stable keys mirror SPA paths; the existing route guards remain the upper bound.
BUILTIN_PAGES = {
    "/daily-report": "Ежедневный отчёт", "/reports": "Отчёты прорабов",
    "/facts": "Факты", "/shop/my-day": "Цех: мой день", "/dashboard": "Дашборд",
    "/progress": "Прогресс", "/headcount": "Численность",
    "/daily-headcount": "Численность за сутки", "/timesheet": "Табель",
    "/structure": "Структура", "/concrete": "Бетон", "/rebar": "Арматура",
    "/reports-center": "Центр отчётов", "/refs": "Справочники", "/import": "Импорт",
    "/users": "Пользователи", "/audit": "Журнал аудита", "/phase2": "Этап 2",
}


def staff_grants(code):
    return [STAFFING] if code in OFFICE else []


def role_title(db, code, fallback):
    role = db.get(AccessRole, code)
    return role.title if role else fallback


def lock_access(db, actor=None):
    # One durable row serializes role updates, page publication and admin removals.
    db.execute(update(AccessRole).where(AccessRole.code == "admin")
               .values(revision=AccessRole.revision))
    if actor is not None:
        db.refresh(actor)
        if actor.role != "admin" or not actor.is_active:
            raise HTTPException(403, "Требуется роль администратора")


def ensure_admin_remains(db, user, *, role, active):
    if user.role == "admin" and user.is_active and (role != "admin" or not active):
        others = db.scalar(select(func.count()).select_from(User).where(
            User.role == "admin", User.is_active.is_(True), User.id != user.id))
        if not others:
            raise HTTPException(409, "Нельзя отключить или понизить последнего администратора")


def validate_role(db, code):
    if code is None or db.get(AccessRole, code) is None:
        raise HTTPException(422, "Неизвестная роль")
