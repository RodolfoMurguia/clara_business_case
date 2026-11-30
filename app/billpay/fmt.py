"""Number and date formatting for the screens. Exported CSV files do not use these."""
import re
from decimal import Decimal, ROUND_HALF_UP

EMPTY = "—"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_date(ts):
    """5 Jul 2026 (fixed English month names, independent of the system locale)."""
    if ts is None or ts != ts:  # None or NaT
        return EMPTY
    return f"{ts.day} {MONTHS[ts.month - 1]} {ts.year}"


def fmt_month(ts):
    """Apr 2026."""
    return f"{MONTHS[ts.month - 1]} {ts.year}"


def fmt_int(value):
    return EMPTY if value is None else f"{int(value):,}"


def fmt_mxn(cents):
    """Whole pesos with thousands separators: 1,234,567. Input is integer cents."""
    if cents is None:
        return EMPTY
    pesos = (Decimal(int(cents)) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{int(pesos):,}"


def fmt_mxn_full(cents):
    """Exact amount for tooltips: 1,234,567.89."""
    if cents is None:
        return EMPTY
    amount = (Decimal(int(cents)) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{amount:,}"


def fmt_compact_mxn(cents):
    """Short amount for cards: MXN 4.7M, MXN 12.3K, MXN 850."""
    if cents is None:
        return EMPTY
    pesos = Decimal(int(cents)) / 100
    sign = "-" if pesos < 0 else ""
    value = abs(pesos)
    for size, suffix in ((Decimal(1_000_000_000), "B"), (Decimal(1_000_000), "M"), (Decimal(1_000), "K")):
        if value >= size:
            short = (value / size).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            return f"MXN {sign}{short}{suffix}"
    return f"MXN {sign}{value.quantize(Decimal('1'), rounding=ROUND_HALF_UP)}"


def fmt_pct(ratio):
    """Ratio (0.208 or a Decimal) as a percentage with one decimal: 20.8%."""
    if ratio is None:
        return EMPTY
    pct = (Decimal(ratio) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{pct}%"


def mask_supplier(supplier_id):
    """SUP-76693 -> SUP-•••93. Other ids (for example government entities) are kept."""
    match = re.fullmatch(r"(SUP-)(\d+)", supplier_id)
    if not match:
        return supplier_id
    return f"{match.group(1)}•••{match.group(2)[-2:]}"


def fmt_label(value):
    """FOOD_AND_BEVERAGE -> FOOD AND BEVERAGE, so long codes can wrap on screen."""
    return value.replace("_", " ") if value else value
