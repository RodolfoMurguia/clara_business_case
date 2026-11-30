"""Pure functions for the dashboard pages. No web code: web.py only calls these.

The five review columns always come from review.py. Nothing here recomputes them.
"""
import csv
import io
import re
from collections import Counter
from decimal import Decimal
from urllib.parse import parse_qsl

import pandas as pd

from billpay import charts, config
from billpay.fmt import MONTHS, fmt_date, fmt_month, mask_supplier
from billpay.review import (
    QUARTER_FROM,
    QUARTER_UNTIL,
    RETENTION_STATES,
    STATE_RULES,
    build_review,
    contribution_3m_cents,
    coverage_periods,
    explain_state,
    first_uncovered_day,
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
        self.obligations = ByCompany(tables["obligations.csv"])
        self.coverage = ByCompany(tables["data_coverage.csv"])  # every status, for the timeline
        self.monthly = ByCompany(tables["monthly_economics.csv"])
        self.sessions = ByCompany(tables["matching_sessions.csv"])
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
        self.options = filter_options(self.rows)
        self.state_cards = state_cards(self.rows)
        self.lapsed_charts = lapsed_charts(self.rows, self.options)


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


# ---------- list: parameters, filters, order, pages ----------

# Default of every list parameter. Links leave out parameters that equal their default.
DEFAULTS = {
    "state": "ACTIVE", "size": "ALL", "erp": "ALL", "channel": "ALL", "provider": "ALL",
    "offer": "ALL", "th": config.DEFAULT_THRESHOLD, "focus": "0", "q": "",
    "sort": None, "dir": "desc", "page": 1,
}
SEARCH_MAX = 40


def filter_options(rows):
    """Values offered by the size, ERP, channel and provider filters (taken from the data)."""
    def distinct(field):
        return sorted({r[field] for r in rows if r[field]})

    return {
        "size": sorted(distinct("size"), key=_size_key),
        "erp": distinct("erp"),
        "channel": distinct("channel"),
        "provider": distinct("provider"),
    }


def _size_key(band):
    """Order employee bands by their first number: 1-10, 11-50, 51-250, 251+."""
    match = re.match(r"\d+", band)
    return (int(match.group()) if match else 10 ** 9, band)


def parse_list_params(query, options):
    """Read the list URL parameters. Anything invalid falls back to its default."""
    def choice(key, allowed):
        value = query.get(key)
        return value if value in allowed else DEFAULTS[key]

    params = {
        "state": choice("state", ["ALL"] + RETENTION_STATES),
        "size": choice("size", ["ALL"] + options["size"]),
        "erp": choice("erp", ["ALL"] + options["erp"]),
        "channel": choice("channel", ["ALL"] + options["channel"]),
        "provider": choice("provider", ["ALL"] + options["provider"]),
        "offer": choice("offer", ["ALL", "yes", "no"]),
        "focus": choice("focus", ["0", "1"]),
        "q": (query.get("q") or "").strip()[:SEARCH_MAX],
    }
    try:
        threshold = int(query.get("th"))
    except (TypeError, ValueError):
        threshold = None
    params["th"] = threshold if threshold in config.THRESHOLDS else DEFAULTS["th"]

    sort = query.get("sort")
    params["sort"] = sort if sort in SORT_FIELDS else None
    default_dir = "asc" if params["sort"] and SORT_FIELDS[params["sort"]][1] == "text" else "desc"
    params["dir"] = query.get("dir") if query.get("dir") in ("asc", "desc") else default_dir
    params["page"] = parse_page(query.get("page"))
    return params


def parse_page(text):
    try:
        return max(1, int(text))
    except (TypeError, ValueError):
        return 1


def in_focus(row, threshold):
    """ACTIVE company whose not-auto share (the review column) is at least the threshold."""
    share = row["not_auto_share"]
    return row["state"] == "ACTIVE" and share is not None and share >= threshold


def filter_rows(rows, params):
    """Apply the list filters. All filters must match."""
    threshold = Decimal(params["th"]) / 100
    needle = params["q"].lower()
    kept = []
    for r in rows:
        if params["state"] != "ALL" and r["state"] != params["state"]:
            continue
        if params["size"] != "ALL" and r["size"] != params["size"]:
            continue
        if params["erp"] != "ALL" and r["erp"] != params["erp"]:
            continue
        if params["channel"] != "ALL" and r["channel"] != params["channel"]:
            continue
        if params["provider"] != "ALL" and r["provider"] != params["provider"]:
            continue
        if params["offer"] == "yes" and not r["has_offer"]:
            continue
        if params["offer"] == "no" and r["has_offer"]:
            continue
        if needle and needle not in r["company_id"].lower():
            continue
        if params["focus"] == "1" and not in_focus(r, threshold):
            continue
        kept.append(r)
    return kept


def focus_summary(rows, threshold_percent):
    """Linking focus: ACTIVE companies whose not-auto share is at least the threshold.

    Always computed over all ACTIVE companies, whatever the table filters are.
    """
    threshold = Decimal(threshold_percent) / 100
    active = [r for r in rows if r["state"] == "ACTIVE"]
    group = [r for r in active if in_focus(r, threshold)]
    group_contribution = sum(r["contribution"] for r in group)
    active_contribution = sum(r["contribution"] for r in active)
    return {
        "threshold": threshold_percent,
        "companies": len(group),
        "contribution": group_contribution,
        "share_of_active_contribution": (
            Decimal(group_contribution) / Decimal(active_contribution) if active_contribution else None
        ),
        "not_auto_payments": sum(r["not_auto_count"] for r in group),
    }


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


def filtered_sorted_rows(data, query):
    """Rows matching the URL filters, in the URL order. Returns (rows, sanitized params)."""
    params = parse_list_params(query, data.options)
    rows = sort_rows(filter_rows(data.rows, params), params["sort"], params["dir"])
    return rows, params


def list_view(data, query):
    """Everything list.html needs."""
    rows, params = filtered_sorted_rows(data, query)
    page_rows, page, pages = paginate(rows, params["page"], config.LIST_PAGE_SIZE)
    params["page"] = page
    return {
        "params": params,
        "rows": page_rows,
        "total": len(rows),
        "page": page,
        "pages": pages,
        "columns": COLUMNS,
        "state_options": [(state, state) for state in RETENTION_STATES],
        "size_options": [(v, v) for v in data.options["size"]],
        "erp_options": [(v, v) for v in data.options["erp"]],
        "channel_options": [(v, v) for v in data.options["channel"]],
        "provider_options": [(v, v) for v in data.options["provider"]],
        "thresholds": config.THRESHOLDS,
        "focus": focus_summary(data.rows, params["th"]),
        "state_cards": data.state_cards,
        "lapsed_charts": data.lapsed_charts,
        "as_of": data.as_of,
    }


LIST_HEADER = [
    "company_id", "state", "size", "industry", "erp", "main_provider", "volume_apr_jun_mxn",
    "not_auto_count", "not_auto_share", "billpay_share", "contribution_apr_jun_mxn",
]


def list_csv(rows):
    """All given rows as plain CSV (dot decimals, no thousands separators), in the given order."""
    def plain(value):
        return "" if value is None else value

    return to_csv(LIST_HEADER, [
        [
            r["company_id"], r["state"], r["size"], r["industry"], r["erp"], plain(r["provider"]),
            "" if r["volume"] is None else format_money(r["volume"]),
            plain(r["not_auto_count"]), plain(r["not_auto_share"]), plain(r["billpay_share"]),
            format_money(r["contribution"]),
        ]
        for r in rows
    ])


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
    in_win = payments[in_window(payments["created_at"], window)]
    settled_win = in_win[in_win["status"] == "SETTLED"]
    return {
        "volume": volume_block(in_win, settled_win, window, company["activated_at"]),
        "how_they_pay": [
            ("Origin", distribution(settled_win, "origin")),
            ("Funding", distribution(settled_win, "funding")),
            ("Provider", distribution(settled_win, "provider")),
            ("Link status", distribution(settled_win, "link_status", order=LINK_STATUSES)),
        ],
        "obligations": obligations_block(data.obligations.get(company_id), window),
        "coverage": coverage_block(
            data.coverage.get(company_id), company["activated_at"], data.as_of,
            data.coverage_periods.get(company_id, []),
        ),
        "matching": matching_block(data.sessions.get(company_id), company["analytics_consent"] == "Y"),
        "economics": economics_rows(data.monthly.get(company_id)),
        "company": company,
        "row": row,
        "state_rule": STATE_RULES[row["state"]],
        "why": why,
        "window": window,
        "windows": [(key, label) for key, (label, _, _) in config.WINDOWS.items()],
        "fix": {"rows": page_rows, "total": len(fix_rows), "page": page, "pages": pages},
        "back_params": parse_list_params(parse_from(query.get("from")), data.options),
    }


def parse_from(text):
    """The list query string carried in ?from=... as a dict (the last value of each key wins)."""
    return dict(parse_qsl(text or "", keep_blank_values=True))


def company_fix_rows(data, company_id, query):
    """All payments to fix of a company in the selected window (for the CSV export), or None."""
    if company_id not in data.companies:
        return None
    return payments_to_fix(data.payments.get(company_id), parse_window(query.get("w")))


# ---------- detail blocks ----------

ONE_DAY = pd.Timedelta(days=1)
FUNDING_SERIES = [("OWN_FUNDS", "Own funds", "#4F46E5"), ("CREDIT_LINE", "Credit line", "#0EA5E9")]
OTHER_SERIES = ("OTHER", "Other", "#98A2B3")
LINK_STATUSES = ["AUTO", "MANUAL", "UNLINKED"]
CHANNELS = [("BILLPAY", "BillPay"), ("OUTSIDE", "Outside"), ("UNKNOWN", "Unknown channel"), ("", "Not known as paid")]


def period_buckets(window, first_day):
    """Empty chart buckets that cover the window: days, weeks or months (all of them, even without payments).

    Returns (first day, bucket kind, buckets). For 'all' the chart starts in the month of first_day.
    """
    kind = config.WINDOW_BUCKET[window]
    _, start, until = config.WINDOWS[window]
    last_day = until - ONE_DAY
    if start is None:
        start = first_day.normalize().replace(day=1)
    buckets = []
    if kind == "day":
        for i in range((last_day - start).days + 1):
            day = start + pd.Timedelta(days=i)
            buckets.append({"label": f"{day.day} {MONTHS[day.month - 1]}", "title": fmt_date(day), "values": {}})
    elif kind == "week":
        for i in range(-(-((last_day - start).days + 1) // 7)):
            first = start + pd.Timedelta(days=7 * i)
            last = min(first + pd.Timedelta(days=6), last_day)
            buckets.append({
                "label": f"{first.day} {MONTHS[first.month - 1]}",
                "title": f"Week {fmt_date(first)} – {fmt_date(last)}",
                "values": {},
            })
    else:
        month = start
        while month <= last_day:
            title = fmt_month(month)
            if (month.year, month.month) == (last_day.year, last_day.month):
                title += f" (through {fmt_date(last_day)})"
            buckets.append({"label": fmt_month(month), "title": title, "values": {}})
            month = month + pd.DateOffset(months=1)
    return start, kind, buckets


def bucket_index(created_at, start, kind):
    day = created_at.normalize()
    if kind == "day":
        return (day - start).days
    if kind == "week":
        return (day - start).days // 7
    return (created_at.year - start.year) * 12 + created_at.month - start.month


def volume_block(in_window_payments, settled, window, activated_at):
    """Volume per period stacked by funding, plus the summary figures. Rejected are counted apart."""
    first_day = min([activated_at] + list(settled["created_at"]))
    start, kind, buckets = period_buckets(window, first_day)
    known = {key for key, _, _ in FUNDING_SERIES}
    for created_at, funding, cents in zip(settled["created_at"], settled["funding"], settled["amount_mxn_cents"]):
        index = bucket_index(created_at, start, kind)
        if 0 <= index < len(buckets):
            key = funding if funding in known else "OTHER"
            values = buckets[index]["values"]
            values[key] = values.get(key, 0) + int(cents)
    count = len(settled)
    volume = int(settled["amount_mxn_cents"].sum())
    series = list(FUNDING_SERIES)
    if any("OTHER" in bucket["values"] for bucket in buckets):
        series.append(OTHER_SERIES)
    label = config.WINDOWS[window][0].lower()
    return {
        "summary": {
            "payments": count,
            "volume": volume,
            "avg_ticket": (volume * 2 + count) // (2 * count) if count else None,  # half up, in cents
            "fees": int(settled["fee_mxn_cents"].sum()),
            "rejected": int((in_window_payments["status"] == "REJECTED").sum()),
        },
        "chart": charts.stacked_bars(
            "volume", f"Settled payment volume by period, {label}, stacked by funding",
            buckets, series, "No settled payments in this period",
        ),
        "bucket_kind": {"day": "daily", "week": "weekly", "month": "monthly"}[kind],
    }


def distribution(settled, column, order=None):
    """Settled payments grouped by one column: count, amount and share of the amount."""
    counts, amounts = Counter(), Counter()
    for value, cents in zip(settled[column], settled["amount_mxn_cents"]):
        counts[value or "(blank)"] += 1
        amounts[value or "(blank)"] += int(cents)
    total = sum(amounts.values())
    values = order if order is not None else sorted(amounts, key=lambda v: (-amounts[v], v))
    return [
        {
            "value": value,
            "count": counts[value],
            "amount": amounts[value],
            "share": Decimal(amounts[value]) / Decimal(total) if total else None,
        }
        for value in values
    ]


def obligations_block(obligations, window):
    """Obligations issued in the window: totals by type, source and settlement channel, and the latest 25.

    Filtered by issue date. Government obligations have an issue date too, so one rule fits all.
    """
    rows = obligations[in_window(obligations["issued_at"], window)]

    def totals(values, amounts, labels):
        counts = Counter(values)
        money = Counter()
        for value, cents in zip(values, amounts):
            money[value] += int(cents)
        return [{"label": label, "count": counts.get(key, 0), "amount": money.get(key, 0)} for key, label in labels]

    cents = list(rows["amount_mxn_cents"])
    types = sorted(set(rows["obligation_type"]))
    sources = sorted(set(rows["source"]))
    known_channels = {key for key, _ in CHANNELS}
    other_channels = sorted(set(rows["settled_channel"]) - known_channels)
    channel_labels = CHANNELS + [(c, c) for c in other_channels]

    labels_for_channel = dict(channel_labels)
    recent = rows.sort_values(["issued_at", "obligation_id"], ascending=False).head(config.RECENT_OBLIGATIONS)
    return {
        "total": len(rows),
        "by_type": totals(list(rows["obligation_type"]), cents, [(t, t) for t in types]),
        "by_source": totals(list(rows["source"]), cents, [(s, s) for s in sources]),
        "by_channel": totals(list(rows["settled_channel"]), cents, channel_labels),
        "recent": [
            {
                "supplier": mask_supplier(r.supplier_id),
                "issued_at": r.issued_at,
                "due_at": r.due_at,
                "amount": int(r.amount_mxn_cents),
                "channel": labels_for_channel.get(r.settled_channel, r.settled_channel),
            }
            for r in recent.itertuples(index=False)
        ],
    }


def economics_rows(monthly):
    """Monthly economics of the company, one row per month in the file (no invented months)."""
    return [
        {
            "month": r.month,
            "settled_payments": int(r.settled_payments),
            "credit_funded": int(r.credit_funded_mxn_cents),
            "payment_fees": int(r.payment_fee_revenue_mxn_cents),
            "financing_fees": int(r.financing_fee_revenue_mxn_cents),
            "cost_of_funds": int(r.cost_of_funds_mxn_cents),
            "provider_cost": int(r.provider_cost_mxn_cents),
            "support_cost": int(r.support_cost_mxn_cents),
            "contribution": int(r.contribution_mxn_cents),
        }
        for r in monthly.sort_values("month").itertuples(index=False)
    ]


def matching_block(sessions, has_consent):
    """Manual matching time. Without analytics consent it is 'not measured', not zero."""
    if not has_consent:
        return {"measured": False}
    count = len(sessions)
    minutes = int(sessions["minutes"].sum())
    return {
        "measured": True,
        "sessions": count,
        "minutes": minutes,
        "mean": Decimal(minutes) / count if count else None,
        "linked": int(sessions["payments_linked"].sum()),
    }


def uncovered_ranges(periods, start, end):
    """Day ranges in [start, end] that no period covers (any status or source)."""
    gaps = []
    pointer = start
    for period in sorted(periods, key=lambda p: p["start"]):
        if period["start"] > pointer:
            gaps.append((pointer, period["start"] - ONE_DAY))
        pointer = max(pointer, period["end"] + ONE_DAY)
    if pointer <= end:
        gaps.append((pointer, end))
    return gaps


def coverage_block(coverage, activated_at, as_of, rule_periods):
    """Data-connection timeline, the periods behind it and the gaps with no record."""
    periods = [
        {"source": r.source, "start": r.period_start, "end": r.period_end, "status": r.status, "reason": r.reason}
        for r in coverage.sort_values("period_start").itertuples(index=False)
    ]
    start = min([activated_at.normalize()] + [p["start"] for p in periods])
    lanes = []
    for source in dict.fromkeys(p["source"] for p in periods):  # first-seen order
        lanes.append({"label": source, "periods": [p for p in periods if p["source"] == source]})
    gap = first_uncovered_day(rule_periods)
    return {
        "periods": periods,
        "gaps": uncovered_ranges(periods, start, as_of),
        "rule_text": (
            "Every day of Apr–Jun 2026 is inside a COMPLETE period."
            if gap is None
            else f"First day of Apr–Jun 2026 not inside a COMPLETE period: {fmt_date(gap)}."
        ),
        "chart": charts.coverage_timeline(
            "coverage", "Data connection timeline by source", lanes, start, as_of, QUARTER_FROM, QUARTER_UNTIL,
        ),
    }


# ---------- retention (list page) ----------

def state_cards(rows):
    """One card per retention state: count, share of all companies and the rule."""
    counts = Counter(r["state"] for r in rows)
    total = len(rows)
    return [
        {
            "state": state,
            "count": counts.get(state, 0),
            "share": Decimal(counts.get(state, 0)) / total if total else None,
            "rule": STATE_RULES[state],
        }
        for state in RETENTION_STATES
    ]


def lapsed_rates(rows, options):
    """LAPSED / (companies that are not IMMATURE), by size and with/without an offer.

    Returns two lists of (label, numerator, denominator).
    """
    def rate(label, group):
        mature = [r for r in group if r["state"] != "IMMATURE"]
        return (label, sum(1 for r in mature if r["state"] == "LAPSED"), len(mature))

    by_size = [rate(size, [r for r in rows if r["size"] == size]) for size in options["size"]]
    by_offer = [
        rate("With offer", [r for r in rows if r["has_offer"]]),
        rate("Without offer", [r for r in rows if not r["has_offer"]]),
    ]
    return by_size, by_offer


def lapsed_charts(rows, options):
    by_size, by_offer = lapsed_rates(rows, options)
    return {
        "size": charts.hbar_chart("lapsed-size", "LAPSED among non-IMMATURE companies, by size", by_size),
        "offer": charts.hbar_chart("lapsed-offer", "LAPSED among non-IMMATURE companies, with and without an offer", by_offer),
    }
