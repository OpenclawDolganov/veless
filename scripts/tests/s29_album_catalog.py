"""Import both album sheets and classify foreman entries without changing the plan."""
from contextlib import closing
from io import BytesIO
import sys

from openpyxl import load_workbook

from _harness import Suite, run, uid


def body(s):
    with closing(s.client("engineer")) as eng, closing(s.client("prorab")) as pro, closing(s.client("manager")) as mgr:
        album = eng.get("/api/work-places/albums").json()["items"][0]
        path = f"/api/work-places/albums/{album['id']}"
        template = eng.get(path + "/import/template")
        if not s.status("шаблон альбома", template, 200):
            return
        headers = load_workbook(BytesIO(template.content), read_only=True)
        s.eq("в шаблоне работы указаны по РД", headers["Работы"]["D1"].value, "Объём работ по РД")
        s.eq("в шаблоне материалы указаны по РД", headers["Материалы"]["D1"].value, "Количество по РД")
        headers.close()
        key = uid("CAT")
        work, material = f"Работа {key}", f"Материал {key}"

        def workbook(volume=12, wrong_album=False):
            book = load_workbook(BytesIO(template.content))
            # This suite exercises files prepared before the scope columns were added.
            for sheet in book:
                sheet.delete_cols(7, 3)
                sheet["D1"] = "План"
            book["Работы"].append([key, work, "м3", volume, "План", album["code"]])
            book["Материалы"].append([key, material, "кг", 24, None, "Чужой" if wrong_album else album["code"]])
            buf = BytesIO()
            book.save(buf)
            return {"file": ("test.xlsx", buf.getvalue())}

        def preview(client, **kwargs):
            return client.post(path + "/import/preview", files=kwargs.pop("files", workbook()), params=kwargs)

        s.status("прораб не может импортировать", preview(pro), 403)
        bad_file = workbook(wrong_album=True)
        bad = preview(eng, files=bad_file).json()
        s.eq("шифр чужого альбома блокирует всю книгу", bad["can_apply"], False)
        s.status("применение с ошибкой запрещено", eng.post(path + "/import/apply",
                 params={"token": bad["token"]}, files=bad_file), 422)
        first_file = workbook()
        p = preview(eng, files=first_file).json()
        s.eq("две новые позиции", p["counts"]["new_refs"], 2)
        s.check("предпросмотр не меняет альбом",
                not any(x["work_type"] == work for x in eng.get(path).json()["boq"]))
        r = eng.post(path + "/import/apply", params={"token": p["token"]}, files=first_file)
        if not s.status("оба листа записаны", r, 200):
            return
        s.status("старый предпросмотр недействителен", eng.post(path + "/import/apply",
                 params={"token": p["token"]}, files=first_file), 409)
        s.eq("повторный импорт не создаёт дубли", preview(eng).json()["counts"]["skip"], 2)

        updated_file = workbook(14)
        p = preview(eng, files=updated_file, update=True).json()
        s.eq("изменился только план работы", p["counts"]["update"], 1)
        s.status("явное обновление", eng.post(path + "/import/apply",
                 params={"token": p["token"], "update": True}, files=updated_file), 200)
        data = eng.get(path).json()
        w = next(x for x in data["boq"] if x["work_type"] == work)
        m = next(x for x in data["materials"] if x["name"] == material)
        s.eq("план работы", w["planned_volume"], 14)
        s.eq("план материала", m["planned_quantity"], 24)

        day = "2025-04-09"
        worker = pro.get("/api/refs/workers", params={"active": True, "limit": 1}).json()["items"][0]
        r = pro.post("/api/reports/rollcall", json={"day": day, "shift": "day", "album_id": album["id"],
                     "brigade": [{"worker_id": worker["id"], "present": True}]})
        if not s.status("перекличка", r, 201):
            return
        rid = r.json()["id"]
        report = f"/api/reports/{rid}"
        pro.patch(report, json={"album_id": album["id"]}).raise_for_status()

        def catalog():
            return pro.get(report + "/catalog").json()

        s.eq("работа в подборе по альбому", next(x["album_ids"] for x in catalog()["works"]
             if x["id"] == w["work_type_id"]), [album["id"]])
        mat = next(x for x in catalog()["materials"] if x["id"] == m["material_id"])
        s.eq("материал в подборе по альбому", mat["album_ids"], [album["id"]])
        r = pro.post(report + "/work-items", json={"work_type_id": w["work_type_id"], "volume": 4})
        if not s.status("импортированная работа используется в отчёте", r, 201):
            return
        row = next(x for x in r.json()["work_items"] if x["work_type_id"] == w["work_type_id"])
        s.eq("факт привязан к альбому из шапки", row["album_id"], album["id"])
        rollup = next(x for x in eng.get(path).json()["boq"] if x["id"] == w["id"])
        s.eq("ВОР показывает факт отдельно от плана", [rollup["fact_volume"], rollup["planned_volume"]], [4, 14])
        pending_name = f"Вручную {key}"
        r = pro.post(report + "/work-items", json={"manual_name": pending_name,
                     "manual_unit_id": w["unit_id"], "volume": 2})
        if not s.status("ручная работа сохраняется в отчёте", r, 201):
            return
        item = r.json()["work_items"][-1]
        s.eq("факт ожидает назначения вида работ", item["fact_id"], None)
        r = pro.post(report + "/materials", json={"manual_name": pending_name,
                     "unit_id": mat["unit_id"], "quantity": 3, "work_item_id": item["id"]})
        if not s.status("ручной материал сохраняется в отчёте", r, 201):
            return
        mat_item = r.json()["material_items"][-1]
        r = pro.post(report + "/materials", json={"manual_name": pending_name + " отказ",
                     "unit_id": mat["unit_id"], "quantity": 5})
        rejected = r.json()["material_items"][-1]
        work_review = f"{report}/catalog/works/{item['id']}/review"
        mat_review = f"{report}/catalog/materials/{mat_item['id']}/review"
        s.status("черновик не публикуется", eng.post(work_review, json={"action": "create"}), 409)
        s.status("подпись", pro.post(report + "/sign", json={}), 200)
        s.status("ручные позиции не блокируют отправку", pro.post(report + "/submit"), 200)
        s.status("общая проверка отчёта", mgr.post(report + "/verify"), 200)
        d = eng.get(report).json()
        s.eq("проверка отчёта не публикует материал", d["material_items"][0]["review_status"], "pending")
        s.check("непроверенной работы нет в каталоге", all(x["name"] != pending_name for x in catalog()["works"]))
        s.status("прораб не может публиковать", pro.post(work_review, json={"action": "create"}), 403)
        s.status("руководитель не может публиковать", mgr.post(mat_review, json={"action": "create"}), 403)
        s.status("инженер создаёт работу", eng.post(work_review, json={"action": "create"}), 200)
        s.status("повтор решения запрещён", eng.post(work_review, json={"action": "create"}), 409)
        s.status("инженер связывает материал", eng.post(mat_review,
                 json={"action": "link", "reference_id": mat["id"]}), 200)
        s.status("инженер отклоняет только публикацию", eng.post(
                 f"{report}/catalog/materials/{rejected['id']}/review",
                 json={"action": "reject", "reason": "Разовое применение"}), 200)
        d = eng.get(report).json()
        s.check("после классификации сохранён факт", bool(d["work_items"][-1]["fact_id"]))
        s.eq("отклонённый материал остался в отчёте", d["material_items"][-1]["quantity"], 5)
        s.eq("отклонение сохранено", d["material_items"][-1]["review_status"], "rejected")
        s.check("проверенная работа доступна на объекте",
                any(x["name"] == pending_name and x["on_site"] for x in catalog()["works"]))
        s.eq("фактический расход не меняет план", next(x["planned_quantity"] for x in
             eng.get(path).json()["materials"] if x["material_id"] == mat["id"]), 24)


if __name__ == "__main__":
    sys.exit(run(Suite("s29_album_catalog", "Импорт и проверка каталога объекта"), body))
