"""Input validation: duplicate keys, unexpected values (warnings), and bad numbers,
malformed lines and encoding errors (DataError)."""
import contextlib
import io
import os
import tempfile
import unittest

from billpay.load import DataError, load_tables
from tests.support import (
    HEADERS,
    allocation,
    company,
    economics,
    obligation,
    payment,
    write_folder,
)


class ValidationTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.counter = 0

    def folder(self, rows=None):
        self.counter += 1
        return write_folder(os.path.join(self._tmp.name, f"d{self.counter}"), rows)

    def load_stderr(self, folder):
        """Load the folder; return (tables, stderr text)."""
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            tables = load_tables(folder)
        return tables, buf.getvalue()

    def write_raw(self, folder, name, data):
        mode = "wb" if isinstance(data, bytes) else "w"
        kwargs = {} if isinstance(data, bytes) else {"encoding": "utf-8"}
        with open(os.path.join(folder, name), mode, **kwargs) as fh:
            fh.write(data)


class DuplicateKeyTest(ValidationTestCase):
    def test_duplicate_company_id_is_an_error(self):
        folder = self.folder({
            "companies.csv": [company("CMP-1"), company("CMP-2"), company("CMP-1")],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        message = str(ctx.exception)
        self.assertIn("companies.csv", message)
        self.assertIn("company_id", message)
        self.assertIn("CMP-1", message)

    def test_duplicate_payment_id_is_an_error(self):
        folder = self.folder({
            "payments.csv": [
                payment("PAY-1", "CMP-1", "2026-05-01 10:00:00"),
                payment("PAY-1", "CMP-2", "2026-05-02 10:00:00"),
            ],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        message = str(ctx.exception)
        self.assertIn("payments.csv", message)
        self.assertIn("payment_id", message)
        self.assertIn("PAY-1", message)

    def test_duplicate_company_month_is_an_error(self):
        folder = self.folder({
            "monthly_economics.csv": [
                economics("CMP-1", "2026-04", "1.00"),
                economics("CMP-1", "2026-05", "2.00"),
                economics("CMP-1", "2026-04", "3.00"),
            ],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        message = str(ctx.exception)
        self.assertIn("monthly_economics.csv", message)
        self.assertIn("company_id", message)
        self.assertIn("2026-04", message)


class UnexpectedValueWarningTest(ValidationTestCase):
    def test_unexpected_status_warns_but_loads(self):
        folder = self.folder({
            "payments.csv": [payment("PAY-1", "CMP-1", "2026-05-01 10:00:00", status="PENDING")],
        })
        tables, stderr = self.load_stderr(folder)
        self.assertEqual(len(tables["payments.csv"]), 1)
        self.assertIn("payments.csv", stderr)
        self.assertIn("status", stderr)
        self.assertIn("PENDING", stderr)

    def test_expected_values_do_not_warn(self):
        folder = self.folder({
            "companies.csv": [company("CMP-1")],
            "payments.csv": [
                payment("PAY-1", "CMP-1", "2026-05-01 10:00:00", status="SETTLED"),
                payment("PAY-2", "CMP-1", "2026-05-02 10:00:00", status="REJECTED"),
            ],
            "payment_allocations.csv": [],
            "data_coverage.csv": [
                {"company_id": "CMP-1", "period_start": "2025-01-01",
                 "period_end": "2026-07-05", "status": "COMPLETE"},
                {"company_id": "CMP-1", "period_start": "2025-01-01",
                 "period_end": "2026-07-05", "status": "PARTIAL"},
                {"company_id": "CMP-1", "period_start": "2025-01-01",
                 "period_end": "2026-07-05", "status": "DISCONNECTED"},
            ],
            "obligations.csv": [
                obligation("O-1", "CMP-1", "2026-04-10", "1.00", "BILLPAY"),
                obligation("O-2", "CMP-1", "2026-04-11", "1.00", "OUTSIDE"),
                obligation("O-3", "CMP-1", "2026-04-12", "1.00", "UNKNOWN"),
                obligation("O-4", "CMP-1", "2026-04-13", "1.00", ""),
            ],
        })
        _, stderr = self.load_stderr(folder)
        self.assertEqual(stderr, "")


class BadNumberAndFormatTest(ValidationTestCase):
    def test_infinite_amount_is_a_data_error(self):
        folder = self.folder({
            "obligations.csv": [obligation("O-1", "CMP-1", "2026-04-10", "inf", "BILLPAY")],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        message = str(ctx.exception)
        self.assertIn("obligations.csv", message)
        self.assertIn("amount_mxn", message)

    def test_amount_that_overflows_when_scaled_is_a_data_error(self):
        folder = self.folder({
            "monthly_economics.csv": [economics("CMP-1", "2026-04", "1e308")],
        })
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        message = str(ctx.exception)
        self.assertIn("monthly_economics.csv", message)
        self.assertIn("contribution_mxn", message)

    def test_malformed_line_is_a_data_error(self):
        folder = self.folder({"companies.csv": [company("CMP-1")]})
        header = ",".join(HEADERS["companies.csv"])
        extra = ",".join(["CMP-2", "2025-03-01 10:00:00"] + ["x"] * (len(HEADERS["companies.csv"]) - 1))
        self.write_raw(folder, "companies.csv", f"{header}\n{extra},too-many\n")
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        self.assertIn("companies.csv", str(ctx.exception))
        self.assertIn("malformed", str(ctx.exception))

    def test_trailing_comma_on_every_line_is_a_data_error(self):
        folder = self.folder({
            "payment_allocations.csv": [allocation("A-1", "P-1", "AUTO")],
        })
        header = ",".join(HEADERS["payment_allocations.csv"])
        lines = [header] + [
            ",".join(["A-1", "P-1", "O-1", "10.00", "AUTO", "2026-05-01 10:00:00"]) + ","
            for _ in range(2)
        ]
        self.write_raw(folder, "payment_allocations.csv", "\n".join(lines) + "\n")
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        self.assertIn("payment_allocations.csv", str(ctx.exception))
        self.assertIn("more fields than the header", str(ctx.exception))

    def test_encoding_error_is_a_data_error(self):
        folder = self.folder({"companies.csv": [company("CMP-1")]})
        header = ",".join(HEADERS["companies.csv"]).encode("ascii")
        row = b"CMP-\xff,2025-03-01 10:00:00" + b",x" * (len(HEADERS["companies.csv"]) - 2) + b"\n"
        self.write_raw(folder, "companies.csv", header + b"\n" + row)
        with self.assertRaises(DataError) as ctx:
            load_tables(folder)
        self.assertIn("companies.csv", str(ctx.exception))
        self.assertIn("UTF-8", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
