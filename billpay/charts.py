"""SVG charts built in Python. Each function returns one inline <svg> string.

No JavaScript and no external files. Every shape that carries a number has a <title>
tooltip. Text is HTML-escaped because it can come from the data.
"""
import math
from decimal import Decimal
from html import escape

import pandas as pd

from billpay.fmt import MONTHS, fmt_date, fmt_mxn, fmt_pct

ACCENT = "#4F46E5"
STATUS_COLORS = {"COMPLETE": "#12B76A", "PARTIAL": "#F79009", "DISCONNECTED": "#F04438"}
OTHER_COLOR = "#98A2B3"
ONE_DAY = pd.Timedelta(days=1)


def nice_ceiling(value):
    """Smallest 'round' number (1, 2, 2.5, 5, 10 times a power of ten) that is >= value."""
    if value <= 0:
        return 1
    exponent = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if value <= step * exponent:
            return step * exponent
    return 10 * exponent


def short_amount(pesos):
    """Axis label: 0, 850, 12K, 4.7M."""
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if pesos >= size:
            return f"{pesos / size:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{pesos:g}"


def _svg(chart_id, title, width, height, body):
    return (
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="{escape(chart_id)}-title">'
        f'<title id="{escape(chart_id)}-title">{escape(title)}</title>{body}</svg>'
    )


def _text(x, y, content, anchor="start", cls=""):
    klass = f' class="{cls}"' if cls else ""
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{klass}>{escape(str(content))}</text>'


def stacked_bars(chart_id, title, buckets, series, empty_message):
    """Vertical stacked bars of money per period.

    buckets: [{"label": short x label, "title": full period name, "values": {series key: cents}}]
    series: [(key, legend label, color)]. Periods without payments stay in the chart as zero.
    """
    width, height = 600, 230
    left, right, top, bottom = 54, 10, 32, 32
    plot_w, plot_h = width - left - right, height - top - bottom
    totals = [sum(b["values"].values()) for b in buckets]
    max_pesos = max(totals, default=0) / 100
    y_max = nice_ceiling(max_pesos)
    parts = []

    # legend (top) and unit
    x = left
    for key, label, color in series:
        parts.append(f'<rect x="{x}" y="6" width="10" height="10" rx="2" fill="{color}"/>')
        parts.append(_text(x + 14, 15, label))
        x += 14 + len(label) * 6 + 18
    parts.append(_text(4, top - 8, "MXN"))

    # horizontal grid lines with value labels
    for i in range(5 if max_pesos else 1):  # with no data only the zero line is drawn
        value = y_max * i / 4
        y = top + plot_h - plot_h * i / 4
        parts.append(f'<line class="grid-line" x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}"/>')
        parts.append(_text(left - 6, y + 4, short_amount(value), anchor="end"))
    parts.append(f'<line class="axis" x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_h}"/>')
    parts.append(f'<line class="axis" x1="{left}" y1="{top + plot_h}" x2="{width - right}" y2="{top + plot_h}"/>')

    n = len(buckets)
    if n:
        slot = plot_w / n
        bar_w = min(slot * 0.72, 56)
        every = max(1, math.ceil(n / 8))  # at most about 8 labels, so they never touch
        for i, bucket in enumerate(buckets):
            slot_x = left + slot * i
            bar_x = slot_x + (slot - bar_w) / 2
            y = top + plot_h
            lines = []
            for key, label, color in series:
                cents = bucket["values"].get(key, 0)
                if cents:
                    h = plot_h * (cents / 100) / y_max
                    y -= h
                    parts.append(f'<rect x="{bar_x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}" fill="{color}"/>')
                    lines.append(f"{label}: MXN {fmt_mxn(cents)}")
            summary = "; ".join(lines) if lines else "no settled payments"
            parts.append(
                f'<rect x="{slot_x:.1f}" y="{top}" width="{slot:.1f}" height="{plot_h}" fill="transparent">'
                f'<title>{escape(bucket["title"])}: {escape(summary)}</title></rect>'
            )
            if i % every == 0:
                parts.append(_text(slot_x + slot / 2, top + plot_h + 16, bucket["label"], anchor="middle"))
    if max_pesos == 0:
        parts.append(_text(left + plot_w / 2, top + plot_h / 2, empty_message, anchor="middle", cls="label-strong"))
    return _svg(chart_id, title, width, height, "".join(parts))


def hbar_chart(chart_id, title, items):
    """Horizontal bars of a percentage, always showing numerator and denominator.

    items: [(label, numerator, denominator)]. A zero denominator shows a dash and no bar.
    """
    width, label_w, bar_w, row_h, top = 520, 112, 250, 28, 20
    height = top + max(len(items), 1) * row_h + 6
    parts = []
    for i, pct in enumerate((0, 50, 100)):
        x = label_w + bar_w * pct / 100
        parts.append(f'<line class="grid-line" x1="{x:.1f}" y1="{top - 4}" x2="{x:.1f}" y2="{height - 6}"/>')
        parts.append(_text(x, top - 8, f"{pct}%", anchor="middle"))
    for i, (label, numerator, denominator) in enumerate(items):
        y = top + i * row_h
        ratio = Decimal(numerator) / Decimal(denominator) if denominator else None
        text = f"{fmt_pct(ratio)} · {numerator} / {denominator}"
        parts.append(f'<g><title>{escape(label)}: {numerator} of {denominator} ({escape(fmt_pct(ratio))})</title>')
        parts.append(_text(label_w - 8, y + 18, label, anchor="end", cls="label-strong"))
        parts.append(f'<rect class="bar-bg" x="{label_w}" y="{y + 5}" width="{bar_w}" height="18" rx="3"/>')
        if ratio:
            parts.append(f'<rect x="{label_w}" y="{y + 5}" width="{float(ratio) * bar_w:.1f}" height="18" rx="3" fill="{ACCENT}"/>')
        parts.append(_text(label_w + bar_w + 8, y + 18, text))
        parts.append("</g>")
    if not items:
        parts.append(_text(width / 2, top + 18, "No data", anchor="middle"))
    return _svg(chart_id, title, width, height, "".join(parts))


def coverage_timeline(chart_id, title, lanes, start, end, rule_from, rule_until):
    """Data-connection timeline: one lane per source, colored by status.

    lanes: [{"label": source, "periods": [{"start", "end" (inclusive), "status", "reason"}]}]
    Days with no record in a lane stay hatched. start/end are the first and last day shown.
    """
    width, left, right, top, lane_h, lane_gap = 600, 84, 10, 40, 20, 10
    lanes = lanes or [{"label": "No records", "periods": []}]
    total_days = (end - start).days + 1
    plot_w = width - left - right
    height = top + len(lanes) * (lane_h + lane_gap) + 30

    def x_of(day):
        return left + plot_w * min(max((day - start).days, 0), total_days) / total_days

    parts = [
        f'<defs><pattern id="{escape(chart_id)}-hatch" width="6" height="6" patternUnits="userSpaceOnUse" '
        f'patternTransform="rotate(45)"><rect width="6" height="6" fill="#F2F4F7"/>'
        f'<line x1="0" y1="0" x2="0" y2="6" stroke="#D0D5DD" stroke-width="2"/></pattern></defs>'
    ]
    # legend
    x = left
    for label, color in (("Complete", STATUS_COLORS["COMPLETE"]), ("Partial", STATUS_COLORS["PARTIAL"]),
                         ("Disconnected", STATUS_COLORS["DISCONNECTED"]), ("No record", f"url(#{chart_id}-hatch)")):
        parts.append(f'<rect x="{x}" y="6" width="10" height="10" rx="2" fill="{color}" stroke="#98A2B3" stroke-width="0.5"/>')
        parts.append(_text(x + 14, 15, label))
        x += 14 + len(label) * 6 + 18

    for i, lane in enumerate(lanes):
        y = top + i * (lane_h + lane_gap)
        parts.append(_text(left - 8, y + 15, lane["label"], anchor="end", cls="label-strong"))
        parts.append(
            f'<rect x="{left}" y="{y}" width="{plot_w}" height="{lane_h}" fill="url(#{escape(chart_id)}-hatch)">'
            f'<title>{escape(lane["label"])}: no record</title></rect>'
        )
        for period in lane["periods"]:
            x1 = x_of(period["start"])
            x2 = x_of(period["end"] + ONE_DAY)  # the end day is inclusive
            color = STATUS_COLORS.get(period["status"], OTHER_COLOR)
            reason = f" · reason: {period['reason']}" if period["reason"] else ""
            tip = (f"{lane['label']} · {period['status']} · "
                   f"{fmt_date(period['start'])} – {fmt_date(period['end'])}{reason}")
            parts.append(
                f'<rect x="{x1:.1f}" y="{y}" width="{max(x2 - x1, 1.5):.1f}" height="{lane_h}" fill="{color}">'
                f"<title>{escape(tip)}</title></rect>"
            )

    # the Apr-Jun window the retention rule looks at
    body_bottom = top + len(lanes) * (lane_h + lane_gap) - lane_gap
    rx1, rx2 = x_of(rule_from), x_of(rule_until)
    if rx2 > rx1:
        parts.append(
            f'<rect x="{rx1:.1f}" y="{top - 6}" width="{rx2 - rx1:.1f}" height="{body_bottom - top + 12}" '
            f'fill="none" stroke="{ACCENT}" stroke-width="1.5" stroke-dasharray="4 3">'
            f"<title>Retention rule window: Apr–Jun 2026</title></rect>"
        )
        if rx1 > width * 0.6:  # near the right edge: write the label leftwards
            parts.append(_text(rx2, top - 10, "Rule window Apr–Jun 2026", anchor="end", cls="label-strong"))
        else:
            parts.append(_text(rx1 + 4, top - 10, "Rule window Apr–Jun 2026", cls="label-strong"))

    # month ticks, at most about 8 labels
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    step = max(1, math.ceil(months / 8))
    for m in range(0, months, step):
        year, month = divmod(start.month - 1 + m, 12)
        tick = start.replace(day=1, month=month + 1, year=start.year + year)
        if tick < start:
            tick = start
        tx = x_of(tick)
        parts.append(f'<line class="axis" x1="{tx:.1f}" y1="{body_bottom + 4}" x2="{tx:.1f}" y2="{body_bottom + 9}"/>')
        near_right = tx > width - right - 30
        parts.append(_text(tx, body_bottom + 22, f"{MONTHS[tick.month - 1]} {tick.year}",
                           anchor="end" if near_right else "middle"))
    return _svg(chart_id, title, width, height, "".join(parts))
