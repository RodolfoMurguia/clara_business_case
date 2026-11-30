"""List filters, order, export and the linking focus card."""
import os
import tempfile
import unittest
from decimal import Decimal

from billpay.metrics import (
    DEFAULTS,
    filtered_sorted_rows,
    focus_summary,
    list_csv,
    list_view,
    parse_list_params,
)
from billpay.web import company_url, export_url, list_url
from tests.asgi_client import get_text
from tests.support import (
    allocation,
    company,
    economics,
    make_app,
    make_data,
    payment,
)


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._n = 0

    def folder(self):
        self._n += 1
        return os.path.join(self._tmp.name, f"d{self._n}")


def payments_for(company_id, total, not_auto, month="2026-05"):
    """`total` settled payments in the month, of which `not_auto` have no AUTO allocation."""
    payments = [payment(f"{company_id}-P{i}", company_id, f"{month}-10 10:00:00") for i in range(total)]
    allocations = [
        allocation(f"{company_id}-A{i}", f"{company_id}-P{i}", "AUTO") for i in range(not_auto, total)
    ]
    return payments, allocations


def build_focus_rows():
    """F1 exactly 20%, F2 25%, F3 10%, F4 ACTIVE but no Apr-Jun payments, F5 not ACTIVE at 100%."""
    payments, allocations = [], []
    for cid, total, not_auto in (("F1", 5, 1), ("F2", 4, 1), ("F3", 10, 1)):
        p, a = payments_for(cid, total, not_auto)
        payments += p
        allocations += a
    payments.append(payment("F4-P0", "F4", "2026-07-02 10:00:00"))  # ACTIVE, outside Apr-Jun
    p, a = payments_for("F5", 3, 3, month="2026-04")  # April only: not ACTIVE
    payments += p
    allocations += a
    return {
        "companies.csv": [company(c) for c in ("F1", "F2", "F3", "F4", "F5")],
        "payments.csv": payments,
        "payment_allocations.csv": allocations,
        "monthly_economics.csv": [
            economics("F1", "2026-05", "100.00"),
            economics("F2", "2026-05", "300.00"),
            economics("F3", "2026-05", "50.00"),
            economics("F5", "2026-05", "1000.00"),
        ],
    }


class FocusTest(TempDirCase):
    def summary(self, threshold):
        data = make_data(self.folder(), build_focus_rows())
        return focus_summary(data.rows, threshold)

    def test_threshold_is_inclusive_and_non_active_companies_are_excluded(self):
        result = self.summary(20)
        self.assertEqual(result["companies"], 2)  # F1 (exactly 20%) and F2 (25%); not F3, F4, F5
        self.assertEqual(result["contribution"], 40000)  # cents: 100.00 + 300.00
        self.assertEqual(result["not_auto_payments"], 2)
        # ACTIVE contribution is 100 + 300 + 50 + 0 (F5 is not ACTIVE): 400 of 450
        self.assertEqual(result["share_of_active_contribution"].quantize(Decimal("0.001")), Decimal("0.889"))

    def test_each_threshold_gives_its_own_group(self):
        self.assertEqual(self.summary(10)["companies"], 3)
        self.assertEqual(self.summary(10)["not_auto_payments"], 3)
        self.assertEqual(self.summary(30)["companies"], 0)
        self.assertEqual(self.summary(50)["companies"], 0)
        self.assertEqual(self.summary(30)["contribution"], 0)

    def test_zero_denominator_gives_no_percentage_instead_of_an_error(self):
        data = make_data(self.folder(), {
            "companies.csv": [company("Z1")],
            "payments.csv": [payment("Z1-P0", "Z1", "2026-05-10 10:00:00")],
        })
        result = focus_summary(data.rows, 20)
        self.assertEqual(result["companies"], 1)  # no AUTO link: 100% not auto-matched
        self.assertIsNone(result["share_of_active_contribution"])  # ACTIVE contribution is 0

    def test_focus_filter_matches_the_card_group(self):
        data = make_data(self.folder(), build_focus_rows())
        rows, _ = filtered_sorted_rows(data, {"focus": "1", "th": "20", "state": "ALL"})
        self.assertEqual(sorted(r["company_id"] for r in rows), ["F1", "F2"])
        rows, _ = filtered_sorted_rows(data, {"focus": "1", "th": "10", "state": "ALL"})
        self.assertEqual(sorted(r["company_id"] for r in rows), ["F1", "F2", "F3"])

    def test_card_numbers_do_not_change_with_table_filters(self):
        data = make_data(self.folder(), build_focus_rows())
        view = list_view(data, {"state": "LAPSED", "q": "nothing-matches"})
        self.assertEqual(view["focus"]["companies"], 2)


class FilterTest(TempDirCase):
    def setUp(self):
        super().setUp()
        self.data = make_data(self.folder(), {
            "companies.csv": [
                company("A1", employee_band="1-10", erp_type="NONE", acquisition_channel="SALES", offer_code="FIN0_120"),
                company("A2", employee_band="11-50", erp_type="CLOUD_ERP", acquisition_channel="SELF_SERVE"),
                company("B3", employee_band="11-50", erp_type="NONE", acquisition_channel="SALES"),
            ],
            "payments.csv": [
                payment("P1", "A1", "2026-05-10 10:00:00", provider="PROV_A"),
                payment("P2", "A2", "2026-05-10 10:00:00", provider="PROV_B"),
                payment("P3", "B3", "2026-05-10 10:00:00", provider="PROV_A"),
                payment("P4", "B3", "2026-05-11 10:00:00", provider="PROV_B"),
            ],
        })

    def ids(self, **query):
        query.setdefault("state", "ALL")
        rows, _ = filtered_sorted_rows(self.data, query)
        return sorted(r["company_id"] for r in rows)

    def test_each_filter(self):
        self.assertEqual(self.ids(size="1-10"), ["A1"])
        self.assertEqual(self.ids(erp="CLOUD_ERP"), ["A2"])
        self.assertEqual(self.ids(channel="SALES"), ["A1", "B3"])
        self.assertEqual(self.ids(provider="PROV_B"), ["A2"])
        self.assertEqual(self.ids(provider="Mixed"), ["B3"])
        self.assertEqual(self.ids(offer="yes"), ["A1"])
        self.assertEqual(self.ids(offer="no"), ["A2", "B3"])

    def test_search_by_company_id_ignores_case(self):
        self.assertEqual(self.ids(q="a"), ["A1", "A2"])
        self.assertEqual(self.ids(q="b3"), ["B3"])
        self.assertEqual(self.ids(q="  A1  "), ["A1"])

    def test_filters_combine(self):
        self.assertEqual(self.ids(size="11-50", channel="SALES"), ["B3"])
        self.assertEqual(self.ids(size="1-10", channel="SELF_SERVE"), [])

    def test_unknown_filter_values_are_ignored(self):
        self.assertEqual(self.ids(size="999", erp="X", offer="maybe"), ["A1", "A2", "B3"])

    def test_options_come_from_the_data_and_bands_are_in_numeric_order(self):
        self.assertEqual(self.data.options["size"], ["1-10", "11-50"])
        self.assertEqual(self.data.options["provider"], ["Mixed", "PROV_A", "PROV_B"])


class UrlTest(unittest.TestCase):
    def test_links_leave_out_default_values(self):
        params = dict(DEFAULTS)
        self.assertEqual(list_url(params), "/?")
        self.assertEqual(list_url(params, state="ALL"), "/?state=ALL")
        self.assertEqual(list_url(params, sort="volume", dir="asc"), "/?sort=volume&dir=asc")
        # a text column sorted descending must keep dir=desc even though "desc" is the generic default
        self.assertIn("dir=desc", list_url(params, sort="industry", dir="desc"))

    def test_parse_and_build_round_trip(self):
        options = {"size": ["1-10"], "erp": [], "channel": [], "provider": []}
        query = {"state": "LAPSED", "size": "1-10", "q": "cmp", "sort": "industry", "dir": "desc", "th": "30", "page": "2"}
        params = parse_list_params(query, options)
        again = parse_list_params(dict(pair.split("=") for pair in list_url(params)[2:].split("&")), options)
        self.assertEqual(params, again)

    def test_export_link_covers_all_pages(self):
        params = dict(DEFAULTS, state="ALL", page=3)
        self.assertEqual(export_url(params), "/export.csv?state=ALL")

    def test_company_link_carries_the_list_filters(self):
        url = company_url("CMP-1", dict(DEFAULTS, state="LAPSED"))
        self.assertEqual(url, "/company/CMP-1?from=state%3DLAPSED")


class ExportTest(TempDirCase):
    def test_export_has_every_filtered_row_in_table_order_and_plain_numbers(self):
        companies = [company(f"E{i:03d}", employee_band="1-10" if i % 2 else "11-50") for i in range(120)]
        payments, allocations = [], []
        for i in range(0, 120, 3):  # every third company has payments, with different volumes
            payments.append(payment(f"E{i:03d}-P", f"E{i:03d}", "2026-05-10 10:00:00", amount=f"{1000 + i}.50"))
        data = make_data(self.folder(), {
            "companies.csv": companies,
            "payments.csv": payments,
            "payment_allocations.csv": allocations,
        })
        query = {"state": "ALL", "size": "1-10", "sort": "volume", "dir": "desc"}
        rows, _ = filtered_sorted_rows(data, query)
        self.assertEqual(len(rows), 60)  # more than one page of 50

        lines = list_csv(rows).strip().split("\n")
        self.assertEqual(len(lines), 61)
        self.assertEqual(
            lines[0],
            "company_id,state,size,industry,erp,main_provider,volume_apr_jun_mxn,"
            "not_auto_count,not_auto_share,billpay_share,contribution_apr_jun_mxn",
        )
        page1 = list_view(data, dict(query, page="1"))["rows"]
        page2 = list_view(data, dict(query, page="2"))["rows"]
        self.assertEqual([l.split(",")[0] for l in lines[1:]], [r["company_id"] for r in page1 + page2])
        # highest volume first, plain numbers (no thousands separator), empties are blank cells
        self.assertEqual(lines[1].split(",")[6], "1117.50")
        last = lines[-1].split(",")
        self.assertEqual((last[6], last[7], last[8]), ("", "", ""))


class ListRouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.app = make_app(os.path.join(cls._tmp.name, "data"), build_focus_rows())

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def get(self, target):
        return get_text(self.app, target)

    def test_focus_card_shows_numbers_and_the_assumption_note(self):
        _, _, html = self.get("/")
        self.assertIn("Linking focus", html)
        self.assertIn("Threshold is our assumption, not part of the case.", html)
        for threshold in (10, 20, 30, 50):
            self.assertIn(f"{threshold}%", html)

    def test_export_route_returns_the_filtered_csv(self):
        status, headers, body = self.get("/export.csv?state=ALL&focus=1&th=20")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn("attachment", headers["content-disposition"])
        ids = [line.split(",")[0] for line in body.strip().split("\n")[1:]]
        self.assertEqual(sorted(ids), ["F1", "F2"])

    def test_invalid_filter_values_do_not_break_the_page_or_the_export(self):
        for query in ("?th=7", "?th=abc", "?offer=maybe", "?focus=2", "?size=%00", "?q=" + "x" * 500, "?provider=%E2%98%83"):
            with self.subTest(query=query):
                self.assertEqual(self.get("/" + query)[0], 200)
                self.assertEqual(self.get("/export.csv" + query)[0], 200)

    def test_empty_result_shows_a_clear_message_and_a_way_out(self):
        _, _, html = self.get("/?state=ALL&q=zzz")
        self.assertIn("No companies match these filters.", html)
        self.assertIn("Clear filters", html)

    def test_filters_are_labelled(self):
        _, _, html = self.get("/")
        for label in ("State", "Size", "ERP", "Channel", "Main provider", "Offer", "Company id"):
            self.assertIn(f"<label>{label}", html)


if __name__ == "__main__":
    unittest.main()
