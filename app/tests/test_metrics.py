"""Dashboard metrics on small synthetic data (no web)."""
import os
import tempfile
import unittest

from billpay.load import load_tables
from billpay.metrics import (
    DEFAULTS,
    list_view,
    paginate,
    parse_list_params,
    sort_rows,
)
from billpay.review import payment_link_status
from tests.support import (
    allocation,
    company,
    economics,
    full_coverage,
    obligation,
    payment,
    make_data,
    write_folder,
)


OPTIONS = {"size": ["1-10", "11-50"], "erp": ["NONE"], "channel": ["SALES"], "provider": ["PROV_A"]}


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._n = 0

    def folder(self):
        self._n += 1
        return os.path.join(self._tmp.name, f"d{self._n}")

    def data(self, rows):
        return make_data(self.folder(), rows)


class LinkStatusTest(TempDirCase):
    def test_auto_manual_unlinked_and_both(self):
        folder = write_folder(self.folder(), {
            "companies.csv": [company("C1")],
            "payments.csv": [
                payment("P-AUTO", "C1", "2026-05-01 10:00:00"),
                payment("P-MANUAL", "C1", "2026-05-02 10:00:00"),
                payment("P-NONE", "C1", "2026-05-03 10:00:00"),
                payment("P-BOTH", "C1", "2026-05-04 10:00:00"),
            ],
            "payment_allocations.csv": [
                allocation("A1", "P-AUTO", "AUTO"),
                allocation("A2", "P-MANUAL", "MANUAL"),
                allocation("A3", "P-BOTH", "MANUAL"),
                allocation("A4", "P-BOTH", "AUTO"),
            ],
        })
        tables = load_tables(folder, full=True)
        status = payment_link_status(tables["payments.csv"], tables["payment_allocations.csv"])
        by_id = dict(zip(tables["payments.csv"]["payment_id"], status))
        self.assertEqual(by_id, {
            "P-AUTO": "AUTO",
            "P-MANUAL": "MANUAL",
            "P-NONE": "UNLINKED",
            "P-BOTH": "AUTO",
        })


class ListRowsTest(TempDirCase):
    def test_volume_counts_only_settled_payments_in_apr_to_jun(self):
        data = self.data({
            "companies.csv": [company("C1")],
            "payments.csv": [
                payment("P1", "C1", "2026-04-01 00:00:00", amount="100.00"),
                payment("P2", "C1", "2026-06-30 23:59:59", amount="50.00"),
                payment("P3", "C1", "2026-05-01 10:00:00", status="REJECTED", amount="999.00"),
                payment("P4", "C1", "2026-07-01 00:00:00", amount="5.00"),
                payment("P5", "C1", "2026-03-31 23:59:59", amount="7.00"),
            ],
        })
        row = data.rows[0]
        self.assertEqual(row["volume"], 15000)  # cents: 100.00 + 50.00

    def test_main_provider_and_ties(self):
        data = self.data({
            "companies.csv": [company("C1"), company("C2"), company("C3")],
            "payments.csv": [
                payment("P1", "C1", "2026-05-01 10:00:00", provider="PROV_A"),
                payment("P2", "C1", "2026-05-02 10:00:00", provider="PROV_A"),
                payment("P3", "C1", "2026-05-03 10:00:00", provider="PROV_B"),
                payment("P4", "C2", "2026-05-01 10:00:00", provider="PROV_A"),
                payment("P5", "C2", "2026-05-02 10:00:00", provider="PROV_B"),
            ],
        })
        by_id = {r["company_id"]: r for r in data.rows}
        self.assertEqual(by_id["C1"]["provider"], "PROV_A")
        self.assertEqual(by_id["C2"]["provider"], "Mixed")
        self.assertIsNone(by_id["C3"]["provider"])

    def test_company_without_payments_has_empty_values_not_zero(self):
        data = self.data({"companies.csv": [company("C1")]})
        row = data.rows[0]
        self.assertIsNone(row["volume"])
        self.assertIsNone(row["not_auto_count"])
        self.assertIsNone(row["not_auto_share"])
        self.assertIsNone(row["billpay_share"])
        self.assertEqual(row["contribution"], 0)  # no economics rows = 0.00 by definition

    def test_not_auto_count_matches_the_share_column(self):
        data = self.data({
            "companies.csv": [company("C1")],
            "payments.csv": [
                payment("P1", "C1", "2026-05-01 10:00:00"),
                payment("P2", "C1", "2026-05-02 10:00:00"),
                payment("P3", "C1", "2026-05-03 10:00:00"),
                payment("P4", "C1", "2026-05-04 10:00:00", status="REJECTED"),
            ],
            "payment_allocations.csv": [allocation("A1", "P1", "AUTO"), allocation("A2", "P2", "MANUAL")],
        })
        row = data.rows[0]
        self.assertEqual(row["not_auto_count"], 2)  # MANUAL + UNLINKED
        self.assertEqual(str(row["not_auto_share"]), "0.667")  # the review column: 2 of 3


class SortAndPagesTest(unittest.TestCase):
    def test_default_order_is_not_auto_count_then_contribution(self):
        rows = [
            {"company_id": "A", "not_auto_count": 5, "contribution": 100},
            {"company_id": "B", "not_auto_count": 5, "contribution": 300},
            {"company_id": "C", "not_auto_count": None, "contribution": 900},
            {"company_id": "D", "not_auto_count": 9, "contribution": 0},
        ]
        ordered = [r["company_id"] for r in sort_rows(rows, None, "desc")]
        self.assertEqual(ordered, ["D", "B", "A", "C"])  # empty count goes last

    def test_empty_values_go_last_in_both_directions(self):
        rows = [
            {"company_id": "A", "volume": 10},
            {"company_id": "B", "volume": None},
            {"company_id": "C", "volume": 30},
            {"company_id": "D", "volume": None},
        ]
        self.assertEqual([r["company_id"] for r in sort_rows(rows, "volume", "asc")], ["A", "C", "B", "D"])
        self.assertEqual([r["company_id"] for r in sort_rows(rows, "volume", "desc")], ["C", "A", "B", "D"])

    def test_text_sort_ignores_case_and_breaks_ties_by_company_id(self):
        rows = [
            {"company_id": "C2", "industry": "retail"},
            {"company_id": "C1", "industry": "Retail"},
            {"company_id": "C3", "industry": "Education"},
        ]
        ordered = [r["company_id"] for r in sort_rows(rows, "industry", "asc")]
        self.assertEqual(ordered, ["C3", "C1", "C2"])

    def test_invalid_parameters_fall_back_to_defaults(self):
        params = parse_list_params({"state": "BOGUS", "sort": "nope", "dir": "up", "page": "zzz"}, OPTIONS)
        self.assertEqual(params, dict(DEFAULTS))

    def test_valid_parameters_are_kept(self):
        params = parse_list_params({"state": "LAPSED", "sort": "industry", "page": "3"}, OPTIONS)
        self.assertEqual(params["state"], "LAPSED")
        self.assertEqual((params["sort"], params["dir"], params["page"]), ("industry", "asc", 3))
        self.assertEqual(parse_list_params({"state": "ALL", "sort": "volume"}, OPTIONS)["dir"], "desc")

    def test_paginate_clamps_the_page(self):
        rows = list(range(120))
        page_rows, page, pages = paginate(rows, 99, 50)
        self.assertEqual((page, pages, len(page_rows)), (3, 3, 20))
        page_rows, page, pages = paginate([], 5, 50)
        self.assertEqual((page, pages, page_rows), (1, 1, []))


class ListViewTest(TempDirCase):
    def test_default_view_is_active_companies_only(self):
        data = self.data({
            "companies.csv": [company("C1"), company("C2"), company("C3", "2026-03-01 10:00:00")],
            "payments.csv": [payment("P1", "C1", "2026-05-10 10:00:00")],
            "data_coverage.csv": [full_coverage("C1"), full_coverage("C2")],
            "obligations.csv": [
                obligation("O1", "C2", "2026-04-10", "10.00", "OUTSIDE"),
                obligation("O2", "C2", "2026-05-10", "10.00", "OUTSIDE"),
            ],
            "monthly_economics.csv": [economics("C1", "2026-04", "5.00")],
        })
        view = list_view(data, {})
        self.assertEqual([r["company_id"] for r in view["rows"]], ["C1"])
        self.assertEqual(view["total"], 1)
        everything = list_view(data, {"state": "ALL"})
        self.assertEqual(everything["total"], 3)


if __name__ == "__main__":
    unittest.main()
