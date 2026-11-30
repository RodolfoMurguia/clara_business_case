"""End-to-end and input validation tests. They run run.py as a user would."""
import csv
import os
import subprocess
import sys
import tempfile
import unittest

from billpay.load import DataError, load_tables
from tests.support import (
    HEADERS,
    allocation,
    company,
    economics,
    full_coverage,
    obligation,
    payment,
    two_months_due,
    write_folder,
)

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_PY = os.path.join(APP_DIR, "run.py")


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out_dir = os.path.join(self._tmp.name, "out")
        os.makedirs(self.out_dir)
        self.data_dir = write_folder(os.path.join(self._tmp.name, "data"), {
            "companies.csv": [company("C1"), company("C2"), company("C3", "2026-02-01 09:00:00")],
            "data_coverage.csv": [full_coverage("C1"), full_coverage("C2")],
            "obligations.csv": two_months_due("C1") + two_months_due("C2") + [
                obligation("O-B", "C1", "2026-04-20", "250.00", "BILLPAY"),
                obligation("O-O", "C1", "2026-05-20", "750.00", "OUTSIDE"),
            ],
            "payments.csv": [
                payment("P1", "C1", "2026-05-20 10:00:00"),
                payment("P2", "C2", "2026-04-02 10:00:00"),
            ],
            "payment_allocations.csv": [allocation("A1", "P1", "AUTO")],
            "monthly_economics.csv": [economics("C1", "2026-04", "12.00")],
        })

    def run_app(self, folder):
        return subprocess.run(
            [sys.executable, RUN_PY, folder, "--no-serve"],
            cwd=self.out_dir, capture_output=True, text=True, check=False,
        )

    def test_writes_one_row_per_company_in_current_directory(self):
        result = self.run_app(self.data_dir)
        self.assertEqual(result.returncode, 0, result.stderr)

        out_file = os.path.join(self.out_dir, "company_review.csv")
        with open(out_file, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(
            list(rows[0].keys()),
            ["company_id", "retention_state", "billpay_share_3m",
             "not_auto_matched_share_3m", "contribution_3m_mxn"],
        )
        by_id = {r["company_id"]: r for r in rows}
        self.assertEqual(sorted(by_id), ["C1", "C2", "C3"])

        self.assertEqual(by_id["C1"]["retention_state"], "ACTIVE")
        # BILLPAY 250 of (100 + 100 + 250 + 750) = 1200 -> 0.2083... -> 0.208
        self.assertEqual(by_id["C1"]["billpay_share_3m"], "0.208")
        self.assertEqual(by_id["C1"]["not_auto_matched_share_3m"], "0.000")
        self.assertEqual(by_id["C1"]["contribution_3m_mxn"], "12.00")

        self.assertEqual(by_id["C2"]["retention_state"], "LAPSED")
        # C2 has two OUTSIDE obligations and no BILLPAY one: 0 of 200 -> 0.000
        self.assertEqual(by_id["C2"]["billpay_share_3m"], "0.000")
        self.assertEqual(by_id["C2"]["not_auto_matched_share_3m"], "1.000")
        self.assertEqual(by_id["C2"]["contribution_3m_mxn"], "0.00")

        self.assertEqual(by_id["C3"]["retention_state"], "IMMATURE")

    def test_prints_path_and_counts_by_state(self):
        result = self.run_app(self.data_dir)
        self.assertIn("company_review.csv", result.stdout)
        self.assertIn("ACTIVE: 1", result.stdout)
        self.assertIn("IMMATURE: 1", result.stdout)
        self.assertIn("LAPSED: 1", result.stdout)

    def test_missing_file_fails_with_clear_message(self):
        os.remove(os.path.join(self.data_dir, "payment_allocations.csv"))
        result = self.run_app(self.data_dir)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("payment_allocations.csv", result.stderr)

    def test_missing_column_fails_with_clear_message(self):
        path = os.path.join(self.data_dir, "obligations.csv")
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        headers = [h for h in HEADERS["obligations.csv"] if h != "settled_channel"]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        result = self.run_app(self.data_dir)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("obligations.csv", result.stderr)
        self.assertIn("settled_channel", result.stderr)

    def test_usage_error_without_folder(self):
        result = subprocess.run(
            [sys.executable, RUN_PY], cwd=self.out_dir, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)


class LoadValidationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_missing_folder(self):
        with self.assertRaises(DataError) as ctx:
            load_tables(os.path.join(self._tmp.name, "nope"))
        self.assertIn("nope", str(ctx.exception))

    def test_bad_timestamp_names_file_and_column(self):
        folder = write_folder(os.path.join(self._tmp.name, "d"), {
            "companies.csv": [company("C1", "08/01/2026 10:00")],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        self.assertIn("companies.csv", str(ctx.exception))
        self.assertIn("activated_at", str(ctx.exception))

    def test_blank_required_date_is_an_error(self):
        folder = write_folder(os.path.join(self._tmp.name, "d"), {
            "companies.csv": [company("C1", "")],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        self.assertIn("activated_at", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()


class ServeModeValidationTest(unittest.TestCase):
    """Data problems must stop run.py before any server starts."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out_dir = os.path.join(self._tmp.name, "out")
        os.makedirs(self.out_dir)
        self.data_dir = write_folder(os.path.join(self._tmp.name, "data"), {"companies.csv": [company("C1")]})

    def run_app(self, *flags):
        # A hang here would mean a server was started, so the timeout is part of the test.
        return subprocess.run(
            [sys.executable, RUN_PY, self.data_dir, *flags],
            cwd=self.out_dir, capture_output=True, text=True, timeout=60, check=False,
        )

    def drop_column(self, name, column):
        path = os.path.join(self.data_dir, name)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        headers = [h for h in HEADERS[name] if h != column]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    def test_missing_file_does_not_start_the_server(self):
        os.remove(os.path.join(self.data_dir, "payments.csv"))
        result = self.run_app("--no-browser")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("payments.csv", result.stderr)
        self.assertNotIn("Dashboard:", result.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.out_dir, "company_review.csv")))

    def test_column_only_the_web_uses_stops_serve_mode_but_not_the_csv(self):
        self.drop_column("companies.csv", "offer_code")
        served = self.run_app("--no-browser")
        self.assertNotEqual(served.returncode, 0)
        self.assertIn("companies.csv", served.stderr)
        self.assertIn("offer_code", served.stderr)
        self.assertNotIn("Dashboard:", served.stdout)
        csv_only = self.run_app("--no-serve")
        self.assertEqual(csv_only.returncode, 0, csv_only.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.out_dir, "company_review.csv")))

    def test_no_serve_exits_with_code_zero_and_prints_the_path_and_counts(self):
        result = self.run_app("--no-serve")
        self.assertEqual(result.returncode, 0)
        self.assertIn("company_review.csv", result.stdout)
        self.assertIn("IMMATURE:", result.stdout)
