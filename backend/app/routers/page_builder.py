"""Manage page drafts, publications and role rules; serve approved page blocks."""
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .users import AdminDep
from ..audit import write_audit
from ..config import settings
from ..database import get_db
from ..models import AccessRole, CustomPage, CustomPageVersion, ReportSchedule, ShiftReport, ShiftRollcall, User
from ..page_mode_upgrade import normalize_page_modes
from ..page_access import (
    BUILTIN_LAYOUTS, BUILTIN_PAGES, PERMISSIONS, STAFFING, builtin_block_allowed,
    can_open_module, can_open_role_page, can_start_on, landing_for, lock_access, published_block_types, role_base, role_work_mode,
)
from ..security import ROLES, current_user, custom_role_access


def no_cache(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(tags=["page-builder"], dependencies=[Depends(no_cache)])
Db = Annotated[Session, Depends(get_db)]
Viewer = Annotated[User, Depends(current_user)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,47}$")]
ManagedSlug = Annotated[str, StringConstraints(pattern=r"^@?[a-z][a-z0-9-]{1,47}$")]
RoleCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9-]{1,15}$")]


class RoleSettings(BaseModel):
    title: Title
    permissions: list[Literal["staffing.summary"]] = Field(default_factory=list, max_length=1)
    page_modes: dict[str, Literal["closed", "link", "menu"]] = Field(default_factory=dict)
    work_mode: Literal["foreman", "office"] = "office"
    base_role: Literal["foreman", "engineer", "manager", "admin"] | None = None
    start_page: Annotated[str, StringConstraints(max_length=55)] | None = None


class RoleCreate(RoleSettings):
    code: RoleCode

    @field_validator("code")
    @classmethod
    def canonical_code(cls, value: str) -> str:
        return value.lower()


class RoleEdit(RoleSettings):
    revision: int = Field(ge=1)


class BlockBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title


class TextBlock(BlockBase):
    type: Literal["text"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class LinkBlock(BlockBase):
    type: Literal["link"]
    target: str


class StaffingBlock(BlockBase):
    type: Literal["staffing-kpi", "staffing-table"]


class KpiBlock(BlockBase):
    type: Literal["staffing-metric"]
    metric: Literal["day_people", "night_people", "total_people", "total_submitted"]


class ModuleBlock(BlockBase):
    type: Literal["native-screen"]


Block = Annotated[TextBlock | LinkBlock | StaffingBlock | KpiBlock | ModuleBlock,
                  Field(discriminator="type")]


class PageContent(BaseModel):
    title: Title
    blocks: list[Block] = Field(max_length=20)


class PageCreate(PageContent):
    slug: Slug


class PageEdit(PageContent):
    revision: int = Field(ge=0)


class PageAction(BaseModel):
    revision: int = Field(ge=1)
    version: int | None = Field(default=None, ge=1)


def get_page(db, slug):
    row = db.get(CustomPage, slug)
    if row is None:
        raise HTTPException(404, "Страница не найдена")
    return row


def check_revision(row, revision):
    if row.revision != revision:
        raise HTTPException(409, "Настройки изменились. Обновите страницу и повторите действие")


def role_settings(db, payload, code, current=None, existing=None):
    data = payload.model_dump(include={"title", "permissions", "page_modes"})
    if "base_role" in payload.model_fields_set:
        if code in ROLES and payload.base_role != code:
            raise HTTPException(422, "Базовую роль встроенной роли изменить нельзя")
        if code not in ROLES:
            data["base_role"] = payload.base_role
            if payload.base_role:
                data["work_mode"] = "foreman" if payload.base_role == "foreman" else "office"
    if "work_mode" in payload.model_fields_set and "base_role" not in payload.model_fields_set:
        if code in ROLES and payload.work_mode != role_work_mode(code):
            raise HTTPException(422, "Рабочий режим встроенной роли изменить нельзя")
        if code not in ROLES:
            data["work_mode"] = payload.work_mode
            if existing and existing.base_role and payload.work_mode != role_work_mode(code, existing):
                data["base_role"] = "foreman" if payload.work_mode == "foreman" else None
    # Accept old clients' link mode as an open page; no link-only access exists.
    data["page_modes"] = normalize_page_modes(data["page_modes"])
    keys = data["page_modes"].keys()
    custom = {key[7:] for key in keys if key.startswith("custom:") and not key[7:].startswith("@")}
    found = set(db.scalars(select(CustomPage.slug).where(CustomPage.slug.in_(custom)))) if custom else set()
    if keys - (BUILTIN_PAGES.keys() | {f"custom:{slug}" for slug in found}):
        raise HTTPException(422, "Неизвестная страница")
    if "start_page" in payload.model_fields_set:
        start = payload.start_page
        if start is not None and (
            not can_open_role_page(code, data["page_modes"], start)
            or (start != current and not can_start_on(
                code, data["page_modes"], data["permissions"], start, published_block_types(db, [start])))
        ):
            raise HTTPException(422, "Выберите доступную стартовую страницу с видимым содержимым")
        data["start_page"] = start
    elif current and not can_open_role_page(code, data["page_modes"], current):
        data["start_page"] = None
    return data


def role_dict(row):
    return {"code": row.code, "title": row.title, "permissions": row.permissions,
            "page_modes": normalize_page_modes(row.page_modes), "start_page": row.start_page,
            "revision": row.revision, "builtin": row.code in ROLES, "work_mode": role_work_mode(row.code, row),
            "base_role": role_base(row.code, row)}


@router.get("/admin/access/roles")
def list_roles(db: Db, admin: AdminDep):
    counts = dict(db.execute(select(User.role, func.count()).group_by(User.role)).all())
    return {
        "roles": [{**role_dict(row), "users": counts.get(row.code, 0)}
                  for row in db.scalars(select(AccessRole).where(AccessRole.is_deleted.is_not(True)).order_by(AccessRole.title))],
        "permissions": PERMISSIONS,
        "published_blocks": published_block_types(db),
        "pages": {
            **BUILTIN_PAGES,
            **{f"custom:{row.slug}": row.draft["title"] for row in db.scalars(
                select(CustomPage).where(~CustomPage.slug.startswith("@")))},
        },
    }


@router.post("/admin/access/roles", status_code=201)
def create_role(payload: RoleCreate, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    if db.get(AccessRole, payload.code):
        raise HTTPException(409, "Код роли уже используется")
    row = AccessRole(code=payload.code, **role_settings(db, payload, payload.code))
    db.add(row)
    db.flush()
    write_audit(db, action="access_role_create", user=admin, request=request, entity="access_role",
                entity_id=row.code, detail={"new": role_dict(row)}, commit=False)
    db.commit()
    return role_dict(row)


@router.put("/admin/access/roles/{code}")
def edit_role(code: str, payload: RoleEdit, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    row = db.get(AccessRole, code)
    if row is None or row.is_deleted:
        raise HTTPException(404, "Роль не найдена")
    check_revision(row, payload.revision)
    old = role_dict(row)
    for attr, value in role_settings(db, payload, code, row.start_page, row).items():
        setattr(row, attr, value)
    row.revision += 1
    write_audit(db, action="access_role_update", user=admin, request=request, entity="access_role",
                entity_id=row.code, detail={"old": old, "new": role_dict(row)}, commit=False)
    db.commit()
    return role_dict(row)


@router.delete("/admin/access/roles/{code}")
def delete_role(code: str, revision: int, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    role = db.get(AccessRole, code)
    if role is None or role.is_deleted:
        raise HTTPException(404, "Роль не найдена")
    check_revision(role, revision)
    if code == "admin":
        raise HTTPException(409, "Системную роль администратора удалить нельзя")
    users = db.scalar(select(func.count()).select_from(User).where(User.role == code)) or 0
    if users:
        raise HTTPException(409, f"Роль назначена пользователям ({users}). Сначала переназначьте всех, включая отключённых.")
    schedules = sum(code in (roles or []) for roles in db.scalars(select(ReportSchedule.roles)))
    if schedules:
        raise HTTPException(409, f"Роль указана в расписаниях рассылок ({schedules}). Сначала измените получателей.")
    old = role_dict(role)
    role.is_deleted = True
    role.revision += 1
    write_audit(db, action="access_role_delete", user=admin, request=request, entity="access_role",
                entity_id=code, detail={"old": old}, commit=False)
    db.commit()
    return {"ok": True}


def page_content(payload, *, builtin=False):
    module_count = sum(isinstance(block, ModuleBlock) for block in payload.blocks)
    if module_count > int(builtin):
        raise HTTPException(422, "Штатный экран можно добавить один раз только на его страницу")
    for block in payload.blocks:
        if isinstance(block, LinkBlock) and block.target not in BUILTIN_PAGES:
            raise HTTPException(422, "Ссылка должна вести на штатный экран")
    return payload.model_dump(include={"title", "blocks"})


def draft_dict(row):
    return {"slug": row.slug, "draft": row.draft, "revision": row.revision,
            "published": row.published, "path": BUILTIN_LAYOUTS.get(row.slug)}


@router.get("/admin/pages")
def admin_pages(db: Db, admin: AdminDep):
    rows = {row.slug: row for row in db.scalars(select(CustomPage).order_by(CustomPage.slug))}
    builtins = []
    for slug, path in BUILTIN_LAYOUTS.items():
        if row := rows.pop(slug, None):
            builtins.append(draft_dict(row))
        else:
            builtins.append({"slug": slug, "path": path, "revision": 0, "published": None,
                             "draft": {"title": BUILTIN_PAGES[path], "blocks": [
                                 {"type": "native-screen", "title": "Штатный экран"},
                             ]}})
    return {"pages": [draft_dict(row) for row in rows.values()], "builtins": builtins,
            "links": BUILTIN_PAGES}


@router.get("/admin/pages/{slug}/history")
def history(slug: ManagedSlug, db: Db, admin: AdminDep):
    get_page(db, slug)
    rows = db.scalars(select(CustomPageVersion).where(CustomPageVersion.slug == slug)
                      .order_by(CustomPageVersion.number.desc()).limit(50))
    return [{"number": row.number, "content": row.content, "author_id": row.author_id,
             "created_at": row.created_at} for row in rows]


@router.post("/admin/pages", status_code=201)
def create_page(payload: PageCreate, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    if db.get(CustomPage, payload.slug):
        raise HTTPException(409, "Адрес страницы уже используется")
    row = CustomPage(slug=payload.slug, draft=page_content(payload))
    db.add(row)
    write_audit(db, action="page_create", user=admin, request=request, entity="custom_page",
                entity_id=row.slug, commit=False)
    db.commit()
    return draft_dict(row)


@router.put("/admin/pages/{slug}")
def edit_page(slug: ManagedSlug, payload: PageEdit, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    builtin = slug in BUILTIN_LAYOUTS
    content = page_content(payload, builtin=builtin)
    row = db.get(CustomPage, slug)
    if row is None:
        if not builtin:
            raise HTTPException(404, "Страница не найдена")
        if payload.revision != 0:
            raise HTTPException(409, "Настройки изменились. Обновите страницу и повторите действие")
        row = CustomPage(slug=slug, draft=content, revision=1)
        db.add(row)
    else:
        check_revision(row, payload.revision)
        row.draft = content
        row.revision += 1
    write_audit(db, action="page_draft_update", user=admin, request=request, entity="custom_page",
                entity_id=slug, detail={"revision": row.revision}, commit=False)
    db.commit()
    return draft_dict(row)


@router.post("/admin/pages/{slug}/publication")
def publish_page(slug: ManagedSlug, payload: PageAction, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    row = get_page(db, slug)
    check_revision(row, payload.revision)
    source = None
    if payload.version is not None:
        source = db.get(CustomPageVersion, (slug, payload.version))
        if source is None:
            raise HTTPException(404, "Версия не найдена")
    content = page_content(PageContent.model_validate(source.content if source else row.draft),
                           builtin=slug in BUILTIN_LAYOUTS)
    if not content["blocks"]:
        raise HTTPException(422, "Добавьте хотя бы один блок")
    row.revision += 1
    row.published = row.revision
    db.add(CustomPageVersion(slug=slug, number=row.published, content=content, author_id=admin.id))
    write_audit(db, action="page_restore" if source else "page_publish", user=admin, request=request,
                entity="custom_page", entity_id=slug,
                detail={"version": row.published, "restored_from": payload.version}, commit=False)
    db.commit()
    return draft_dict(row)


@router.delete("/admin/pages/{slug}/publication")
def unpublish_page(slug: ManagedSlug, revision: int, db: Db, admin: AdminDep, request: Request):
    lock_access(db, admin)
    row = get_page(db, slug)
    check_revision(row, revision)
    old = row.published
    row.published = None
    row.revision += 1
    write_audit(db, action="page_unpublish", user=admin, request=request, entity="custom_page",
                entity_id=slug, detail={"version": old}, commit=False)
    db.commit()
    return draft_dict(row)


def published_page(db, role, slug):
    if role is None or normalize_page_modes(role.page_modes).get(f"custom:{slug}") != "menu":
        return None
    page = db.get(CustomPage, slug)
    if page is None or page.published is None:
        return None
    version = db.get(CustomPageVersion, (slug, page.published))
    if version and any(b["type"].startswith("staffing-") for b in version.content["blocks"]):
        if STAFFING not in role.permissions:
            return None
    return version


@router.get("/access/context")
@custom_role_access
def context(db: Db, user: Viewer):
    role = db.get(AccessRole, user.role)
    rules = normalize_page_modes(role.page_modes) if role else {}
    pages = []
    for key, mode in rules.items():
        if key.startswith("custom:") and mode == "menu":
            slug = key[7:]
            if version := published_page(db, role, slug):
                pages.append({"slug": slug, "title": version.content["title"]})
    layouts = {BUILTIN_LAYOUTS[slug]: number for slug, number in db.execute(
        select(CustomPage.slug, CustomPage.published).where(
            CustomPage.slug.in_(BUILTIN_LAYOUTS), CustomPage.published.is_not(None)))
        if rules.get(BUILTIN_LAYOUTS[slug]) != "closed" and (
            can_open_module(user.role, BUILTIN_LAYOUTS[slug])
            or rules.get(BUILTIN_LAYOUTS[slug]) == "menu")}
    return {"builtin": user.role in ROLES, "page_modes": {key: rules[key] for key in BUILTIN_PAGES if key in rules},
            "base_role": role_base(user.role, role), "work_mode": role_work_mode(user.role, role), "landing": landing_for(db, user.role, role), "layouts": layouts, "labels": {
                key: title for key, title in BUILTIN_PAGES.items() if can_open_role_page(user.role, rules, key)
            },
            "pages": sorted(pages, key=lambda item: item["title"])}


def staffing_summary(db, day):
    if day == date.min:
        raise HTTPException(422, "Для выбранной даты нет предыдущего дня")
    night = day - timedelta(days=1)
    rows = db.execute(
        select(ShiftReport.shift, func.count(func.distinct(ShiftReport.id)), func.count(ShiftRollcall.id))
        .outerjoin(ShiftRollcall, and_(ShiftRollcall.report_id == ShiftReport.id,
                                     ShiftRollcall.present.is_(True)))
        .where(ShiftReport.rollcall_at.is_not(None),
               or_(and_(ShiftReport.report_date == day, ShiftReport.shift == "day"),
                   and_(ShiftReport.report_date == night, ShiftReport.shift == "night")))
        .group_by(ShiftReport.shift)
    )
    shifts = {shift: {"date": d.isoformat(), "people": 0, "submitted": 0}
              for shift, d in (("day", day), ("night", night))}
    for shift, reports, people in rows:
        shifts[shift].update(people=people, submitted=reports)
    return shifts


@router.get("/pages/{slug}")
@custom_role_access
def view_page(slug: Slug, db: Db, user: Viewer, on_date: date | None = None):
    version = published_page(db, db.get(AccessRole, user.role), slug)
    if version is None:
        raise HTTPException(404, "Страница недоступна или не опубликована")
    data = {"content": version.content, "version": version.number}
    if any(b["type"].startswith("staffing-") for b in version.content["blocks"]):
        day = on_date or datetime.now(ZoneInfo(settings.rollcall_timezone)).date()
        data["staffing"] = staffing_summary(db, day)
    return data


@router.get("/pages/builtin/{key}")
@custom_role_access
def view_builtin_page(key: Slug, db: Db, user: Viewer, on_date: date | None = None):
    slug = f"@{key}"
    path = BUILTIN_LAYOUTS.get(slug)
    if path is None:
        raise HTTPException(404, "Неизвестная страница")
    role = db.get(AccessRole, user.role)
    mode = normalize_page_modes(role.page_modes).get(path) if role else None
    if not can_open_role_page(user.role, {path: mode}, path):
        raise HTTPException(403, "Страница недоступна для этой роли")
    page = db.get(CustomPage, slug)
    if page is None or page.published is None:
        return {"content": None, "native": True}
    version = db.get(CustomPageVersion, (slug, page.published))
    if version is None:
        raise HTTPException(404, "Опубликованная версия не найдена")
    staffing = bool(role and STAFFING in role.permissions)
    blocks = [block for block in version.content["blocks"]
              if builtin_block_allowed(block["type"], staffing)]
    data = {"content": {"title": version.content["title"], "blocks": blocks}, "native": True}
    if any(block["type"].startswith("staffing-") for block in blocks):
        day = on_date or datetime.now(ZoneInfo(settings.rollcall_timezone)).date()
        data["staffing"] = staffing_summary(db, day)
    return data
