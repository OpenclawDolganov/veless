"""The API operations that load an explicitly opened native screen."""
from .models import AccessRole
from .page_mode_upgrade import normalize_page_modes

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


def has_page_read(db, user, request):
    route = getattr(request.scope.get("route"), "path", "")
    prefix = "/api/v1" if route.startswith("/api/v1/") else "/api"
    path = route.removeprefix(prefix)
    # Report execution produces a preview only. Template and schedule writes are separate actions.
    preview = request.method == "POST" and path == "/reports-center/{code}/run"
    if request.method != "GET" and not preview:
        return False
    pages = ["/reports-center"] if preview else [page for page, paths in PAGE_READS.items() if path in paths]
    if not pages:
        return False
    role = db.get(AccessRole, user.role)
    rules = normalize_page_modes(role.page_modes) if role and not role.is_deleted else {}
    return any(rules.get(page) == "menu" for page in pages)
