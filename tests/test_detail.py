"""Company detail: why-this-state, windows, payments to fix, export, 404, Back link."""
import os
import re
import tempfile
import unittest

import pandas as pd

from billpay.metrics import in_window
from tests.asgi_client import get_text
from tests.support import (
    allocation,
    company,
    coverage,
    full_coverage,
    make_app,
    make_data,
    obligation,
    payment,
    two_months_due,
)


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._n = 0

    def folder(self):
        self._n += 1
        return os.path.join(self._tmp.name, f"d{self._n}")


class WhyThisStateTest(TempDirCase):
    def why(self, rows, company_id):
        from billpay.metrics import company_detail

        data = make_data(self.folder(), rows)
        return company_detail(data, company_id, {})["why"]

    def test_each_state_is_explained_with_its_own_facts(self):
        rows = {
            "companies.csv": [
                company("IMM", "2026-02-01 10:00:00"),
                company("ACT"),
                company("INS"),
                company("DUE"),
                company("LAP"),
            ],
            "payments.csv": [
                payment("P1", "ACT", "2026-06-01 10:00:00"),
                payment("P2", "ACT", "2026-06-02 10:00:00"),
                payment("P3", "LAP", "2026-03-12 10:00:00"),
            ],
            "data_coverage.csv": [
                full_coverage("DUE"),
                full_coverage("LAP"),
                coverage("INS", "2025-01-01", "2026-05-10"),
            ],
            "obligations.csv": (
                [obligation("O-D", "DUE", "2026-04-10", "10.00", "OUTSIDE")] + two_months_due("LAP")
            ),
        }
        self.assertEqual(
            self.why(rows, "IMM"),
            "IMMATURE: activated on 1 Feb 2026, on or after 8 Jan 2026. No settled payment on record.",
        )
        self.assertEqual(
            self.why(rows, "ACT"),
            "ACTIVE: activated before 8 Jan 2026, 2 settled payments since 1 May 2026. "
            "Last settled payment: 2 Jun 2026.",
        )
        self.assertEqual(
            self.why(rows, "INS"),
            "INSUFFICIENT_DATA: activated before 8 Jan 2026, no settled payment since 1 May 2026, "
            "data coverage is not complete for Apr–Jun 2026, first uncovered day 11 May 2026. "
            "No settled payment on record.",
        )
        self.assertEqual(
            self.why(rows, "DUE"),
            "NOT_DUE: activated before 8 Jan 2026, no settled payment since 1 May 2026, "
            "coverage complete Apr–Jun, obligations due in 1 of 3 months (Apr). "
            "No settled payment on record.",
        )
        self.assertEqual(
            self.why(rows, "LAP"),
            "LAPSED: activated before 8 Jan 2026, no settled payment since 1 May 2026, "
            "coverage complete Apr–Jun, obligations due in 2 of 3 months (Apr, May). "
            "Last settled payment: 12 Mar 2026.",
        )


class WindowTest(unittest.TestCase):
    def mask(self, window, *stamps):
        return list(in_window(pd.Series([pd.Timestamp(s) for s in stamps]), window))

    def test_30d_boundaries(self):
        self.assertEqual(
            self.mask("30d", "2026-06-05 23:59:59", "2026-06-06 00:00:00", "2026-07-05 23:59:59", "2026-07-06 00:00:00"),
            [False, True, True, False],
        )

    def test_90d_boundaries(self):
        self.assertEqual(
            self.mask("90d", "2026-04-06 23:59:59", "2026-04-07 00:00:00", "2026-07-05 23:59:59", "2026-07-06 00:00:00"),
            [False, True, True, False],
        )

    def test_all_has_no_start_but_the_same_end(self):
        self.assertEqual(
            self.mask("all", "2025-01-01 00:00:00", "2026-07-05 23:59:59", "2026-07-06 00:00:00"),
            [True, True, False],
        )


FIX_ROWS = {
    "companies.csv": [company("D1"), company("D2", analytics_consent="N")],
    "payments.csv": [
        payment("P-U1", "D1", "2026-05-01 10:00:00", amount="100.00"),
        payment("P-U2", "D1", "2026-06-10 10:00:00", amount="300.00"),
        payment("P-M1", "D1", "2026-06-20 10:00:00", amount="500.00"),
        payment("P-A", "D1", "2026-06-21 10:00:00", amount="900.00"),
        payment("P-R", "D1", "2026-06-22 10:00:00", status="REJECTED", amount="777.00"),
        payment("P-OLD", "D1", "2026-03-01 10:00:00", amount="50.00"),
    ],
    "payment_allocations.csv": [
        allocation("A1", "P-M1", "MANUAL"),
        allocation("A2", "P-A", "AUTO"),
    ],
}


class PaymentsToFixTest(TempDirCase):
    def ids(self, query):
        from billpay.metrics import company_fix_rows

        data = make_data(self.folder(), FIX_ROWS)
        return [r["payment_id"] for r in company_fix_rows(data, "D1", query)]

    def test_unlinked_first_then_by_amount_and_excludes_auto_and_rejected(self):
        self.assertEqual(self.ids({}), ["P-U2", "P-U1", "P-OLD", "P-M1"])

    def test_the_period_selector_limits_payments_to_fix(self):
        self.assertEqual(self.ids({"w": "90d"}), ["P-U2", "P-U1", "P-M1"])
        self.assertEqual(self.ids({"w": "30d"}), ["P-U2", "P-M1"])

    def test_invalid_window_falls_back_to_all(self):
        self.assertEqual(self.ids({"w": "7d"}), self.ids({}))


class DetailRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        rows = dict(FIX_ROWS)
        cls.app = make_app(os.path.join(cls._tmp.name, "data"), rows)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def get(self, target):
        return get_text(self.app, target)

    def test_detail_page_shows_header_why_kpis_and_payments_to_fix(self):
        status, _, html = self.get("/company/D1")
        self.assertEqual(status, 200)
        for text in ("D1", "Why this state", "Review columns", "Payments to fix", "P-U2", "Credit line", "Fixed windows"):
            self.assertIn(text, html)
        self.assertNotIn("P-A<", html)  # auto-linked
        self.assertNotIn("P-R<", html)  # rejected

    def test_unknown_company_is_a_404_with_a_link_to_the_list(self):
        for target in ("/company/NOPE", "/company/NOPE/fix.csv"):
            status, _, html = self.get(target)
            self.assertEqual(status, 404)
            self.assertIn('href="/"', html)

    def test_company_without_payments_obligations_or_consent_does_not_break(self):
        status, _, html = self.get("/company/D2")
        self.assertEqual(status, 200)
        self.assertIn("Nothing to fix in this period.", html)
        self.assertIn("No settled payments created 1 Apr – 30 Jun 2026", html)

    def test_invalid_parameters_fall_back_without_error(self):
        for query in ("?w=zzz", "?fp=abc", "?fp=-1", "?fp=9999", "?from=%%%", "?from=state%3DBOGUS%26page%3Dx"):
            with self.subTest(query=query):
                self.assertEqual(self.get("/company/D1" + query)[0], 200)

    def test_back_link_restores_the_list_filters(self):
        _, _, listing = self.get("/?state=ALL&sort=volume&dir=asc")
        link = re.search(r'href="(/company/D1[^"]*)"', listing).group(1).replace("&amp;", "&")
        _, _, detail = self.get(link)
        back = re.search(r'class="back" href="([^"]*)"', detail).group(1).replace("&amp;", "&")
        self.assertIn("state=ALL", back)
        self.assertIn("sort=volume", back)
        self.assertIn("dir=asc", back)

    def test_back_link_cannot_point_outside_the_app(self):
        _, _, detail = self.get("/company/D1?from=" + "https%3A%2F%2Fevil.example%2F")
        back = re.search(r'class="back" href="([^"]*)"', detail).group(1)
        self.assertTrue(back.startswith("/?"))
        self.assertNotIn("evil", back)

    def test_fix_export_is_plain_csv_for_the_selected_window(self):
        status, headers, body = self.get("/company/D1/fix.csv?w=30d")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn("attachment", headers["content-disposition"])
        lines = body.strip().split("\n")
        self.assertEqual(lines[0], "payment_id,created_at,amount_mxn,origin,provider,batch_id,status,link_status")
        self.assertEqual(lines[1], "P-U2,2026-06-10 10:00:00,300.00,SINGLE,PROV_A,,SETTLED,UNLINKED")
        self.assertEqual(len(lines), 3)  # header + P-U2 + P-M1


if __name__ == "__main__":
    unittest.main()
