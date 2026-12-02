"""Base role parity, role identity and page-scoped authorization."""
from contextlib import ExitStack, closing
import os
import pathlib
import sys

from _harness import Suite, uid


def main():
    s = Suite("s43", "Базовая роль")
    roles = "/api/admin/access/roles"
    with ExitStack() as stack:
        admin = stack.enter_context(closing(s.client("admin")))
        clients = {}
        models = {}
        users = {}
        for base in ("foreman", "engineer", "manager", "admin"):
            username = uid("base")
            code = uid("role")
            pages = {p: "menu" for p in ("/daily-report", "/reports", "/refs", "/structure", "/dashboard", "/rebar", "/users")}
            model = admin.post(roles, json={"code": code, "title": f"Роль {base}",
                                           "base_role": base, "page_modes": pages}).raise_for_status().json()
            user = admin.post("/api/users", json={"username": username, "password": "BaseRole123",
                              "full_name": f"Сотрудник {base}", "role": code}).raise_for_status().json()
            client = stack.enter_context(closing(s.client(username, "BaseRole123")))
            clients[base], models[base], users[base] = client, model, user
            s.eq(f"{base}: настройки хранят выбранную основу", model["base_role"], base)
            me = client.get("/api/auth/me").raise_for_status().json()
            s.eq(f"{base}: исходный код роли сохранён", me["role"], code)
            s.eq(f"{base}: базовая роль доступна клиенту", me["base_role"], base)
            s.eq(f"{base}: роль в контексте", client.get("/api/access/context").json()["base_role"], base)
            s.status(f"{base}: личные уведомления", client.get("/api/auth/notifications"), 200)
            s.status(f"{base}: настройки помощника", client.get("/api/assistant/prefs"), 200)
            s.status(f"{base}: чужое уведомление недоступно", client.post("/api/auth/notifications/99999999/read"), 404)

        # The repository harness uses this isolated SQLite fixture for direct DB assertions.
        backend = pathlib.Path(__file__).resolve().parents[2] / "backend"
        sys.path.insert(0, str(backend))
        os.environ["DATABASE_URL"] = f"sqlite:///{backend / 'data' / 'test_veles.db'}"
        from app.database import SessionLocal
        from app.models import Notification, ReportSchedule, User
        from app.notifications import notify_roles
        from app.services.scheduler import _recipients
        with SessionLocal() as db:
            db.get(User, users["engineer"]["id"]).email = "base-engineer@example.test"
            db.get(User, users["manager"]["id"]).email = "base-manager@example.test"
            db.commit()
            emitted = notify_roles(db, ("engineer",), title="Тест получателей")
            recipients = {row.user_id for row in emitted}
            s.check("Уведомление для инженеров получает и новая роль", users["engineer"]["id"] in recipients)
            s.check("Уведомление для инженеров не получает руководитель", users["manager"]["id"] not in recipients)
            emails = {r["email"] for r in _recipients(db, ReportSchedule(roles=["engineer"], recipients=[]))}
            s.check("Рассылка для инженеров включает новую роль", "base-engineer@example.test" in emails)
            s.check("Рассылка для инженеров не включает руководителя", "base-manager@example.test" not in emails)
        with SessionLocal() as db:
            notice = Notification(user_id=users["engineer"]["id"], title="Личное уведомление", kind="info")
            db.add(notice)
            db.commit()
            notice_id = notice.id
        s.status("Чужое уведомление не читается и не меняется",
                 clients["manager"].post(f"/api/auth/notifications/{notice_id}/read"), 404)
        s.check("Своё уведомление видно",
                any(item["id"] == notice_id for item in clients["engineer"].get("/api/auth/notifications").json()["items"]))
        s.status("Своё уведомление отмечается", clients["engineer"].post(
            f"/api/auth/notifications/{notice_id}/read"), 200)

        s.eq("Пользователь с основой прораба создаётся в простом режиме", users["foreman"]["ui_mode"], "simple")
        user_list = admin.get("/api/users").raise_for_status().json()
        s.check("Каталог ролей содержит рабочий режим новой роли", any(
            item["id"] == models["foreman"]["code"] and item["work_mode"] == "foreman"
            for item in user_list["roles"]))
        s.check("Список пользователей содержит базовую роль", any(
            item["id"] == users["foreman"]["id"] and item["base_role"] == "foreman"
            for item in user_list["items"]))
        code = admin.post(f"/api/users/{users['foreman']['id']}/auto-code").raise_for_status().json()["code"]
        s.check("Шифр нового прораба использует префикс прораба", code.startswith("ПС-"))

        for base in ("engineer", "manager", "admin"):
            out = clients[base].get("/api/refs/catalog").raise_for_status().json()
            s.eq(f"{base}: права изменения справочников", out["can_edit"], base in ("engineer", "admin"))
        unit = uid("baseunit")
        s.status("Инженер создаёт единицу", clients["engineer"].post(
            "/api/refs/units", json={"data": {"name": unit}}), 201)
        s.status("Руководитель не редактирует справочник", clients["manager"].post(
            "/api/refs/units", json={"data": {"name": uid("unit")}}), 403)
        s.status("Прораб не редактирует справочник", clients["foreman"].post(
            "/api/refs/units", json={"data": {"name": uid("unit")}}), 403)
        s.status("Инженер не управляет ролями", clients["engineer"].get(roles), 403)
        s.status("Администратор с новой ролью управляет ролями", clients["admin"].get(roles), 200)
        created = clients["admin"].post(roles, json={"code": uid("sub"), "title": "Дочерняя роль"})
        s.status("Администратор с новой ролью сохраняет роль", created, 201)
        for base in ("foreman", "engineer", "manager", "admin"):
            response = clients[base].get("/api/assistant/briefing")
            s.status(f"{base}: помощник доступен", response, 200)
            if response.status_code == 200:
                s.eq(f"{base}: сценарий помощника", response.json()["scenario"], base)
        s.eq("Прораб видит собственный отчёт",
             clients["foreman"].get("/api/daily-report").raise_for_status().json()["foreman"]["id"],
             users["foreman"]["id"])
        s.eq("Руководитель видит офисный режим",
             clients["manager"].get("/api/daily-report").raise_for_status().json()["office_view"], True)

        foreman_role = models["foreman"]
        foreman_url = f"{roles}/{foreman_role['code']}"
        fact_access = admin.put(foreman_url, json={"title": foreman_role["title"],
            "revision": foreman_role["revision"], "base_role": "foreman",
            "page_modes": {"/facts": "menu"}}).raise_for_status().json()
        s.status("Офлайн-факты не открывают закрытый цех", clients["foreman"].post(
            "/api/facts/sync", json={"shop_records": [{"client_uid": uid("shop")}]}), 403)
        original = stack.enter_context(closing(s.client("prorab")))
        fact_uid = uid("foreign")
        original.post("/api/facts", json={"work_type_id": 1, "volume": 1,
                      "client_uid": fact_uid}).raise_for_status()
        sync = clients["foreman"].post("/api/facts/sync", json={"facts": [
            {"work_type_id": 1, "client_uid": fact_uid}]}).raise_for_status().json()
        s.eq("Офлайн-повтор не раскрывает чужой факт", sync["results"][0]["code"], 403)
        admin.put(foreman_url, json={"title": fact_access["title"],
            "revision": fact_access["revision"], "base_role": "foreman",
            "page_modes": {"/shop/my-day": "menu"}}).raise_for_status()
        s.status("Офлайн-цех не открывает закрытые факты", clients["foreman"].post(
            "/api/facts/sync", json={"facts": [{"work_type_id": 1}]}), 403)

        engineer_role = models["engineer"]
        payload = {"title": engineer_role["title"], "revision": engineer_role["revision"],
                   "base_role": "engineer", "page_modes": {**engineer_role["page_modes"], "/refs": "closed"}}
        edited = admin.put(f"{roles}/{engineer_role['code']}", json=payload).raise_for_status().json()
        s.status("Закрытие страницы отзывает право изменения в текущей сессии", clients["engineer"].post(
            "/api/refs/units", json={"data": {"name": uid("unit")}}), 403)
        s.status("Закрытый раздел остаётся недоступным", clients["engineer"].get("/api/refs/catalog"), 403)
        changed = admin.put(f"{roles}/{engineer_role['code']}", json={
            **payload, "revision": edited["revision"], "base_role": "manager",
            "page_modes": {**payload["page_modes"], "/refs": "menu"}}).raise_for_status().json()
        s.eq("Смена основы отражается в текущей сессии", clients["engineer"].get("/api/auth/me").json()["base_role"], "manager")
        s.status("Смена основы отзывает право изменения", clients["engineer"].post(
            "/api/refs/units", json={"data": {"name": uid("unit")}}), 403)
        old_client = admin.put(f"{roles}/{engineer_role['code']}", json={
            "title": changed["title"], "revision": changed["revision"],
            "page_modes": changed["page_modes"],
        }).raise_for_status().json()
        s.eq("Старый клиент сохраняет базовую роль", old_client["base_role"], "manager")
        manager_role = models["manager"]
        role_url = f"{roles}/{manager_role['code']}"
        manager_closed = admin.put(role_url, json={
            "title": manager_role["title"], "revision": manager_role["revision"],
            "base_role": "manager", "page_modes": {"/refs": "menu"},
        }).raise_for_status().json()
        briefing = clients["manager"].get("/api/assistant/briefing").raise_for_status().json()
        s.eq("Помощник не раскрывает сведения закрытых страниц", briefing["items"], [])
        s.status("Агрегаты помощника недоступны без прав на источники",
                 clients["manager"].post("/api/assistant/ask", json={"question": "Сколько отчётов?"}), 403)
        s.status("Смена закрытой роли не даёт доступа к отчётам", clients["manager"].get("/api/reports"), 403)

        s.status("Неизвестная базовая роль запрещена", admin.post(roles, json={
            "code": uid("bad"), "title": "Ошибка", "base_role": "invented"}), 422)
    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
