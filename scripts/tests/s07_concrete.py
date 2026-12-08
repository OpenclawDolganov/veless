"""Набор 07 — свод по бетону: 141 конструкция / 267 работ / 12 881,56 м³, свод по альбомам
и секциям, прогресс «уложено» по фактам бетонирования, экспорт, перезагрузка свода."""
from __future__ import annotations

import io
import pathlib
import sys
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, today, uid  # noqa: E402

D = today() - timedelta(days=21)          # вне окна демо-данных (today-7..today-1)
COUNT_TOTAL = 141
WORKS_TOTAL = 267
VOLUME_TOTAL = 12881.56


def _texts(ws) -> list[str]:
    out = []
    for row in ws.iter_rows(values_only=True):
        for c in row:
            if c is not None:
                out.append(str(c))
    return out


def _concrete_facts_volume(cl, conc_ids: list[int], extra: dict | None = None) -> float:
    """Суммарный объём фактов бетонных работ (по всем видам с is_concrete).

    Период задаём явно и с запасом: журнал фактов по умолчанию показывает
    только последние 30 дней, а другие наборы создают факты и раньше.
    """
    total = 0.0
    for wt in conc_ids:
        p: dict = {"work_type_id": wt, "limit": 2000,
                   "date_from": (today() - timedelta(days=400)).isoformat(),
                   "date_to": (today() + timedelta(days=1)).isoformat()}
        p.update(extra or {})
        r = cl.get("/api/facts", params=p).json()
        assert r["total"] == len(r["items"]), f"факты обрезаны лимитом: {r['total']}"
        total += sum(float(x.get("volume") or 0) for x in r["items"])
    return round(total, 2)


def _group(cl, album_id: int, section_id: int) -> list[dict]:
    """Конструкции свода по связке «альбом + секция»."""
    return cl.get("/api/concrete", params={"album_id": album_id, "section_id": section_id,
                                           "limit": 500}).json()["items"]


def _poured(rows: list[dict]) -> float:
    return round(sum(float(x["poured_volume"]) for x in rows), 2)


def body(s: Suite) -> None:
    pro = s.client("prorab")
    eng = s.client("engineer")
    adm = s.client("admin")
    mgr = s.client("manager")          # читает своды и экспорты

    # ------------------------------------------------------------------ #
    s.section("свод конструкций")
    r = mgr.get("/api/concrete")
    if not s.status("GET /api/concrete 200", r, 200):
        return
    b = r.json()
    s.eq("конструкций в своде", b["count"], COUNT_TOTAL)
    s.near("проектный объём бетона, м³", b["totals"]["volume"], VOLUME_TOTAL, 0.5)
    s.eq("бетонных работ по проекту", b["totals"]["works"], WORKS_TOTAL)
    items = b["items"]
    it0 = items[0]
    for f in ("id", "album_id", "album_code", "album_name", "section_id", "section", "name",
              "element", "mark", "volume", "works_count", "poured_volume", "percent",
              "work_type", "source", "is_active"):
        s.check(f"поле конструкции «{f}»", f in it0, str(list(it0.keys())))
    s.near("«уложено» по своду = сумма конструкций",
           sum(float(x["poured_volume"]) for x in items), float(b["totals"]["poured"]), 0.5)
    s.check("процент конструкции = уложено/объём × 100",
            all(abs(float(x["percent"])
                    - (float(x["poured_volume"]) / float(x["volume"]) * 100
                       if float(x["volume"]) else 0)) < 0.15 for x in items))
    s.check("все конструкции активны", all(x["is_active"] for x in items))
    s.check("шифры альбомов нормализованы (КЖ-15.x / КМ-х)",
            all((x["album_code"] or "").upper() == (x["album_code"] or "")
                and " " not in (x["album_code"] or "") for x in items),
            str({x["album_code"] for x in items if not (x["album_code"] or "").upper() == x["album_code"]})[:120])
    s.check("объём > 0 у каждой конструкции", all(float(x["volume"]) > 0 for x in items))
    s.check("работ ≥ 1 у каждой конструкции", all(int(x["works_count"]) >= 1 for x in items))
    s.eq("работы по конструкциям = 267", sum(int(x["works_count"]) for x in items), WORKS_TOTAL)

    s.section("пагинация")
    p1 = mgr.get("/api/concrete", params={"limit": 5}).json()
    p2 = mgr.get("/api/concrete", params={"limit": 2, "offset": 2}).json()
    s.eq("limit=5 → 5 записей", len(p1["items"]), 5)
    s.eq("offset сдвигает выборку", p2["items"][0]["id"], p1["items"][2]["id"])
    s.near("totals считаются по выгрузке", p1["totals"]["volume"],
           sum(float(x["volume"]) for x in p1["items"]), 0.01)

    # ------------------------------------------------------------------ #
    s.section("фильтры")
    facets = mgr.get("/api/rebar/facets").json()
    alb = next(a for a in facets["albums"] if a["code"].startswith("КЖ-15."))
    ra = mgr.get("/api/concrete", params={"album_id": alb["id"], "limit": 500}).json()
    s.check("фильтр по альбому", ra["count"] >= 1
            and all(x["album_id"] == alb["id"] for x in ra["items"]), str(ra["count"]))
    s.eq("фильтр по альбому — шифр", {x["album_code"] for x in ra["items"]}, {alb["code"]})
    sec = facets["sections"][0]
    rs = mgr.get("/api/concrete", params={"section_id": sec["id"], "limit": 500}).json()
    s.check("фильтр по секции", rs["count"] >= 0
            and all(x["section_id"] == sec["id"] for x in rs["items"]), str(rs["count"]))
    rq = mgr.get("/api/concrete",
                        params={"search": alb["code"].replace(".", "-"), "limit": 500}).json()
    s.check("поиск по шифру альбома", rq["count"] >= 1, str(rq["count"]))
    rm = mgr.get("/api/concrete", params={"search": it0["mark"], "limit": 500}).json()
    s.check("поиск по марке конструкции", rm["count"] >= 1
            and any(x["id"] == it0["id"] for x in rm["items"]), str(rm["count"]))
    rn = mgr.get("/api/concrete", params={"only_incomplete": True, "limit": 5000}).json()
    s.check("only_incomplete — только с остатком",
            all(float(x["poured_volume"]) < float(x["volume"]) for x in rn["items"]),
            str(rn["count"]))
    s.check("only_incomplete ⊆ всего свода", rn["count"] <= b["count"])

    # ------------------------------------------------------------------ #
    s.section("свод по альбомам и секциям")
    sa = mgr.get("/api/concrete/summary", params={"by": "album"}).json()
    s.eq("by=album", sa["by"], "album")
    s.check("альбомов в своде ≥ 18", len(sa["items"]) >= 18, str(len(sa["items"])))
    s.eq("итоги: конструкций", sa["totals"]["structures"], COUNT_TOTAL)
    s.eq("итоги: работ", sa["totals"]["works"], WORKS_TOTAL)
    s.near("итоги: объём", sa["totals"]["volume"], VOLUME_TOTAL, 0.5)
    s.near("итоги: уложено = сумма строк", sa["totals"]["poured"],
           sum(float(x["poured"]) for x in sa["items"]), 0.5)
    s.near("итоги: остаток = сумма строк", sa["totals"]["remaining"],
           sum(float(x["remaining"]) for x in sa["items"]), 0.5)
    sa0 = sa["items"][0]
    for f in ("id", "title", "structures", "works", "volume", "poured", "remaining", "percent"):
        s.check(f"поле строки свода «{f}»", f in sa0, str(list(sa0.keys())))
    s.check("остаток = объём − уложено (по альбомам)",
            all(abs(float(x["remaining"]) - (float(x["volume"]) - float(x["poured"]))) < 0.05
                for x in sa["items"]))
    s.check("процент согласован (по альбомам)",
            all(abs(float(x["percent"])
                    - (float(x["poured"]) / float(x["volume"]) * 100 if float(x["volume"]) else 0))
                < 0.15 for x in sa["items"]))
    s.eq("структур по альбомам = 141", sum(int(x["structures"]) for x in sa["items"]),
         COUNT_TOTAL)
    s.eq("работ по альбомам = 267", sum(int(x["works"]) for x in sa["items"]), WORKS_TOTAL)
    s.near("объём по альбомам = 12 881,56", sum(float(x["volume"]) for x in sa["items"]),
           VOLUME_TOTAL, 1)
    s.check("свод отсортирован по названию",
            [x["title"] for x in sa["items"]] == sorted(x["title"] for x in sa["items"]))

    ss = mgr.get("/api/concrete/summary", params={"by": "section"}).json()
    s.eq("by=section", ss["by"], "section")
    s.check("секций в своде ≤ 7", 0 < len(ss["items"]) <= 7, str(len(ss["items"])))
    s.eq("итоги по секциям = итогам по альбомам (конструкции)",
         ss["totals"]["structures"], sa["totals"]["structures"])
    s.eq("итоги по секциям = итогам по альбомам (работы)",
         ss["totals"]["works"], sa["totals"]["works"])
    s.near("итоги по секциям = итогам по альбомам (объём)", ss["totals"]["volume"],
           sa["totals"]["volume"], 0.5)

    per_album: dict = {}
    for x in items:
        a = per_album.setdefault(x["album_id"], {"n": 0, "v": 0.0, "w": 0})
        a["n"] += 1
        a["v"] += float(x["volume"])
        a["w"] += int(x["works_count"])
    bad = [(x["title"], per_album[x["id"]], x) for x in sa["items"]
           if x["id"] in per_album
           and (per_album[x["id"]]["n"] != int(x["structures"])
                or abs(per_album[x["id"]]["v"] - float(x["volume"])) > 0.5
                or per_album[x["id"]]["w"] != int(x["works"]))]
    s.check("свод по альбомам согласован со списком конструкций", not bad, str(bad[:1])[:250])

    # ------------------------------------------------------------------ #
    s.section("прогресс «уложено» по фактам бетонирования")
    wts = eng.get("/api/refs/work-types").json()["items"]
    conc = [w for w in wts if w.get("is_concrete")]
    s.check("виды работ с признаком «бетон»", len(conc) >= 3, str(len(conc)))
    conc_ids = [w["id"] for w in conc]
    wt7 = next((w for w in conc if w["id"] == 7), conc[0])

    target = next(x for x in items if x["album_id"] and x["section_id"])
    alb_id, sec_id = target["album_id"], target["section_id"]
    row_before = next(x for x in sa["items"] if x["id"] == alb_id)
    sec_before = next(x for x in ss["items"] if x["id"] == sec_id)
    poured_before = float(row_before["poured"])
    sec_poured_before = float(sec_before["poured"])
    total_before = float(sa["totals"]["poured"])
    grp_before = _group(mgr, alb_id, sec_id)
    grp_poured_before = _poured(grp_before)

    facts_before = _concrete_facts_volume(eng, conc_ids)
    s.near("«уложено» + нераспределённое = объёму фактов",
           total_before + sa["unallocated"], facts_before, 0.6)
    s.check("группа «альбом + секция» непустая", len(grp_before) >= 1, str(len(grp_before)))
    s.check("«уложено» группы ≤ «уложено» альбома",
            grp_poured_before <= poured_before + 0.05,
            f"{grp_poured_before} vs {poured_before}")
    s.check("«уложено» секции ≥ «уложено» группы",
            sec_poured_before >= grp_poured_before - 0.05,
            f"{sec_poured_before} vs {grp_poured_before}")

    cu = uid("beton")
    r = pro.post("/api/facts", json={
        "work_type_id": wt7["id"], "fact_date": D.isoformat(), "shift": "day",
        "album_id": alb_id, "section_id": sec_id, "volume": 25.5,
        "description": "Тест: бетонирование В25, укладка 25,5 м³", "client_uid": cu})
    if s.status("факт бетонирования создан", r, 201):
        fid = r.json()["id"]
        ra2 = mgr.get("/api/concrete/summary", params={"by": "album"}).json()
        row2 = next(x for x in ra2["items"] if x["id"] == alb_id)
        s.near("«уложено» альбома выросло на 25,5 м³ (без ручного пересчёта)",
               float(row2["poured"]), poured_before + 25.5, 0.15)
        s.near("итоги свода выросли на 25,5 м³", float(ra2["totals"]["poured"]),
               total_before + 25.5, 0.15)
        s.near("итоги свода + нераспределённое = объёму фактов",
               ra2["totals"]["poured"] + ra2["unallocated"], facts_before + 25.5, 0.6)
        s.check("процент альбома пересчитан", float(row2["percent"]) > float(row_before["percent"]),
                f"{row_before['percent']} → {row2['percent']}")

        rs2 = mgr.get("/api/concrete/summary", params={"by": "section"}).json()
        sec2 = next(x for x in rs2["items"] if x["id"] == sec_id)
        s.near("«уложено» секции выросло на 25,5 м³", float(sec2["poured"]),
               sec_poured_before + 25.5, 0.15)

        grp2 = _group(mgr, alb_id, sec_id)
        s.near("«уложено» конструкций группы выросло на 25,5 м³", _poured(grp2),
               grp_poured_before + 25.5, 0.15)
        ratios = [float(x["poured_volume"]) / float(x["volume"]) for x in grp2
                  if float(x["volume"])]
        s.check("распределение пропорционально проектному объёму",
                bool(ratios) and max(ratios) - min(ratios) < 0.02,
                str([round(x, 4) for x in ratios[:6]]))
        s.check("процент конструкции = уложено/объём",
                all(abs(float(x["percent"])
                        - float(x["poured_volume"]) / float(x["volume"]) * 100) < 0.15
                    for x in grp2 if float(x["volume"])),
                str([(x["percent"], x["poured_volume"], x["volume"]) for x in grp2][:3]))

        rr = adm.post("/api/concrete/recalc")
        s.status("POST /api/concrete/recalc (админ)", rr, 200)
        st = rr.json()
        s.eq("recalc: конструкций", st["structures"], COUNT_TOTAL)
        s.near("recalc: проектный объём", st["volume"], VOLUME_TOTAL, 0.5)
        s.near("recalc: уложено = итогам свода", st["poured"], float(ra2["totals"]["poured"]), 0.5)
        s.near("recalc: процент = уложено/объём", st["percent"],
               st["poured"] / VOLUME_TOTAL * 100, 0.2)
        ra3 = mgr.get("/api/concrete/summary", params={"by": "album"}).json()
        s.near("recalc идемпотентен", float(next(x for x in ra3["items"]
                                                if x["id"] == alb_id)["poured"]),
               float(row2["poured"]), 0.05)
        s.near("процент свода в recalc согласован", st["percent"], ra3["totals"]["percent"], 0.2)

        rd = pro.delete(f"/api/facts/{fid}")
        s.status("факт удалён", rd, (200, 204))
        ra4 = mgr.get("/api/concrete/summary", params={"by": "album"}).json()
        s.near("после удаления факта «уложено» альбома вернулось",
               float(next(x for x in ra4["items"] if x["id"] == alb_id)["poured"]),
               poured_before, 0.15)
        rs4 = mgr.get("/api/concrete/summary", params={"by": "section"}).json()
        s.near("после удаления факта «уложено» секции вернулось",
               float(next(x for x in rs4["items"] if x["id"] == sec_id)["poured"]),
               sec_poured_before, 0.15)
        s.near("после удаления факта «уложено» группы вернулось",
               _poured(_group(mgr, alb_id, sec_id)), grp_poured_before, 0.15)
        s.near("после удаления итоги свода + нераспределённое = объёму фактов",
               ra4["totals"]["poured"] + ra4["unallocated"], facts_before, 0.6)

    # ------------------------------------------------------------------ #
    s.section("экспорт свода")
    rx = mgr.get("/api/concrete/export")
    s.check("GET /api/concrete/export — xlsx", rx.status_code == 200 and rx.content[:2] == b"PK",
            str(rx.status_code))
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(rx.content))
    s.eq("лист «Свод по бетону»", wb.sheetnames, ["Свод по бетону"])
    ws = wb[wb.sheetnames[0]]
    s.check("в файле ≥ 141 строка конструкций", ws.max_row >= COUNT_TOTAL + 4, str(ws.max_row))
    txt = _texts(ws)
    s.check("заголовок свода", any("СВОД" in t.upper() or "бетонирован" in t.lower() for t in txt))
    s.check("шапка: Альбом РД / Секция / Конструкция / Объём / Уложено",
            all(h in txt for h in ("Альбом РД", "Секция", "Конструкция", "Объём работ по РД (м³)",
                                   "Уложено, м³")), str(txt[:14]))
    s.check("в файле шифр альбома КЖ-15.1", any("КЖ-15.1" in t for t in txt))
    s.check("в файле итог 12 881,56", any("12881" in t.replace(" ", "") for t in txt),
            str([t for t in txt if "881" in t][:3]))
    s.check("строка ИТОГО", "ИТОГО" in txt)
    rxe = mgr.get("/api/concrete/export", params={"album_id": alb["id"]})
    wbe = load_workbook(io.BytesIO(rxe.content))
    s.check("экспорт с фильтром по альбому", wbe[wbe.sheetnames[0]].max_row
            < ws.max_row, f"{wbe[wbe.sheetnames[0]].max_row} < {ws.max_row}")

    # ------------------------------------------------------------------ #
    s.section("перезагрузка свода и права")
    rr1 = adm.post("/api/concrete/reload")
    s.status("POST /api/concrete/reload (админ)", rr1, 200)
    st1 = rr1.json()["stats"]
    s.eq("reload: конструкций", st1["structures"], COUNT_TOTAL)
    s.eq("reload: работ", st1["works"], WORKS_TOTAL)
    s.near("reload: объём", st1["volume"], VOLUME_TOTAL, 0.5)
    s.eq("reload идемпотентен — создано 0", st1["created"], 0)
    pr1 = st1.get("poured") or {}
    s.check("reload вернул пересчёт «уложено»",
            isinstance(pr1, dict) and pr1.get("structures") == COUNT_TOTAL
            and float(pr1.get("volume") or 0) > 0, str(pr1))
    b2 = mgr.get("/api/concrete").json()
    s.eq("после reload количество то же", b2["count"], COUNT_TOTAL)
    s.near("после reload объём тот же", b2["totals"]["volume"], VOLUME_TOTAL, 0.5)
    s.near("после reload «уложено» сохранено", b2["totals"]["poured"],
           float(mgr.get("/api/concrete/summary",
                                params={"by": "album"}).json()["totals"]["poured"]), 0.5)

    for label, cl in (("инженер", eng), ("прораб", pro)):
        code = cl.post("/api/concrete/reload").status_code
        s.eq(f"reload запрещён ({label}) — 403", code, 403)
    s.eq("recalc запрещён прорабу — 403", pro.post("/api/concrete/recalc").status_code, 403)
    s.eq("recalc разрешён инженеру — 200", eng.post("/api/concrete/recalc").status_code, 200)
    s.eq("прораб читает свод — 200", pro.get("/api/concrete", params={"limit": 1}).status_code,
         200)
    s.eq("менеджер читает свод — 200",
         s.client("manager").get("/api/concrete").status_code, 200)
    anon = s.client()   # без токена
    s.eq("без токена свод недоступен — 401", anon.get("/api/concrete").status_code, 401)
    s.eq("без токена recalc недоступен — 401/403",
         anon.post("/api/concrete/recalc").status_code in (401, 403), True)
    anon.close()

    for c in (pro, eng, adm, mgr):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s07_concrete", "Свод по бетону: конструкции, прогресс, экспорт"), body))
