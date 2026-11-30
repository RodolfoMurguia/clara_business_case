"""Phase 4: charts, volume and fees, obligations, coverage, economics, matching time, retention."""
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal

import pandas as pd

from billpay import charts
from billpay.metrics import (
    company_detail,
    lapsed_rates,
    state_cards,
    uncovered_ranges,
)
from tests.asgi_client import get_text
from tests.support import (
    allocation,
    company,
    coverage,
    economics,
    make_app,
    make_data,
    obligation,
    payment,
    session,
)


def parse(svg):
    """Every chart must be well-formed XML, and an inline SVG needs no external namespace URL."""
    root = ET.fromstring(svg)
    assert "http://" not in svg and "https://" not in svg
    return root


class ChartTest(unittest.TestCase):
    SERIES = [("A", "Own funds", "#4F46E5"), ("B", "Credit line", "#0EA5E9")]

    def test_stacked_bars_with_no_buckets_shows_a_message(self):
        svg = charts.stacked_bars("c", "Title", [], self.SERIES, "Nothing here")
        parse(svg)
        self.assertIn("Nothing here", svg)
        self.assertIn("<title", svg)

    def test_stacked_bars_with_all_zero_periods_keeps_the_periods(self):
        buckets = [{"label": f"d{i}", "title": f"Day {i}", "values": {}} for i in range(5)]
        svg = charts.stacked_bars("c", "Title", buckets, self.SERIES, "Nothing here")
        parse(svg)
        self.assertIn("Nothing here", svg)
        self.assertEqual(svg.count("no settled payments"), 5)

    def test_stacked_bars_with_a_single_point(self):
        buckets = [{"label": "Jun", "title": "Jun 2026", "values": {"A": 123456, "B": 50000}}]
        svg = charts.stacked_bars("c", "Title", buckets, self.SERIES, "Nothing here")
        root = parse(svg)
        self.assertNotIn("Nothing here", svg)
        self.assertIn("Own funds: MXN 1,235", svg)
        self.assertIn("Credit line: MXN 500", svg)
        # bars only: the legend swatches (10 px squares at y=6) use the same colors
        widths = [
            float(r.get("width")) for r in root.iter("rect")
            if r.get("fill") in ("#4F46E5", "#0EA5E9") and r.get("y") != "6"
        ]
        self.assertEqual(len(widths), 2)
        self.assertLessEqual(max(widths), 56)  # a single bar does not fill the whole chart

    def test_text_from_the_data_is_escaped(self):
        buckets = [{"label": "<b>x</b>", "title": "<script>alert(1)</script>", "values": {"A": 100}}]
        svg = charts.stacked_bars("c", "Title", buckets, self.SERIES, "m")
        parse(svg)
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)

    def test_hbar_chart_always_shows_numerator_and_denominator(self):
        svg = charts.hbar_chart("h", "Title", [("1-10", 3, 24), ("251+", 0, 0)])
        parse(svg)
        self.assertIn("12.5% · 3 / 24", svg)
        self.assertIn("— · 0 / 0", svg)
        self.assertIn("1-10: 3 of 24 (12.5%)", svg)

    def test_hbar_chart_without_items(self):
        svg = charts.hbar_chart("h", "Title", [])
        parse(svg)
        self.assertIn("No data", svg)

    def test_coverage_timeline_with_and_without_records(self):
        start, end = pd.Timestamp("2025-01-02"), pd.Timestamp("2026-07-05")
        lanes = [{"label": "SAT_SYNC", "periods": [
            {"start": start, "end": pd.Timestamp("2026-04-03"), "status": "COMPLETE", "reason": ""},
            {"start": pd.Timestamp("2026-04-04"), "end": end, "status": "DISCONNECTED", "reason": "AUTH_EXPIRED"},
        ]}]
        svg = charts.coverage_timeline("t", "Title", lanes, start, end, pd.Timestamp("2026-04-01"), pd.Timestamp("2026-07-01"))
        parse(svg)
        self.assertIn("DISCONNECTED", svg)
        self.assertIn("AUTH_EXPIRED", svg)
        self.assertIn("Rule window", svg)
        empty = charts.coverage_timeline("t", "Title", [], start, end, pd.Timestamp("2026-04-01"), pd.Timestamp("2026-07-01"))
        parse(empty)
        self.assertIn("no record", empty)

    def test_nice_ceiling_and_axis_labels(self):
        self.assertEqual(charts.nice_ceiling(0), 1)
        self.assertEqual(charts.nice_ceiling(870), 1000)
        self.assertEqual(charts.nice_ceiling(1200), 2000)
        self.assertEqual(charts.nice_ceiling(2300), 2500)
        self.assertEqual(charts.short_amount(4_700_000), "4.7M")
        self.assertEqual(charts.short_amount(12_000), "12K")
        self.assertEqual(charts.short_amount(850), "850")


V1_ROWS = {
    "companies.csv": [
        company("V1", "2025-03-01 10:00:00"),
        company("V2", "2025-03-01 10:00:00", analytics_consent="N"),
        company("V3"),
    ],
    "payments.csv": [
        payment("P1", "V1", "2026-06-10 10:00:00", amount="100.00", funding="OWN_FUNDS", origin="BULK_FILE"),
        payment("P2", "V1", "2026-06-10 15:00:00", amount="200.00", funding="CREDIT_LINE"),
        payment("P3", "V1", "2026-06-12 09:00:00", amount="50.00", funding="CREDIT_LINE"),
        payment("P4", "V1", "2026-06-11 09:00:00", status="REJECTED", amount="999.00", fee_mxn="99.00"),
        payment("P5", "V1", "2026-05-01 09:00:00", amount="40.00"),
    ],
    "payment_allocations.csv": [allocation("A1", "P1", "AUTO"), allocation("A2", "P2", "MANUAL")],
    "obligations.csv": [
        obligation("O1", "V1", "2026-07-01", "100.00", "BILLPAY", supplier_id="SUP-76693", issued_at="2026-06-10"),
        obligation("O2", "V1", "2026-07-01", "200.00", "OUTSIDE", issued_at="2026-06-11"),
        obligation("O3", "V1", "2026-07-01", "300.00", "UNKNOWN", issued_at="2026-06-12"),
        obligation("O4", "V1", "2026-07-01", "400.00", "", issued_at="2026-06-13"),
        obligation("O5", "V1", "2026-07-01", "50.00", "BILLPAY", issued_at="2026-06-14",
                   obligation_type="GOV_RCV_INFONAVIT", supplier_id="GOV-RCV-INFONAVIT", source="SCHEDULE"),
        obligation("O6", "V1", "2026-05-20", "999.00", "OUTSIDE", issued_at="2026-05-01"),
    ],
    "data_coverage.csv": [
        coverage("V1", "2025-03-01", "2026-03-31"),
        coverage("V1", "2026-04-05", "2026-07-05", status="DISCONNECTED", reason="AUTH_EXPIRED"),
    ],
    "monthly_economics.csv": [
        economics("V1", "2026-04", "10.00", payment_fee_revenue_mxn="18.00", cost_of_funds_mxn="8.00"),
        economics("V1", "2026-05", "5.00"),
        economics("V1", "2026-06", "7.00"),
    ],
    "matching_sessions.csv": [
        session("S1", "V1", "2026-06-01 10:00:00", minutes="30", payments_linked="2"),
        session("S2", "V1", "2026-06-02 10:00:00", minutes="45", payments_linked="3"),
    ],
}


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = make_data(os.path.join(self._tmp.name, "data"), V1_ROWS)

    def detail(self, company_id, window="all"):
        return company_detail(self.data, company_id, {"w": window})


class VolumeTest(TempDirCase):
    def test_summary_counts_only_settled_in_the_window_and_counts_rejected_apart(self):
        s = self.detail("V1", "30d")["volume"]["summary"]
        self.assertEqual(s["payments"], 3)
        self.assertEqual(s["volume"], 35000)  # 100 + 200 + 50, not the rejected 999 nor May
        self.assertEqual(s["avg_ticket"], 11667)  # 11666.67 cents, half up
        self.assertEqual(s["fees"], 2700)  # 3 x 9.00, rejected fee 99.00 left out
        self.assertEqual(s["rejected"], 1)

    def test_every_period_is_in_the_chart_even_without_payments(self):
        for window, buckets in (("30d", 30), ("90d", 13), ("all", 17)):  # all: Mar 2025 to Jul 2026
            with self.subTest(window=window):
                chart = self.detail("V1", window)["volume"]["chart"]
                parse(chart)
                self.assertEqual(chart.count('fill="transparent"'), buckets)

    def test_chart_is_stacked_by_funding_with_tooltips(self):
        chart = self.detail("V1", "30d")["volume"]["chart"]
        self.assertIn("10 Jun 2026: Own funds: MXN 100; Credit line: MXN 200", chart)
        self.assertEqual(chart.count("no settled payments"), 28)  # 30 days, 2 with payments

    def test_company_without_payments_gets_an_empty_message_and_zeros(self):
        block = self.detail("V3")["volume"]
        self.assertIn("No settled payments in this period", block["chart"])
        self.assertEqual(block["summary"]["payments"], 0)
        self.assertIsNone(block["summary"]["avg_ticket"])  # no division by zero, shown as a dash

    def test_how_they_pay_lists_every_link_status_even_with_zero(self):
        blocks = dict(self.detail("V1", "30d")["how_they_pay"])
        link = {r["value"]: (r["count"], r["amount"]) for r in blocks["Link status"]}
        self.assertEqual(link, {"AUTO": (1, 10000), "MANUAL": (1, 20000), "UNLINKED": (1, 5000)})
        origin = {r["value"]: r["count"] for r in blocks["Origin"]}
        self.assertEqual(origin, {"SINGLE": 2, "BULK_FILE": 1})
        empty = dict(self.detail("V3")["how_they_pay"])["Link status"]
        self.assertEqual([(r["value"], r["count"]) for r in empty], [("AUTO", 0), ("MANUAL", 0), ("UNLINKED", 0)])


class ObligationsTest(TempDirCase):
    def test_totals_by_channel_include_not_known_as_paid(self):
        block = self.detail("V1", "30d")["obligations"]
        self.assertEqual(block["total"], 5)  # O6 was issued in May
        channels = {r["label"]: (r["count"], r["amount"]) for r in block["by_channel"]}
        self.assertEqual(channels, {
            "BillPay": (2, 15000),
            "Outside": (1, 20000),
            "Unknown channel": (1, 30000),
            "Not known as paid": (1, 40000),
        })
        types = {r["label"]: r["count"] for r in block["by_type"]}
        self.assertEqual(types, {"GOV_RCV_INFONAVIT": 1, "SUPPLIER_INVOICE": 4})

    def test_government_obligations_are_filtered_by_issue_date_like_the_rest(self):
        self.assertEqual(self.detail("V1", "all")["obligations"]["total"], 6)

    def test_latest_first_with_masked_suppliers(self):
        recent = self.detail("V1", "30d")["obligations"]["recent"]
        self.assertEqual(recent[0]["supplier"], "GOV-RCV-INFONAVIT")  # issued last, not a supplier id
        self.assertEqual(recent[-1]["supplier"], "SUP-•••93")
        self.assertEqual([r["issued_at"].day for r in recent], [14, 13, 12, 11, 10])

    def test_only_the_25_latest_are_listed(self):
        rows = dict(V1_ROWS)
        rows["obligations.csv"] = [
            obligation(f"O{i:03d}", "V1", "2026-07-01", "10.00", "OUTSIDE", issued_at="2026-06-01") for i in range(30)
        ]
        data = make_data(os.path.join(self._tmp.name, "many"), rows)
        block = company_detail(data, "V1", {"w": "all"})["obligations"]
        self.assertEqual((block["total"], len(block["recent"])), (30, 25))

    def test_company_without_obligations(self):
        block = self.detail("V3")["obligations"]
        self.assertEqual(block["total"], 0)
        self.assertEqual(block["recent"], [])


class OtherBlocksTest(TempDirCase):
    def test_economics_shows_only_the_months_in_the_file(self):
        rows = self.detail("V1")["economics"]
        self.assertEqual([r["month"].strftime("%Y-%m") for r in rows], ["2026-04", "2026-05", "2026-06"])
        self.assertEqual(rows[0]["payment_fees"], 1800)
        self.assertEqual(rows[0]["cost_of_funds"], 800)
        self.assertEqual(self.detail("V3")["economics"], [])

    def test_matching_time(self):
        m = self.detail("V1")["matching"]
        self.assertEqual((m["measured"], m["sessions"], m["minutes"], m["linked"]), (True, 2, 75, 5))
        self.assertEqual(m["mean"], Decimal("37.5"))

    def test_no_consent_is_not_measured_rather_than_zero(self):
        self.assertEqual(self.detail("V2")["matching"], {"measured": False})

    def test_consent_without_sessions_is_a_measured_zero(self):
        m = self.detail("V3")["matching"]
        self.assertEqual((m["measured"], m["sessions"], m["minutes"]), (True, 0, 0))
        self.assertIsNone(m["mean"])

    def test_coverage_gap_and_rule_text(self):
        block = self.detail("V1")["coverage"]
        self.assertEqual([(a.date().isoformat(), b.date().isoformat()) for a, b in block["gaps"]],
                         [("2026-04-01", "2026-04-04")])
        self.assertIn("1 Apr 2026", block["rule_text"])
        self.assertIn("AUTH_EXPIRED", block["chart"])
        parse(block["chart"])

    def test_company_without_coverage_records_does_not_break(self):
        block = self.detail("V3")["coverage"]
        self.assertEqual(block["periods"], [])
        self.assertEqual(len(block["gaps"]), 1)  # the whole span has no record
        parse(block["chart"])

    def test_uncovered_ranges(self):
        d = pd.Timestamp
        periods = [{"start": d("2026-01-01"), "end": d("2026-01-31")}, {"start": d("2026-02-02"), "end": d("2026-02-10")}]
        gaps = uncovered_ranges(periods, d("2026-01-01"), d("2026-02-15"))
        self.assertEqual(gaps, [(d("2026-02-01"), d("2026-02-01")), (d("2026-02-11"), d("2026-02-15"))])


class RetentionTest(unittest.TestCase):
    def rows(self):
        def row(state, size, offer):
            return {"state": state, "size": size, "has_offer": offer}

        return [
            row("LAPSED", "1-10", True), row("LAPSED", "1-10", False), row("ACTIVE", "1-10", False),
            row("IMMATURE", "1-10", False), row("IMMATURE", "1-10", True),
            row("ACTIVE", "11-50", True), row("IMMATURE", "11-50", False),
        ]

    def test_lapsed_rate_leaves_out_immature_companies(self):
        by_size, by_offer = lapsed_rates(self.rows(), {"size": ["1-10", "11-50", "251+"]})
        # 1-10: 2 LAPSED of 3 mature (the 2 IMMATURE are excluded); 11-50: 0 of 1; 251+: nobody
        self.assertEqual(by_size, [("1-10", 2, 3), ("11-50", 0, 1), ("251+", 0, 0)])
        # with offer: LAPSED, ACTIVE mature -> 1 of 2. without: LAPSED, ACTIVE mature -> 1 of 2
        self.assertEqual(by_offer, [("With offer", 1, 2), ("Without offer", 1, 2)])

    def test_state_cards_count_and_percentage_of_all_companies(self):
        cards = {c["state"]: c for c in state_cards(self.rows())}
        self.assertEqual(cards["IMMATURE"]["count"], 3)
        self.assertEqual(cards["IMMATURE"]["share"].quantize(Decimal("0.001")), Decimal("0.429"))
        self.assertEqual(cards["NOT_DUE"]["count"], 0)
        self.assertIn("8 Jan 2026", cards["IMMATURE"]["rule"])

    def test_state_cards_with_no_companies(self):
        cards = state_cards([])
        self.assertTrue(all(c["count"] == 0 and c["share"] is None for c in cards))


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.app = make_app(os.path.join(cls._tmp.name, "data"), V1_ROWS)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_detail_page_has_the_summary_first_and_the_long_lists_last(self):
        status, _, html = get_text(self.app, "/company/V1")
        self.assertEqual(status, 200)
        order = ["Why this state", "Review columns", "Volume and fees", "How they pay",
                 "Invoices and obligations", "Data connection", "Manual matching time", "Monthly economics",
                 "Details", "Payments to fix", "Latest "]
        positions = [html.index(f">{title}") for title in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('href="#fix"', html)  # shortcut to the list at the bottom
        self.assertIn("does not mean unpaid", html)
        for svg in re.findall(r"<svg.*?</svg>", html, re.S):
            parse(svg)

    def test_detail_without_consent_says_not_measured(self):
        _, _, html = get_text(self.app, "/company/V2")
        self.assertIn("Not measured (no analytics consent).", html)

    def test_list_page_has_state_cards_with_rule_tooltips_and_comparisons(self):
        _, _, html = get_text(self.app, "/")
        self.assertIn(">Retention<", html)
        for state in ("IMMATURE", "ACTIVE", "INSUFFICIENT_DATA", "NOT_DUE", "LAPSED"):
            self.assertIn(f'badge-{state.lower()}', html)
        self.assertIn('title="Activated on or after 8 Jan 2026', html)
        self.assertEqual(len(re.findall(r"<svg", html)), 2)
        self.assertIn("LAPSED by company size", html)

    def test_no_page_references_external_resources(self):
        for target in ("/", "/company/V1", "/company/V2", "/company/V3?w=30d", "/company/V1?w=90d"):
            _, _, html = get_text(self.app, target)
            self.assertEqual(re.findall(r"https?://", html), [], target)


if __name__ == "__main__":
    unittest.main()
