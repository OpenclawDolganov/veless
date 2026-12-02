"""Configurable roles, publication history and aggregate-only page access."""
from contextlib import ExitStack, closing

from _harness import Suite, run, uid


def body(s):
    with ExitStack() as stack:
        admin = stack.enter_context(closing(s.client("admin")))
        foreman = stack.enter_context(closing(s.client("prorab")))
        engineer = stack.enter_context(closing(s.client("engineer")))
        anon = stack.enter_context(closing(s.client()))
        code = uid("obs")
        slug = uid("summary")
        roles = "/api/admin/access/roles"
        pages = "/api/admin/pages"
        view = f"/api/pages/{slug}"
        publication = f"{pages}/{slug}/publication"
        params = {"on_date": "2025-06-15"}
        draft = {"title": "Оперативная сводка",
                 "blocks": [{"type": "staffing-table", "title": "По сменам"}]}

        s.status("У прораба нет управления ролями", foreman.get(roles), 403)
        s.status("У инженера нет конструктора", engineer.get(pages), 403)
        s.status("У гостя нет доступа к странице", anon.get(view), 401)
        s.status("Нельзя отключить последнего администратора через PATCH", admin.patch(
            f"/api/users/{admin.get('/api/auth/me').json()['id']}", json={"is_active": False}), 409)
        s.status("Нельзя понизить последнего администратора", admin.patch(
            f"/api/users/{admin.get('/api/auth/me').json()['id']}", json={"role": "manager"}), 409)

        s.status("Произвольные URL отклоняются", admin.post(pages, json={
            "slug": slug, "title": "Ссылка", "blocks": [
                {"type": "link", "title": "Ссылка", "target": "https://example.test/"}]}), 422)
        page = admin.post(pages, json={"slug": slug, **draft}).raise_for_status().json()
        s.status("Черновик недоступен", admin.get(view), 404)
        key = f"custom:{slug}"
        role_payload = {"code": code, "title": "Наблюдатель", "page_modes": {key: "menu"},
                        "permissions": ["staffing.summary"]}
        s.status("Несуществующая страница отклоняется", admin.post(roles, json={
            **role_payload, "page_modes": {"custom:missing": "menu"}}), 422)
        s.status("Произвольное право отклоняется", admin.post(roles, json={
            **role_payload, "permissions": ["reports.update"]}), 422)
        role = admin.post(roles, json={**role_payload, "code": code.capitalize()}).raise_for_status().json()
        s.eq("Код роли сохраняется строчными буквами", role["code"], code)
        s.status("Кириллица в коде роли по-прежнему отклоняется", admin.post(
            roles, json={**role_payload, "code": "Мобилизация"}), 422)
        s.status("Заглавные буквы не обходят защиту встроенной роли", admin.post(
            roles, json={**role_payload, "code": "ADMIN"}), 409)
        s.status("Дубликат с другим регистром отклоняется", admin.post(roles, json=role_payload), 409)
        username = uid("viewer")
        credentials = {"username": username, "password": "Viewer12345", "full_name": "Тест наблюдателя"}
        s.status("Несуществующая роль не назначается", admin.post("/api/users", json={
            **credentials, "role": "missing"}), 422)
        created = admin.post("/api/users", json={
            **credentials, "role": code}).raise_for_status().json()
        viewer = stack.enter_context(closing(s.client(username, credentials["password"])))
        s.eq("Название роли видно пользователю", viewer.get("/api/auth/me").json()["role_title"], "Наблюдатель")
        s.eq("Черновик не отображается в меню", viewer.get("/api/access/context").json()["pages"], [])
        for endpoint in ("/api/reports", "/api/v1/facts", "/api/headcount/daily-dashboard",
                         "/api/users", "/api/admin/pages", "/api/admin/access/roles"):
            s.status(f"Старый API за пределами прав: {endpoint}", viewer.get(endpoint), 403)

        worker = foreman.get("/api/workers/search", params={"q": "ов", "limit": 1}).raise_for_status().json()["items"][0]
        for day, shift in (("2025-06-15", "day"), ("2025-06-14", "night")):
            foreman.post("/api/reports/rollcall", json={"day": day, "shift": shift,
                "brigade": [{"worker_id": worker["id"], "present": True}]}).raise_for_status()
        page = admin.post(publication, json={"revision": page["revision"]}).raise_for_status().json()
        original_version = page["published"]
        result = viewer.get(view, params=params).raise_for_status()
        shifts = result.json()["staffing"]
        baseline = engineer.get("/api/headcount/daily-dashboard", params=params).raise_for_status().json()["shifts"]
        s.eq("Агрегаты совпадают со штатной сводкой", shifts, baseline)
        s.eq("В сводке есть явки обеих смен", [shifts[shift]["people"] for shift in ("day", "night")], [1, 1])
        s.eq("Формат агрегатов не включает персональных полей", set(shifts["day"]), {"date", "people", "submitted"})
        s.eq("Публикация не кэшируется", result.headers.get("Cache-Control"), "private, no-store")
        s.eq("Опубликована в меню", viewer.get("/api/access/context").json()["pages"], [{"slug": slug, "title": draft["title"]}])
        s.status("У прораба нет доступа по чужой ссылке", foreman.get(view), 404)
        s.status("Крайняя дата не вызывает ошибку сервера", viewer.get(view, params={"on_date": "0001-01-01"}), 422)

        def update_role(permissions, mode):
            return admin.put(f"{roles}/{code}", json={"title": role["title"], "revision": role["revision"],
                             "permissions": permissions, "page_modes": {key: mode}}).raise_for_status().json()

        role = update_role(["staffing.summary"], "link")
        s.eq("Убрана из меню", viewer.get("/api/access/context").json()["pages"], [])
        s.status("Открывается по прямой ссылке", viewer.get(view), 200)
        role = update_role([], "menu")
        s.status("Отзыв права действует на открытый сеанс", viewer.get(view.replace("/api/", "/api/v1/")), 404)
        s.eq("После отзыва нет пункта меню", viewer.get("/api/access/context").json()["pages"], [])
        role = update_role(["staffing.summary"], "menu")

        changed = {**draft, "title": "Новый черновик"}
        old_revision = page["revision"]
        page = admin.put(f"{pages}/{slug}", json={**changed, "revision": old_revision}).raise_for_status().json()
        s.eq("Редактирование черновика не меняет публикацию", viewer.get(view).json()["content"], draft)
        s.status("Конфликт версий защищает черновик", admin.put(f"{pages}/{slug}", json={
            **draft, "revision": old_revision}), 409)
        page = admin.post(publication, json={"revision": page["revision"]}).raise_for_status().json()
        s.eq("Повторная публикация показывает новый черновик", viewer.get(view).json()["content"], changed)
        page = admin.post(publication, json={"revision": page["revision"],
                                           "version": original_version}).raise_for_status().json()
        s.eq("Восстановлена прежняя версия", viewer.get(view).json()["content"], draft)
        s.eq("Откат сохранил отдельный черновик", page["draft"], changed)
        s.status("Публикация снята", admin.delete(publication, params={"revision": page["revision"]}), 200)
        s.status("Снятая страница не открывается", viewer.get(view), 404)
        audit = admin.get("/api/audit", params={"entity": "custom_page"}).raise_for_status().json()["items"]
        s.check("История действий связана с администратором", {"page_publish", "page_restore", "page_unpublish"}
                <= {row["action"] for row in audit if row["entity_id"] == slug and row["user"] == "admin"})
        admin.patch(f"/api/users/{created['id']}", json={"role": "foreman"}).raise_for_status()
        s.status("Переназначение отзывает токен", viewer.get("/api/auth/me"), 401)


if __name__ == "__main__":
    raise SystemExit(run(Suite("s39", "Роли и конструктор страниц"), body))
