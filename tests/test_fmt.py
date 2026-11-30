"""Screen formatting."""
import unittest
from decimal import Decimal

import pandas as pd

from billpay.fmt import (
    EMPTY,
    fmt_compact_mxn,
    fmt_date,
    fmt_int,
    fmt_mxn,
    fmt_mxn_full,
    fmt_pct,
    mask_supplier,
)


class FormatTest(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(fmt_date(pd.Timestamp("2026-07-05 23:59:59")), "5 Jul 2026")
        self.assertEqual(fmt_date(None), EMPTY)
        self.assertEqual(fmt_date(pd.NaT), EMPTY)

    def test_money(self):
        self.assertEqual(fmt_mxn(123456789), "1,234,568")  # cents -> whole pesos, half up
        self.assertEqual(fmt_mxn(-5), "0")
        self.assertEqual(fmt_mxn(None), EMPTY)
        self.assertEqual(fmt_mxn_full(123456789), "1,234,567.89")

    def test_compact_money(self):
        self.assertEqual(fmt_compact_mxn(470_000_000), "MXN 4.7M")
        self.assertEqual(fmt_compact_mxn(1_230_000), "MXN 12.3K")
        self.assertEqual(fmt_compact_mxn(85_000), "MXN 850")
        self.assertEqual(fmt_compact_mxn(-470_000_000), "MXN -4.7M")
        self.assertEqual(fmt_compact_mxn(None), EMPTY)

    def test_percentages_have_one_decimal(self):
        self.assertEqual(fmt_pct(Decimal("0.208")), "20.8%")
        self.assertEqual(fmt_pct(Decimal("1")), "100.0%")
        self.assertEqual(fmt_pct(None), EMPTY)

    def test_integers_and_supplier_mask(self):
        self.assertEqual(fmt_int(1234567), "1,234,567")
        self.assertEqual(fmt_int(None), EMPTY)
        self.assertEqual(mask_supplier("SUP-76693"), "SUP-•••93")
        self.assertEqual(mask_supplier("GOV-RCV-INFONAVIT"), "GOV-RCV-INFONAVIT")


if __name__ == "__main__":
    unittest.main()
