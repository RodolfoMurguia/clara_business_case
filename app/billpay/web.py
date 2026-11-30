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


def list_url(params, **changes):
    """URL of the list page with the current parameters, changed by `changes`.

    A change set to None removes that parameter.
    """
    merged = dict(params)
    merged.update(changes)
    pairs = [(key, value) for key, value in merged.items() if value is not None]
    return "/?" + urlencode(pairs)


def company_url(company_id, list_params=None, **extra):
    """URL of a company page. list_params (the list's parameters) ride along as ?from=...
    so the Back link can restore the same filters. Extra values set to None are dropped."""
    query = [(key, value) for key, value in extra.items() if value is not None]
    if list_params is not None:
        carried = urlencode([(k, v) for k, v in list_params.items() if v is not None])
        query.append(("from", carried))
    url = "/company/" + quote(company_id, safe="")
    return url + ("?" + urlencode(query) if query else "")


def fix_csv_url(company_id, window):
    return "/company/" + quote(company_id, safe="") + "/fix.csv?" + urlencode({"w": window})


def create_app(data):
    # The automatic API docs pages load their assets from a CDN, so they are turned off.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))
    templates.env.filters.update({
        "date": fmt.fmt_date,
        "int": fmt.fmt_int,
        "mxn": fmt.fmt_mxn,
        "mxn_full": fmt.fmt_mxn_full,
        "compact": fmt.fmt_compact_mxn,
        "pct": fmt.fmt_pct,
    })
    templates.env.globals.update({"as_of": data.as_of, "list_url": list_url, "company_url": company_url, "fix_csv_url": fix_csv_url, "EMPTY": fmt.EMPTY})

    @app.get("/")
    def list_page(request: Request):
        view = metrics.list_view(data, request.query_params)
        return templates.TemplateResponse(request, "list.html", {"view": view})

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
