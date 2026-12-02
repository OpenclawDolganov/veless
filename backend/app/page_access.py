"""Page catalog and the access boundary of the original application modules."""
from sqlalchemy import func, select, update
from fastapi import HTTPException

from .models import AccessRole, CustomPage, CustomPageVersion, User
from .page_mode_upgrade import normalize_page_modes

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


# The @ prefix cannot occur in a user-created slug. Layouts can therefore use
# the same draft and version storage without changing existing page URLs.
BUILTIN_LAYOUTS = {f"@{path[1:].replace('/', '-')}": path for path in BUILTIN_PAGES}
LAYOUT_SLUGS = {path: slug for slug, path in BUILTIN_LAYOUTS.items()}
MODULE_ROLES = {
    "/shop/my-day": ("foreman", "admin"),
    **dict.fromkeys(("/dashboard", "/progress", "/headcount", "/daily-headcount",
                     "/timesheet", "/concrete", "/rebar", "/reports-center", "/phase2"), OFFICE),
    "/refs": ("engineer", "admin"), "/import": ("engineer", "admin"),
    "/users": ("admin",), "/audit": ("admin",),
}


def can_open_module(code, path):
    return code in (*OFFICE, "foreman") and code in MODULE_ROLES.get(path, (*OFFICE, "foreman"))


def can_open_role_page(code, rules, key):
    if key == "/profile":
        return True
    mode = rules.get(key)
    if key.startswith("custom:"):
        return mode == "menu"
    return key in BUILTIN_PAGES and (mode == "menu" or (mode != "closed" and can_open_module(code, key)))


def builtin_block_allowed(kind, staffing):
    return not kind.startswith("staffing-") or staffing


def published_block_types(db, keys=None):
    query = select(CustomPage.slug, CustomPageVersion.content).join(
        CustomPageVersion, (CustomPageVersion.slug == CustomPage.slug)
        & (CustomPageVersion.number == CustomPage.published))
    if keys is not None:
        slugs = [key[7:] if key.startswith("custom:") else LAYOUT_SLUGS[key] for key in keys if key != "/profile"]
        if not slugs:
            return {}
        query = query.where(CustomPage.slug.in_(slugs))
    return {BUILTIN_LAYOUTS.get(slug, f"custom:{slug}"): sorted({b["type"] for b in content["blocks"]})
            for slug, content in db.execute(query)}


def can_start_on(code, rules, permissions, key, published):
    if not can_open_role_page(code, rules, key):
        return False
    if key == "/profile":
        return True
    kinds = published.get(key)
    staffing = STAFFING in permissions
    if key.startswith("custom:"):
        return bool(kinds) and (staffing or not any(kind.startswith("staffing-") for kind in kinds))
    return kinds is None or any(builtin_block_allowed(kind, staffing) for kind in kinds)


def role_base(code, role=None):
    if code in (*OFFICE, "foreman"):
        return code
    if role and not role.is_deleted:
        if role.base_role in (*OFFICE, "foreman"):
            return role.base_role
        if role.work_mode == "foreman":
            return "foreman"
    return None


def role_work_mode(code, role=None):
    return "foreman" if role_base(code, role) == "foreman" else "office"


def user_role_filter(roles):
    """Match identity codes and custom roles inheriting any selected base role."""
    codes = tuple(roles)
    custom = select(AccessRole.code).where(
        AccessRole.base_role.in_(codes), AccessRole.is_deleted.is_not(True))
    result = User.role.in_(codes) | User.role.in_(custom)
    if "foreman" in codes:
        legacy = select(AccessRole.code).where(
            AccessRole.base_role.is_(None), AccessRole.work_mode == "foreman",
            AccessRole.is_deleted.is_not(True), AccessRole.code.not_in(OFFICE))
        result = result | User.role.in_(legacy)
    return result


def foreman_role_filter():
    """Match built-in foremen and active custom roles in foreman mode."""
    return user_role_filter(("foreman",))


def landing_for(db, code, role):
    rules = normalize_page_modes(role.page_modes) if role else {}
    permissions = role.permissions if role else []
    preferred = "/daily-report" if role_work_mode(code, role) == "foreman" else "/dashboard"
    keys = [key for key in BUILTIN_PAGES.keys() | rules.keys() if can_open_role_page(code, rules, key)]
    published = published_block_types(db, keys)

    def available(key):
        return can_start_on(code, rules, permissions, key, published)

    if role and role.start_page and available(role.start_page):
        return f"/pages/{role.start_page[7:]}" if role.start_page.startswith("custom:") else role.start_page
    if available(preferred):
        return preferred
    if any(key.startswith("custom:") and available(key) for key in rules):
        return "/pages"
    return next((key for key in BUILTIN_PAGES if available(key)), "/profile")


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
        if role_base(actor.role, db.get(AccessRole, actor.role)) != "admin" or not actor.is_active:
            raise HTTPException(403, "Требуется роль администратора")


def ensure_admin_remains(db, user, *, role, active):
    if user.role == "admin" and user.is_active and (role != "admin" or not active):
        others = db.scalar(select(func.count()).select_from(User).where(
            User.role == "admin", User.is_active.is_(True), User.id != user.id))
        if not others:
            raise HTTPException(409, "Нельзя отключить или понизить последнего администратора")


def validate_role(db, code):
    role = db.get(AccessRole, code) if code is not None else None
    if role is None or role.is_deleted:
        raise HTTPException(422, "Неизвестная или удалённая роль")


def validate_schedule_roles(db, roles):
    # Preserve existing support for external role codes, while preventing
    # deleted identities from silently becoming recipients again.
    for code in roles:
        role = db.get(AccessRole, code)
        if role is not None and role.is_deleted:
            raise HTTPException(422, "Роль получателя удалена")
