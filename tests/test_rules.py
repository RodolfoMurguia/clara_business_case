"""Rule tests on small synthetic data. Each test builds its own folder in a temp dir."""
import os
import tempfile
import unittest

from billpay.load import load_tables
from billpay.review import (
    build_review,
    format_money,
    format_share,
    window_is_covered,
)
from tests.support import (
    allocation,
    company,
    coverage,
    economics,
    full_coverage,
    obligation,
    payment,
    two_months_due,
    write_folder,
)


class FolderTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def review(self, rows):
        """Write rows to a temp folder, load it and return {company_id: review row}."""
        folder = write_folder(os.path.join(self._tmp.name, "data"), rows)
        return {r["company_id"]: r for r in build_review(load_tables(folder))}


class RetentionOrderTest(FolderTestCase):
    def test_immature_wins_over_a_recent_payment(self):
        rows = self.review({
            "companies.csv": [company("C1", "2026-02-01 10:00:00")],
            "payments.csv": [payment("P1", "C1", "2026-06-01 10:00:00")],
            "data_coverage.csv": [full_coverage("C1")],
            "obligations.csv": two_months_due("C1"),
        })
        self.assertEqual(rows["C1"]["retention_state"], "IMMATURE")

    def test_activation_boundary_is_2026_01_08_midnight(self):
        rows = self.review({
            "companies.csv": [
                company("BEFORE", "2026-01-07 23:59:59"),
                company("ON", "2026-01-08 00:00:00"),
            ],
            "data_coverage.csv": [full_coverage("BEFORE"), full_coverage("ON")],
            "obligations.csv": two_months_due("BEFORE") + two_months_due("ON"),
        })
        self.assertEqual(rows["BEFORE"]["retention_state"], "LAPSED")
        self.assertEqual(rows["ON"]["retention_state"], "IMMATURE")

    def test_active_beats_insufficient_data(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "payments.csv": [payment("P1", "C1", "2026-06-01 10:00:00")],
            "data_coverage.csv": [coverage("C1", "2026-04-01", "2026-04-10")],
        })
        self.assertEqual(rows["C1"]["retention_state"], "ACTIVE")


class ActivePaymentBoundaryTest(FolderTestCase):
    def test_settled_payment_window_boundaries(self):
        cases = {
            "APR30_2359": ("2026-04-30 23:59:59", "LAPSED"),
            "MAY01_0000": ("2026-05-01 00:00:00", "ACTIVE"),
            "JUL05_2359": ("2026-07-05 23:59:59", "ACTIVE"),
            "JUL06_0000": ("2026-07-06 00:00:00", "LAPSED"),
        }
        companies, payments, coverage_rows, obligations = [], [], [], []
        for cid, (created, _) in cases.items():
            companies.append(company(cid))
            payments.append(payment(f"P-{cid}", cid, created))
            coverage_rows.append(full_coverage(cid))
            obligations += two_months_due(cid)
        rows = self.review({
            "companies.csv": companies,
            "payments.csv": payments,
            "data_coverage.csv": coverage_rows,
            "obligations.csv": obligations,
        })
        for cid, (_, expected) in cases.items():
            with self.subTest(company=cid):
                self.assertEqual(rows[cid]["retention_state"], expected)

    def test_rejected_payment_does_not_activate(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "payments.csv": [payment("P1", "C1", "2026-06-01 10:00:00", status="REJECTED")],
            "data_coverage.csv": [full_coverage("C1")],
            "obligations.csv": two_months_due("C1"),
        })
        self.assertEqual(rows["C1"]["retention_state"], "LAPSED")

    def test_rejected_payment_is_not_in_auto_share(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "payments.csv": [
                payment("P-OK", "C1", "2026-05-01 10:00:00"),
                payment("P-REJ", "C1", "2026-05-02 10:00:00", status="REJECTED"),
            ],
            "payment_allocations.csv": [allocation("A1", "P-OK", "AUTO")],
        })
        # Only the SETTLED payment counts, and it is auto-matched: 0 of 1 unmatched.
        self.assertEqual(rows["C1"]["not_auto_matched_share_3m"], "0.000")


class CoverageRuleTest(FolderTestCase):
    def state_with_coverage(self, periods):
        rows = self.review({
            "companies.csv": [company("C1")],
            "data_coverage.csv": [coverage("C1", s, e, status) for s, e, status in periods],
            "obligations.csv": two_months_due("C1"),
        })
        return rows["C1"]["retention_state"]

    def test_contiguous_periods_cover_the_window(self):
        state = self.state_with_coverage([
            ("2026-03-01", "2026-04-30", "COMPLETE"),
            ("2026-05-01", "2026-06-30", "COMPLETE"),
        ])
        self.assertEqual(state, "LAPSED")

    def test_one_day_gap_is_insufficient_data(self):
        state = self.state_with_coverage([
            ("2026-03-01", "2026-04-30", "COMPLETE"),
            ("2026-05-02", "2026-06-30", "COMPLETE"),
        ])
        self.assertEqual(state, "INSUFFICIENT_DATA")

    def test_partial_period_does_not_cover(self):
        state = self.state_with_coverage([("2026-04-01", "2026-06-30", "PARTIAL")])
        self.assertEqual(state, "INSUFFICIENT_DATA")

    def test_overlapping_periods_cover_the_window(self):
        state = self.state_with_coverage([
            ("2026-04-01", "2026-05-15", "COMPLETE"),
            ("2026-05-10", "2026-06-30", "COMPLETE"),
        ])
        self.assertEqual(state, "LAPSED")

    def test_window_is_covered_pure_function(self):
        import pandas as pd
        ts = pd.Timestamp
        self.assertTrue(window_is_covered([(ts("2026-04-01"), ts("2026-06-30"))]))
        self.assertFalse(window_is_covered([(ts("2026-04-02"), ts("2026-06-30"))]))
        self.assertFalse(window_is_covered([]))


class NotDueRuleTest(FolderTestCase):
    def test_two_obligations_in_one_month_count_as_one_month(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "data_coverage.csv": [full_coverage("C1")],
            "obligations.csv": [
                obligation("O1", "C1", "2026-04-10", "100.00", "OUTSIDE"),
                obligation("O2", "C1", "2026-04-25", "50.00", "BILLPAY"),
            ],
        })
        self.assertEqual(rows["C1"]["retention_state"], "NOT_DUE")

    def test_two_different_months_are_enough(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "data_coverage.csv": [full_coverage("C1")],
            "obligations.csv": two_months_due("C1"),
        })
        self.assertEqual(rows["C1"]["retention_state"], "LAPSED")


class ShareAndMoneyTest(FolderTestCase):
    def test_billpay_share_by_amount(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "obligations.csv": [
                obligation("O1", "C1", "2026-04-10", "100.00", "BILLPAY"),
                obligation("O2", "C1", "2026-05-10", "300.00", "OUTSIDE"),
                obligation("O3", "C1", "2026-06-10", "500.00", "UNKNOWN"),
                obligation("O4", "C1", "2026-07-01", "1000.00", "BILLPAY"),  # out of window
                obligation("O5", "C1", "2026-06-20", "900.00", ""),  # not settled
            ],
        })
        self.assertEqual(rows["C1"]["billpay_share_3m"], "0.250")

    def test_billpay_share_empty_when_no_denominator(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "obligations.csv": [obligation("O1", "C1", "2026-04-10", "100.00", "UNKNOWN")],
        })
        self.assertEqual(rows["C1"]["billpay_share_3m"], "")

    def test_not_auto_share_counts_payments_not_amounts(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "payments.csv": [
                payment("P1", "C1", "2026-04-01 00:00:00", amount="9000.00"),  # AUTO + MANUAL
                payment("P2", "C1", "2026-04-15 10:00:00", amount="1.00"),     # MANUAL only
                payment("P3", "C1", "2026-05-15 10:00:00", amount="1.00"),     # no allocation
                payment("P4", "C1", "2026-06-30 23:59:59", amount="1.00"),     # AUTO in July
                payment("P-OLD", "C1", "2026-03-31 23:59:59"),                  # out of window
            ],
            "payment_allocations.csv": [
                allocation("A1", "P1", "AUTO"),
                allocation("A2", "P1", "MANUAL"),
                allocation("A3", "P2", "MANUAL"),
                allocation("A4", "P4", "AUTO", allocated_at="2026-07-03 12:00:00"),
            ],
        })
        # 4 payments in window, 2 without AUTO (P2, P3). P1 counts once despite two allocations.
        self.assertEqual(rows["C1"]["not_auto_matched_share_3m"], "0.500")

    def test_not_auto_share_empty_when_no_payments(self):
        rows = self.review({"companies.csv": [company("C1")]})
        self.assertEqual(rows["C1"]["not_auto_matched_share_3m"], "")

    def test_contribution_sums_apr_to_jun_only(self):
        rows = self.review({
            "companies.csv": [company("C1")],
            "monthly_economics.csv": [
                economics("C1", "2026-03", "999.00"),
                economics("C1", "2026-04", "10.50"),
                economics("C1", "2026-05", "-3.25"),
                economics("C1", "2026-06", "0.10"),
                economics("C1", "2026-07", "500.00"),
            ],
        })
        self.assertEqual(rows["C1"]["contribution_3m_mxn"], "7.35")

    def test_contribution_zero_when_no_rows_in_window(self):
        rows = self.review({"companies.csv": [company("C1")]})
        self.assertEqual(rows["C1"]["contribution_3m_mxn"], "0.00")

    def test_share_formatting(self):
        self.assertEqual(format_share(1, 3), "0.333")
        self.assertEqual(format_share(2, 3), "0.667")
        self.assertEqual(format_share(1, 1), "1.000")
        self.assertEqual(format_share(0, 0), "")

    def test_money_formatting(self):
        self.assertEqual(format_money(0), "0.00")
        self.assertEqual(format_money(735), "7.35")
        self.assertEqual(format_money(-325), "-3.25")
        self.assertEqual(format_money(1234567), "12345.67")


if __name__ == "__main__":
    unittest.main()
