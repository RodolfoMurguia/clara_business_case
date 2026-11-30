"""FastAPI routes. They read the URL, call billpay.metrics and render templates.

No business logic lives here.
"""
import os
import re
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from billpay import fmt, metrics

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")


def static_version():
    """Changes whenever a static file changes, so browsers reload CSS and JS after an update."""
    return str(int(max(os.path.getmtime(os.path.join(STATIC_DIR, f)) for f in os.listdir(STATIC_DIR))))


def list_pairs(params):
    """The list parameters that differ from their default, in a stable order.

    The sort direction is kept whenever a sort column is set (its default depends on the column).
    """
    pairs = []
    for key, default in metrics.DEFAULTS.items():
        value = params.get(key)
        if value is None:
            continue
        if key == "dir":
            if params.get("sort") is not None:
                pairs.append((key, value))
        elif value != default:
            pairs.append((key, value))
    return pairs


def list_url(params, **changes):
    """URL of the list page with the current parameters, changed by `changes`.

    A change set to None removes that parameter (it goes back to its default).
    """
    merged = dict(params)
    merged.update(changes)
    return "/?" + urlencode(list_pairs(merged))


def export_url(params):
    """CSV export of the current filters and order: every page, not just the visible one."""
    return "/export.csv?" + urlencode(list_pairs(dict(params, page=1)))


def company_url(company_id, list_params=None, **extra):
    """URL of a company page. list_params (the list's parameters) ride along as ?from=...
    so the Back link can restore the same filters. Extra values set to None are dropped."""
    query = [(key, value) for key, value in extra.items() if value is not None]
    if list_params is not None:
        query.append(("from", urlencode(list_pairs(list_params))))
    url = "/company/" + quote(company_id, safe="")
    return url + ("?" + urlencode(query) if query else "")


def fix_csv_url(company_id, window):
    return "/company/" + quote(company_id, safe="") + "/fix.csv?" + urlencode({"w": window})


def create_app(data):
    # The automatic API docs pages load their assets from a CDN, so they are turned off.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))
    templates.env.filters.update({
        "date": fmt.fmt_date,
        "int": fmt.fmt_int,
        "mxn": fmt.fmt_mxn,
        "mxn_full": fmt.fmt_mxn_full,
        "compact": fmt.fmt_compact_mxn,
        "pct": fmt.fmt_pct,
        "label": fmt.fmt_label,
    })
    templates.env.globals.update({"as_of": data.as_of, "list_url": list_url, "export_url": export_url, "company_url": company_url, "DEFAULTS": metrics.DEFAULTS, "fix_csv_url": fix_csv_url, "static_version": static_version, "EMPTY": fmt.EMPTY})

    @app.get("/")
    def list_page(request: Request):
        view = metrics.list_view(data, request.query_params)
        return templates.TemplateResponse(request, "list.html", {"view": view})

    @app.get("/export.csv")
    def list_export(request: Request):
        rows, _ = metrics.filtered_sorted_rows(data, request.query_params)
        return Response(
            metrics.list_csv(rows),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="company_list.csv"'},
        )

    @app.get("/company/{company_id}")
    def company_page(request: Request, company_id: str):
        view = metrics.company_detail(data, company_id, request.query_params)
        if view is None:
            return templates.TemplateResponse(request, "404.html", {}, status_code=404)
        return templates.TemplateResponse(request, "company.html", {"view": view})

    @app.get("/company/{company_id}/fix.csv")
    def company_fix_export(request: Request, company_id: str):
        rows = metrics.company_fix_rows(data, company_id, request.query_params)
        if rows is None:
            return templates.TemplateResponse(request, "404.html", {}, status_code=404)
        filename = re.sub(r"[^A-Za-z0-9_-]", "_", company_id) + "_payments_to_fix.csv"
        return Response(
            metrics.fix_csv(rows),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.exception_handler(StarletteHTTPException)
    def http_error(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return templates.TemplateResponse(request, "404.html", {}, status_code=404)
        return PlainTextResponse(str(exc.detail), status_code=exc.status_code)

    return app
