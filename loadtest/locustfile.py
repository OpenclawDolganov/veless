"""Нагрузочное тестирование «ВелесстройМонтаж» (Задача 7 этапа 3).

Сценарии (по файлу-заданию AI_AGENT_TASK.md):
  * логин нескольких ролей (прораб / инженер / менеджер);
  * подача переклички (утренний пик 08:30);
  * создание факта;
  * сохранение черновика отчёта;
  * отправка отчёта (полный цикл: перекличка → работа → подпись → отправка);
  * экспорт shift.xlsx;
  * чтение дашборда офиса, сводки headcount, журнала отчётов, проверка отчёта.

Запуск — через loadtest/run_loadtest.sh (поднимает сервер на отдельной
нагрузочной БД backend/data/load_veles.db, боевая БД не затрагивается).

Демо-доступы: prorab / prorab2 / shop_foreman / engineer / manager, пароль demo123.
"""
from __future__ import annotations

import os
import random
from datetime import date, timedelta

from locust import HttpUser, between, task

PASSWORD = os.environ.get("LOADTEST_PASSWORD", "demo123")
FOREMAN_ACCOUNTS = [x for x in os.environ.get(
    "LOADTEST_FOREMEN", "prorab,prorab2,shop_foreman").split(",") if x]
OFFICE_ACCOUNTS = [x for x in os.environ.get(
    "LOADTEST_OFFICE", "engineer,manager").split(",") if x]


def _items(data) -> list:
    if isinstance(data, dict):
        return data.get("items") or []
    if isinstance(data, list):
        return data
    return []


class VelesUser(HttpUser):
    """База: логин демо-учёткой и кэш справочников."""

    abstract = True
    wait_time = between(0.5, 2.0)
    accounts: list[str] = []

    def on_start(self) -> None:
        self.account = random.choice(self.accounts)
        self.work_types: list[int] = []
        self.workers: list[int] = []
        self.login(silent=True)
        try:
            wt = self.client.get("/api/refs/work-types", name="/api/refs/work-types [кэш]")
            self.work_types = [w["id"] for w in _items(wt.json())
                               if not (w.get("is_hidden") or w.get("is_shop")
                                       or w.get("is_rebar") or w.get("is_concrete"))]
            wr = self.client.get("/api/refs/workers?active=true&limit=200",
                                 name="/api/refs/workers [кэш]")
            self.workers = [w["id"] for w in _items(wr.json())]
        except Exception:
            pass
        if not self.work_types or not self.workers:
            # без справочников писать нечего — пользователь «уходит»
            self.environment.runner.quit() if self.environment.runner else None

    def login(self, silent: bool = False):
        name = "/api/auth/login" + (" [кэш]" if silent else "")
        r = self.client.post("/api/auth/login",
                             json={"username": self.account, "password": PASSWORD},
                             name=name)
        if r.status_code == 200:
            self.client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        return r

    # ------------------------------------------------------------------ #
    def combo(self) -> tuple[str, str]:
        """Случайные (день в прошлом, смена) — чтобы параллельные виртуальные
        пользователи под общими демо-учётками не конфликтовали за один отчёт."""
        day = date.today() - timedelta(days=random.randint(30, 1200))
        return day.isoformat(), random.choice(("day", "night"))

    def brigade(self, n: int = 3) -> list[dict]:
        pick = random.sample(self.workers, min(n, len(self.workers)))
        return [{"worker_id": w, "present": True, "hours": 8} for w in pick]

    def make_draft(self, day: str, shift: str):
        """Перекличка → id нового/существующего черновика (или None).

        409 — ожидаемая бизнес-гонка: параллельный виртуальный пользователь
        на той же демо-учётке уже отправил отчёт этой (дата, смена).
        """
        with self.client.post(
                "/api/reports/rollcall",
                json={"day": day, "shift": shift, "brigade": self.brigade()},
                name="/api/reports/rollcall (подача переклички)",
                catch_response=True) as r:
            if r.status_code in (200, 201):
                return r.json().get("id")
            if r.status_code == 409:
                r.success()
            return None

    def chain_post(self, url: str, name: str, json=None):
        """Шаг цепочки оформления отчёта; 409 (отчёт уже отправлен гонкой) — норма."""
        with self.client.post(url, json=json, name=name, catch_response=True) as r:
            if r.status_code == 409:
                r.success()
            return r


class ForemanUser(VelesUser):
    """Прораб: утренний пик — перекличка, факты, черновик, отправка, экспорт."""

    accounts = FOREMAN_ACCOUNTS
    weight = 7

    @task(1)
    def relogin(self):
        """Логин (несколько ролей) — отдельный измеряемый сценарий."""
        self.login()

    @task(3)
    def daily_report(self):
        """Главный экран прораба («Ежедневный отчёт»)."""
        self.client.get("/api/daily-report",
                        name="/api/daily-report (главный экран прораба)")

    @task(3)
    def rollcall(self):
        """Подача переклички (пик 08:30)."""
        self.make_draft(*self.combo())

    @task(3)
    def create_fact(self):
        """Создание факта за сегодня."""
        with self.client.post(
                "/api/facts",
                json={"work_type_id": random.choice(self.work_types),
                      "fact_date": date.today().isoformat(),
                      "shift": "day",
                      "volume": round(random.uniform(1, 50), 2),
                      "status": "in_progress",
                      "client_uid": f"load-{random.randint(1, 10**9)}"},
                name="/api/facts (создание факта)", catch_response=True) as r:
            if r.status_code == 409:  # день заморожен отправленным отчётом
                r.success()

    @task(2)
    def save_draft(self):
        """Сохранение черновика отчёта (погода/примечание)."""
        day, shift = self.combo()
        rid = self.make_draft(day, shift)
        if rid:
            self.client.patch(f"/api/reports/{rid}",
                              json={"weather": random.choice(("ясно", "облачно", "дождь")),
                                    "temperature_min": random.uniform(-5, 25),
                                    "note": "нагрузочный тест: черновик"},
                              name="/api/reports/[id] PATCH (сохранение черновика)")

    @task(2)
    def submit_report(self):
        """Отправка отчёта: перекличка → работа → подпись → отправка."""
        day, shift = self.combo()
        rid = self.make_draft(day, shift)
        if not rid:
            return
        wt = random.choice(self.work_types)
        vol = round(random.uniform(5, 100), 2)
        self.chain_post(f"/api/reports/{rid}/work-items",
                        "/api/reports/[id]/work-items (работа за смену)",
                        json={"work_type_id": wt, "volume": vol,
                              "planned_volume": vol, "status": "done"})
        self.chain_post(f"/api/reports/{rid}/sign",
                        "/api/reports/[id]/sign (простая ЭП)", json={})
        self.chain_post(f"/api/reports/{rid}/submit",
                        "/api/reports/[id]/submit (отправка отчёта)")

    @task(1)
    def export_shift_xlsx(self):
        """Экспорт shift.xlsx сменной формы."""
        day, shift = self.combo()
        rid = self.make_draft(day, shift)
        if rid:
            self.client.get(f"/api/reports/{rid}/shift.xlsx",
                            name="/api/reports/[id]/shift.xlsx (экспорт)")


class OfficeUser(VelesUser):
    """Офис (инженер/менеджер): дашборд, сводки, журнал, проверка отчётов."""

    accounts = OFFICE_ACCOUNTS
    weight = 3

    @task(1)
    def relogin(self):
        self.login()

    @task(4)
    def dashboard(self):
        self.client.get("/api/dashboard", name="/api/dashboard (дашборд офиса)")

    @task(2)
    def reporting(self):
        self.client.get("/api/dashboard/reporting",
                        name="/api/dashboard/reporting (сводка отчётности)")

    @task(2)
    def headcount(self):
        self.client.get("/api/headcount", name="/api/headcount (люди на работах)")

    @task(2)
    def reports_list(self):
        self.client.get("/api/reports?limit=50",
                        name="/api/reports (журнал отчётов)")

    @task(1)
    def verify_report(self):
        """Проверка отчёта офисом (подпись офиса)."""
        lst = self.client.get("/api/reports?status=submitted&limit=10",
                              name="/api/reports?status=submitted (очередь проверки)")
        if lst.status_code != 200:
            return
        items = _items(lst.json())
        if not items:
            return
        rid = random.choice(items)["id"]
        with self.client.post(f"/api/reports/{rid}/verify",
                              name="/api/reports/[id]/verify (проверка офисом)",
                              catch_response=True) as r:
            if r.status_code == 409:  # проверил параллельный офис-пользователь
                r.success()
