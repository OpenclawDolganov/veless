"""The API operations that load an explicitly opened native screen."""

PAGE_READS = {
    "/dashboard": ("/dashboard", "/dashboard/reporting", "/dashboard/overdue"),
    "/progress": ("/dashboard/progress", "/plans", "/reports-center/list"),
    "/daily-report": ("/daily-report", "/daily-report/history"),
    "/reports": ("/reports", "/reports/{rid}", "/reports/{rid}/timeline",
                 "/reports/{rid}/signature-history", "/reports/{rid}/catalog",
                 "/reports/{rid}/shift.xlsx", "/reports/{rid}/full.xlsx",
                 "/reports/{rid}/machinery.xlsx", "/reports/{rid}/timesheet.xlsx", "/reports/{rid}/print"),
    "/facts": ("/facts", "/facts/{fid}"),
    "/headcount": ("/headcount", "/headcount/summary", "/headcount/export", "/headcount/print"),
    "/daily-headcount": ("/headcount/daily-dashboard",),
    "/timesheet": ("/headcount/timesheet", "/headcount/timesheet/export"),
    "/structure": ("/sites", "/sites/{sid}", "/object-tree", "/work-places", "/work-places/albums",
                   "/work-places/albums/{aid}", "/work-places/constructions"),
    "/concrete": ("/concrete", "/concrete/summary", "/concrete/export"),
    "/rebar": ("/rebar/kpi", "/rebar/albums", "/rebar/positions", "/rebar/positions/{pid}",
               "/rebar/materials", "/rebar/facets", "/rebar/export", "/rebar/shop/kpi",
               "/rebar/shop/dynamics", "/rebar/shop/progress", "/rebar/shop/progress.xlsx",
               "/rebar/shop/records", "/rebar/shop/records/{rid}", "/rebar/shop/export",
               "/rebar/stock/kpi", "/rebar/stock/facets", "/rebar/stock/cuts/{cut}",
               "/rebar/stock/detail", "/rebar/stock/export"),
    "/shop/my-day": ("/rebar/shop/my-day", "/rebar/shop/progress.xlsx"),
    "/reports-center": ("/reports-center/list", "/reports-center/columns", "/reports-center/templates",
                        "/reports-center/schedules", "/reports-center/deliveries", "/reports-center/{code}/export"),
    "/refs": ("/refs/catalog", "/refs/{resource}"),
    "/import": ("/imports/resources", "/imports/template", "/imports/history", "/imports/history/sites", "/work-places"),
    "/users": ("/users",),
    "/audit": ("/audit",),
    "/phase2": ("/phase2",),
}


def request_page_path(request):
    route = getattr(request.scope.get("route"), "path", "")
    prefix = "/api/v1" if route.startswith("/api/v1/") else "/api"
    return route.removeprefix(prefix)


def has_page_read(rules, request, path):
    # Report execution produces a preview only. Template and schedule writes are separate actions.
    preview = request.method == "POST" and path == "/reports-center/{code}/run"
    if request.method != "GET" and not preview:
        return False
    pages = ["/reports-center"] if preview else [page for page, paths in PAGE_READS.items() if path in paths]
    if not pages:
        return False
    return any(rules.get(page) == "menu" for page in pages)


# A configurable foreman gets the operations of the opened work screens.
# Office review, admin operations and unrelated endpoints are deliberately absent.
FOREMAN_REPORT_EDITS = {
    "POST": ("/reports/rollcall", "/reports/{rid}/rollcall", "/reports/{rid}/rollcall/copy-yesterday",
             "/reports/{rid}/rollcall/confirm", "/reports/{rid}/work-items", "/reports/{rid}/machinery",
             "/reports/{rid}/materials", "/reports/{rid}/sign", "/reports/{rid}/submit"),
    "PATCH": ("/reports/{rid}", "/reports/{rid}/rollcall/{rcid}", "/reports/{rid}/work-items/{iid}",
              "/reports/{rid}/machinery/{mid}", "/reports/{rid}/timesheet"),
    "DELETE": ("/reports/{rid}/rollcall/{rcid}", "/reports/{rid}/work-items/{iid}",
               "/reports/{rid}/machinery/{mid}", "/reports/{rid}/materials/{mid}"),
}
FOREMAN_SHOP_EDITS = {
    "POST": ("/rebar/shop/records",),
    "PATCH": ("/rebar/shop/records/{rid}",),
    "DELETE": ("/rebar/shop/records/{rid}",),
}
FOREMAN_REPORT_SUPPORT = tuple(path for path in PAGE_READS["/reports"] if path != "/reports") + (
    "/weather/auto", "/reports/{rid}/catalog-translations/{language}",
    "/reports/{rid}/constructions/{cid}/rebar", "/rebar/shop/positions-search",
)


WORK_LOOKUPS = ("/sections", "/work-places/albums", "/zones", "/sites", "/projects", "/contracts", "/workers/search")
WORK_REFERENCES = ("workers", "work-types", "units", "machinery", "materials", "material-types",
                   "specialities", "positions", "organizations")


def has_foreman_operation(rules, request, path):
    method = request.method
    if method == "GET" and any(rules.get(page) == "menu" for page in ("/daily-report", "/facts")):
        if path in WORK_LOOKUPS or (path == "/refs/{resource}" and request.path_params.get("resource") in WORK_REFERENCES):
            return True
        if path == "/object-tree" and request.query_params.getlist("with_stats") == ["false"]:
            return True
    if rules.get("/daily-report") == "menu":
        if path in FOREMAN_REPORT_EDITS.get(method, ()):
            return True
        if method == "GET" and path in FOREMAN_REPORT_SUPPORT:
            return True
    if rules.get("/shop/my-day") == "menu" or rules.get("/rebar") == "menu":
        if path in FOREMAN_SHOP_EDITS.get(method, ()) or (method == "GET" and path == "/rebar/shop/positions-search"):
            return True
    if rules.get("/facts") == "menu":
        return (method == "POST" and path == "/facts") or (
            method in ("PATCH", "DELETE") and path == "/facts/{fid}")
    return False


def has_base_role_operation(base_role, rules, request, path):
    """Authorize APIs needed by open pages; endpoint role and ownership checks still apply."""
    if not base_role:
        return False
    method = request.method
    if path.startswith("/auth/notifications"):
        return True  # Each notification endpoint checks ownership.
    if path in ("/meta",):
        return True
    if path.startswith("/admin/access") or path.startswith("/admin/pages"):
        return base_role == "admin"
    if path.startswith("/assistant/"):
        if path in ("/assistant/prefs", "/assistant/reminders", "/assistant/reminders/{rid}/ack"):
            return True
        if path in ("/assistant/briefing", "/assistant/feedback"):
            return bool(any(mode == "menu" for mode in rules.values()))
        if path in ("/assistant/draft",):
            return any(rules.get(p) == "menu" for p in ("/daily-report", "/reports"))
        # Aggregated Q&A reads project-wide data, so each source must be open.
        if path in ("/assistant/ask", "/assistant/chat"):
            return all(rules.get(p) == "menu" for p in ("/dashboard", "/reports", "/rebar"))
        return base_role == "admin" and path in ("/assistant/reminders/run", "/assistant/reminders/stats")
    if method == "GET" and has_page_read(rules, request, path):
        return True
    if method == "POST" and path == "/reports-center/{code}/run":
        return rules.get("/reports-center") == "menu"
    if base_role == "foreman" and has_foreman_operation(rules, request, path):
        return True
    if method == "POST" and path == "/facts/sync":
        return any(rules.get(page) == "menu" for page in ("/facts", "/shop/my-day", "/rebar"))
    if (path in WORK_LOOKUPS or path == "/object-tree"
            or (path == "/refs/{resource}" and request.path_params.get("resource") in WORK_REFERENCES)):
        if method == "GET":
            return any(rules.get(page) == "menu" for page in
                       ("/daily-report", "/facts", "/structure", "/refs", "/import", "/users", "/progress"))
    if path.startswith("/daily-report") or path.startswith("/weather"):
        return rules.get("/daily-report") == "menu"
    if path == "/reports" or path.startswith("/reports/"):
        if base_role == "foreman" and method != "GET":
            return False  # Foreman edits require the daily report page above.
        if path == "/reports/{rid}/verify":
            return any(rules.get(page) == "menu" for page in ("/reports", "/dashboard"))
        return any(rules.get(page) == "menu" for page in ("/reports", "/daily-report"))
    families = (
        (("/facts",), ("/facts",)),
        (("/plans",), ("/progress",)),
        (("/work-places", "/object-tree", "/sites", "/zones"), ("/structure",)),
        (("/refs", "/workers"), ("/refs",)),
        (("/imports",), ("/import",)),
        (("/rebar/shop",), ("/shop/my-day", "/rebar")),
        (("/rebar",), ("/rebar",)),
        (("/concrete",), ("/concrete",)),
        (("/reports-center",), ("/reports-center",)),
        (("/users",), ("/users",)),
        (("/audit",), ("/audit",)),
    )
    for prefixes, pages in families:
        if any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes):
            return any(rules.get(page) == "menu" for page in pages)
    return False
