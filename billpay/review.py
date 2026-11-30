"""Review rules for company_review.csv.

Each output column has its own function. These functions only compute: they do not
read or write files.

Conventions:
- Date windows are half-open [start, until). "Through day X" is written as until = X + 1 day.
- Money is summed in integer cents. Shares are rounded half-up to 3 decimals.
- Timestamps have no timezone in the files; they are read as Mexico City local time.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd

from billpay.fmt import MONTHS, fmt_date

RETENTION_STATES = ["IMMATURE", "ACTIVE", "INSUFFICIENT_DATA", "NOT_DUE", "LAPSED"]

# NOT_DUE when fewer than this many of April, May and June 2026 have a due obligation.
MIN_MONTHS_WITH_DUE = 2

IMMATURE_IF_ACTIVATED_FROM = pd.Timestamp("2026-01-08 00:00:00")
ACTIVE_FROM = pd.Timestamp("2026-05-01 00:00:00")
ACTIVE_UNTIL = pd.Timestamp("2026-07-06 00:00:00")  # all of 2026-07-05 counts
QUARTER_FROM = pd.Timestamp("2026-04-01 00:00:00")  # the 3-month window: Apr 1 to Jun 30, 2026
QUARTER_UNTIL = pd.Timestamp("2026-07-01 00:00:00")

ONE_DAY = pd.Timedelta(days=1)
SHARE_QUANTUM = Decimal("0.001")
MONEY_QUANTUM = Decimal("0.01")


def build_review(tables):
    """Return one dict per company in companies.csv, in file order."""
    payments = tables["payments.csv"]
    obligations = tables["obligations.csv"]
    active = active_companies(payments)
    coverage = coverage_periods(tables["data_coverage.csv"])
    due_months = quarter_due_months(obligations)
    billpay = billpay_share_3m(obligations)
    not_auto = not_auto_matched_share_3m(payments, tables["payment_allocations.csv"])
    contribution = contribution_3m_cents(tables["monthly_economics.csv"])

    rows = []
    for company in tables["companies.csv"].itertuples(index=False):
        cid = company.company_id
        state = retention_state(
            company.activated_at,
            cid in active,
            window_is_covered(coverage.get(cid, [])),
            len(due_months.get(cid, set())),
        )
        rows.append({
            "company_id": cid,
            "retention_state": state,
            "billpay_share_3m": billpay.get(cid, ""),
            "not_auto_matched_share_3m": not_auto.get(cid, ""),
            "contribution_3m_mxn": format_money(contribution.get(cid, 0)),
        })
    return rows


def retention_state(activated_at, has_recent_settled_payment, covered, due_month_count):
    """First matching rule wins, in this order."""
    if activated_at >= IMMATURE_IF_ACTIVATED_FROM:
        return "IMMATURE"
    if has_recent_settled_payment:
        return "ACTIVE"
    if not covered:
        return "INSUFFICIENT_DATA"
    if due_month_count < MIN_MONTHS_WITH_DUE:
        return "NOT_DUE"
    return "LAPSED"


# One line per state, shown as a tooltip. Keep in step with retention_state() above.
STATE_RULES = {
    "IMMATURE": "Activated on or after 8 Jan 2026, so too new to judge.",
    "ACTIVE": "At least one settled payment created from 1 May to 5 Jul 2026.",
    "INSUFFICIENT_DATA": "Some day from 1 Apr to 30 Jun 2026 is not inside a COMPLETE data-coverage period.",
    "NOT_DUE": "Fewer than two of Apr, May and Jun 2026 have an obligation due.",
    "LAPSED": "Everything else: mature, no recent settled payment, data complete, obligations due.",
}


def explain_state(state, activated_at, settled_dates, periods, due_months):
    """One sentence saying why a company has `state`, built from the facts the rules use.

    settled_dates: creation dates of the company's SETTLED payments (any date).
    periods: its COMPLETE coverage periods. due_months: {(year, month)} with a due obligation.
    """
    cutoff = fmt_date(IMMATURE_IF_ACTIVATED_FROM)
    since = fmt_date(ACTIVE_FROM)
    if state == "IMMATURE":
        parts = [f"activated on {fmt_date(activated_at)}, on or after {cutoff}"]
    else:
        parts = [f"activated before {cutoff}"]
        recent = [d for d in settled_dates if ACTIVE_FROM <= d < ACTIVE_UNTIL]
        if state == "ACTIVE":
            parts.append(f"{len(recent)} settled payment{'' if len(recent) == 1 else 's'} since {since}")
        else:
            parts.append(f"no settled payment since {since}")
            gap = first_uncovered_day(periods)
            if state == "INSUFFICIENT_DATA":
                where = f", first uncovered day {fmt_date(gap)}" if gap is not None else ""
                parts.append(f"data coverage is not complete for Apr–Jun 2026{where}")
            else:
                names = ", ".join(MONTHS[month - 1] for _, month in sorted(due_months))
                parts.append("coverage complete Apr–Jun")
                parts.append(f"obligations due in {len(due_months)} of 3 months" + (f" ({names})" if names else ""))
    sentence = f"{state}: " + ", ".join(parts) + "."
    if settled_dates:
        return sentence + f" Last settled payment: {fmt_date(max(settled_dates))}."
    return sentence + " No settled payment on record."


def first_uncovered_day(periods, start=QUARTER_FROM, until=QUARTER_UNTIL):
    """First day in [start, until) not inside any period, or None if all are covered.

    periods: list of (first_day, last_day) pairs, both inclusive. Contiguous or
    overlapping periods join into one block; a gap of at least one day breaks it.
    """
    pointer = start  # first day not yet known to be covered
    for first, last in sorted(periods):
        if first > pointer:
            break  # nothing covers `pointer`, so there is a gap
        pointer = max(pointer, last + ONE_DAY)
    return pointer if pointer < until else None


def window_is_covered(periods, start=QUARTER_FROM, until=QUARTER_UNTIL):
    """True if every day in [start, until) lies inside one of the periods."""
    return first_uncovered_day(periods, start, until) is None


def active_companies(payments):
    """Companies with a SETTLED payment created in [ACTIVE_FROM, ACTIVE_UNTIL)."""
    created = payments["created_at"]
    mask = (
        (payments["status"] == "SETTLED")
        & created.ge(ACTIVE_FROM)
        & created.lt(ACTIVE_UNTIL)
    )
    return set(payments.loc[mask, "company_id"])


def coverage_periods(coverage):
    """company_id -> list of (period_start, period_end) for COMPLETE periods of any source."""
    periods = defaultdict(list)
    complete = coverage[coverage["status"] == "COMPLETE"]
    for row in complete.itertuples(index=False):
        periods[row.company_id].append((row.period_start, row.period_end))
    return periods


def quarter_due_months(obligations):
    """company_id -> set of (year, month) in which it has an obligation due in the window."""
    due = obligations["due_at"]
    in_window = obligations[due.ge(QUARTER_FROM) & due.lt(QUARTER_UNTIL)]
    months = defaultdict(set)
    for row in in_window.itertuples(index=False):
        months[row.company_id].add((row.due_at.year, row.due_at.month))
    return months


def billpay_share_3m(obligations):
    """company_id -> share of due amount settled via BILLPAY, out of BILLPAY + OUTSIDE.

    Only obligations due in the window with settled_channel BILLPAY or OUTSIDE count.
    UNKNOWN and unsettled (blank) obligations are left out of numerator and denominator.
    """
    due = obligations["due_at"]
    rows = obligations[
        due.ge(QUARTER_FROM) & due.lt(QUARTER_UNTIL)
        & obligations["settled_channel"].isin(["BILLPAY", "OUTSIDE"])
    ]
    total = defaultdict(int)
    billpay = defaultdict(int)
    for row in rows.itertuples(index=False):
        amount = int(row.amount_mxn_cents)
        total[row.company_id] += amount
        if row.settled_channel == "BILLPAY":
            billpay[row.company_id] += amount
    return {cid: format_share(billpay[cid], amount) for cid, amount in total.items()}


def payment_link_status(payments, allocations):
    """Link status of each payment, as a Series aligned with `payments`.

    AUTO: at least one AUTO allocation. MANUAL: has allocations, none AUTO.
    UNLINKED: no allocation at all. Allocation dates are not filtered.
    """
    auto_ids = set(allocations.loc[allocations["method"] == "AUTO", "payment_id"])
    linked_ids = set(allocations["payment_id"])

    def status(payment_id):
        if payment_id in auto_ids:
            return "AUTO"
        return "MANUAL" if payment_id in linked_ids else "UNLINKED"

    return payments["payment_id"].map(status)


def not_auto_counts_3m(payments, allocations):
    """company_id -> (payments without any AUTO allocation, all payments), in the window.

    Only SETTLED payments created in the window count. Counted by payment, not by amount;
    a payment with several allocations counts once. "Not auto" = MANUAL + UNLINKED.
    """
    created = payments["created_at"]
    rows = payments[
        (payments["status"] == "SETTLED")
        & created.ge(QUARTER_FROM)
        & created.lt(QUARTER_UNTIL)
    ]
    status = payment_link_status(rows, allocations)
    count = defaultdict(int)
    unmatched = defaultdict(int)
    for company_id, link in zip(rows["company_id"], status):
        count[company_id] += 1
        if link != "AUTO":
            unmatched[company_id] += 1
    return {cid: (unmatched[cid], n) for cid, n in count.items()}


def not_auto_matched_share_3m(payments, allocations):
    """company_id -> share of window payments with no AUTO allocation, formatted. Empty if none."""
    counts = not_auto_counts_3m(payments, allocations)
    return {cid: format_share(unmatched, n) for cid, (unmatched, n) in counts.items()}


def contribution_3m_cents(monthly):
    """company_id -> sum of contribution_mxn in cents for months Apr, May and Jun 2026.

    Companies with no rows in the window are absent from the result (caller uses 0).
    """
    month = monthly["month"]
    rows = monthly[month.ge(QUARTER_FROM) & month.lt(QUARTER_UNTIL)]
    totals = defaultdict(int)
    for row in rows.itertuples(index=False):
        totals[row.company_id] += int(row.contribution_mxn_cents)
    return totals


def format_share(numerator, denominator):
    """Proportion with 3 decimals, e.g. '0.250'. Empty string when the denominator is 0."""
    if denominator == 0:
        return ""
    share = Decimal(int(numerator)) / Decimal(int(denominator))
    return str(share.quantize(SHARE_QUANTUM, rounding=ROUND_HALF_UP))


def format_money(cents):
    """Amount in MXN with 2 decimals and a dot, e.g. '-3.25'. Input is integer cents."""
    amount = Decimal(int(cents)) / Decimal(100)
    return str(amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP))
