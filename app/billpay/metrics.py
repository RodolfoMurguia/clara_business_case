"""Pure functions for the dashboard pages. No web code: web.py only calls these.

The five review columns always come from review.py. Nothing here recomputes them.
"""
import csv
import io
from collections import Counter
from decimal import Decimal
from urllib.parse import parse_qsl

import pandas as pd

from billpay import config
from billpay.review import (
    QUARTER_FROM,
    QUARTER_UNTIL,
    RETENTION_STATES,
    STATE_RULES,
    build_review,
    contribution_3m_cents,
    coverage_periods,
    explain_state,
    format_money,
    not_auto_counts_3m,
    payment_link_status,
    quarter_due_months,
)

# Table columns: (sort key, header, row field, kind). kind "num" sorts high to low first.
COLUMNS = [
    ("company", "Company", "company_id", "text"),
    ("state", "State", "state", "text"),
    ("size", "Size", "size", "text"),
    ("industry", "Industry", "industry", "text"),
    ("erp", "ERP", "erp", "text"),
    ("provider", "Main provider", "provider", "text"),
    ("volume", "Volume Apr–Jun", "volume", "num"),
    ("not_auto", "Not auto (count)", "not_auto_count", "num"),
    ("not_auto_pct", "Not auto (%)", "not_auto_share", "num"),
    ("billpay", "BillPay share", "billpay_share", "num"),
    ("contribution", "Contribution Apr–Jun", "contribution", "num"),
]
SORT_FIELDS = {key: (field, kind) for key, _, field, kind in COLUMNS}

# Default order: "who to call first".
DEFAULT_SORT = [("not_auto_count", "desc"), ("contribution", "desc")]


class ByCompany:
    """A table split by company_id. get() returns an empty table for unknown companies."""

    def __init__(self, df):
        self._groups = {company_id: group for company_id, group in df.groupby("company_id")}
        self._empty = df.iloc[0:0]

    def get(self, company_id):
        return self._groups.get(company_id, self._empty)


class Data:
    """Everything the pages need, built once at startup from the loaded tables."""

    def __init__(self, tables):
        payments = tables["payments.csv"].copy()
        payments["link_status"] = payment_link_status(payments, tables["payment_allocations.csv"])
        review_rows = build_review(tables)
        contribution = contribution_3m_cents(tables["monthly_economics.csv"])
        not_auto = not_auto_counts_3m(payments, tables["payment_allocations.csv"])
        quarter = quarter_payment_stats(payments)

        self.as_of = config.DATA_UNTIL - pd.Timedelta(days=1)
        self.payments = ByCompany(payments)
        self.coverage_periods = coverage_periods(tables["data_coverage.csv"])  # COMPLETE, rule input
        self.due_months = quarter_due_months(tables["obligations.csv"])
        self.companies = {c["company_id"]: c for c in tables["companies.csv"].to_dict("records")}
        self.rows = [
            build_row(
                review,
                self.companies[review["company_id"]],
                contribution.get(review["company_id"], 0),
                not_auto.get(review["company_id"]),
                quarter.get(review["company_id"]),
            )
            for review in review_rows
        ]
        self.row_by_id = {row["company_id"]: row for row in self.rows}


def quarter_payment_stats(payments):
    """company_id -> {'volume': cents, 'providers': Counter} for SETTLED payments in Apr–Jun."""
    created = payments["created_at"]
    rows = payments[
        (payments["status"] == "SETTLED") & created.ge(QUARTER_FROM) & created.lt(QUARTER_UNTIL)
    ]
    stats = {}
    for company_id, provider, cents in zip(rows["company_id"], rows["provider"], rows["amount_mxn_cents"]):
        entry = stats.setdefault(company_id, {"volume": 0, "providers": Counter()})
        entry["volume"] += int(cents)
        entry["providers"][provider] += 1
    return stats


def main_provider(providers):
    """Provider with the most settled payments; a tie for first place is 'Mixed'."""
    ranked = providers.most_common()
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return "Mixed"
    return ranked[0][0]


def build_row(review, company, contribution_cents, not_auto, quarter):
    """One table row. Empty values are None, never 0."""
    unmatched, total = not_auto if not_auto else (0, 0)
    return {
        "company_id": review["company_id"],
        "state": review["retention_state"],
        "size": company["employee_band"],
        "industry": company["industry"],
        "erp": company["erp_type"],
        "channel": company["acquisition_channel"],
        "has_offer": company["offer_code"] != "",
        "provider": main_provider(quarter["providers"]) if quarter else None,
        "volume": quarter["volume"] if quarter else None,
        "not_auto_count": unmatched if total else None,
        "not_auto_total": total,
        "not_auto_share": share_or_none(review["not_auto_matched_share_3m"]),
        "billpay_share": share_or_none(review["billpay_share_3m"]),
        "contribution": contribution_cents,
    }


def share_or_none(text):
    return Decimal(text) if text else None


# ---------- list: parameters, order, pages ----------

def parse_list_params(query):
    """Read the list URL parameters. Anything invalid falls back to its default."""
    state = query.get("state")
    if state != "ALL" and state not in RETENTION_STATES:
        state = "ACTIVE"
    sort = query.get("sort")
    if sort not in SORT_FIELDS:
        sort = None
    default_dir = "asc" if sort and SORT_FIELDS[sort][1] == "text" else "desc"
    direction = query.get("dir") if query.get("dir") in ("asc", "desc") else default_dir
    return {"state": state, "sort": sort, "dir": direction, "page": parse_page(query.get("page"))}


def parse_page(text):
    try:
        return max(1, int(text))
    except (TypeError, ValueError):
        return 1


def sort_rows(rows, sort, direction):
    """Order rows. sort=None gives the default order. Empty values always go last."""
    if sort is None:
        keys = DEFAULT_SORT
    else:
        keys = [(SORT_FIELDS[sort][0], direction)]
    ordered = sorted(rows, key=lambda r: r["company_id"])
    for field, key_direction in reversed(keys):  # last key first; each pass is stable
        present = [r for r in ordered if r[field] is not None]
        missing = [r for r in ordered if r[field] is None]
        present.sort(key=lambda r: _sort_value(r[field]), reverse=(key_direction == "desc"))
        ordered = present + missing
    return ordered


def _sort_value(value):
    return value.lower() if isinstance(value, str) else value


def paginate(rows, page, size):
    """Return (rows of the page, page used, number of pages). The page is clamped."""
    pages = max(1, -(-len(rows) // size))
    page = min(max(1, page), pages)
    return rows[(page - 1) * size: page * size], page, pages


def list_view(data, query):
    """Everything list.html needs."""
    params = parse_list_params(query)
    rows = [r for r in data.rows if params["state"] == "ALL" or r["state"] == params["state"]]
    rows = sort_rows(rows, params["sort"], params["dir"])
    page_rows, page, pages = paginate(rows, params["page"], config.LIST_PAGE_SIZE)
    params["page"] = page
    return {
        "params": params,
        "rows": page_rows,
        "total": len(rows),
        "page": page,
        "pages": pages,
        "columns": COLUMNS,
        "states": RETENTION_STATES,
        "as_of": data.as_of,
    }


# ---------- time windows ----------

def parse_window(text):
    return text if text in config.WINDOWS else config.DEFAULT_WINDOW


def in_window(dates, key):
    """Boolean mask of a datetime Series: inside the window, end exclusive (through 5 Jul 23:59:59)."""
    _, start, until = config.WINDOWS[key]
    mask = dates.lt(until)
    if start is not None:
        mask = mask & dates.ge(start)
    return mask


# ---------- company detail ----------

def to_csv(header, rows):
    """CSV text with plain values: dot decimals, no thousands separators."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


FIX_HEADER = ["payment_id", "created_at", "amount_mxn", "origin", "provider", "batch_id", "status", "link_status"]


def payments_to_fix(payments, window):
    """SETTLED payments in the window that are not auto-linked (MANUAL or UNLINKED).

    UNLINKED first, then larger amounts first.
    """
    rows = payments[
        (payments["status"] == "SETTLED")
        & (payments["link_status"] != "AUTO")
        & in_window(payments["created_at"], window)
    ]
    fix = [
        {
            "payment_id": r.payment_id,
            "created_at": r.created_at,
            "amount": int(r.amount_mxn_cents),
            "origin": r.origin,
            "provider": r.provider,
            "batch_id": r.batch_id or None,
            "status": r.status,
            "link_status": r.link_status,
        }
        for r in rows.itertuples(index=False)
    ]
    fix.sort(key=lambda r: (r["link_status"] != "UNLINKED", -r["amount"], r["payment_id"]))
    return fix


def fix_csv(rows):
    return to_csv(FIX_HEADER, [
        [
            r["payment_id"], r["created_at"].strftime("%Y-%m-%d %H:%M:%S"), format_money(r["amount"]),
            r["origin"], r["provider"], r["batch_id"] or "", r["status"], r["link_status"],
        ]
        for r in rows
    ])


def company_detail(data, company_id, query):
    """Everything company.html needs, or None for an unknown company."""
    company = data.companies.get(company_id)
    if company is None:
        return None
    row = data.row_by_id[company_id]
    payments = data.payments.get(company_id)
    window = parse_window(query.get("w"))

    settled = payments[payments["status"] == "SETTLED"]
    why = explain_state(
        row["state"],
        company["activated_at"],
        list(settled["created_at"]),
        data.coverage_periods.get(company_id, []),
        data.due_months.get(company_id, set()),
    )
    fix_rows = payments_to_fix(payments, window)
    page_rows, page, pages = paginate(fix_rows, parse_page(query.get("fp")), config.DETAIL_PAGE_SIZE)
    return {
        "company": company,
        "row": row,
        "state_rule": STATE_RULES[row["state"]],
        "why": why,
        "window": window,
        "windows": [(key, label) for key, (label, _, _) in config.WINDOWS.items()],
        "fix": {"rows": page_rows, "total": len(fix_rows), "page": page, "pages": pages},
        "back_params": parse_list_params(parse_from(query.get("from"))),
    }


def parse_from(text):
    """The list query string carried in ?from=... as a dict (the last value of each key wins)."""
    return dict(parse_qsl(text or "", keep_blank_values=True))


def company_fix_rows(data, company_id, query):
    """All payments to fix of a company in the selected window (for the CSV export), or None."""
    if company_id not in data.companies:
        return None
    return payments_to_fix(data.payments.get(company_id), parse_window(query.get("w")))
