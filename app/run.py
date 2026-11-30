"""Compute company_review.csv from a folder with the BillPay CSV files.

Usage:
    python3 run.py <data_folder>

The output file is written to the current directory.
"""
import csv
import os
import sys
from collections import Counter

from billpay.load import DataError, load_tables
from billpay.review import RETENTION_STATES, build_review

OUTPUT_NAME = "company_review.csv"
COLUMNS = [
    "company_id",
    "retention_state",
    "billpay_share_3m",
    "not_auto_matched_share_3m",
    "contribution_3m_mxn",
]


def main(argv):
    if len(argv) != 2:
        print("usage: python3 run.py <data_folder>", file=sys.stderr)
        return 2
    try:
        tables = load_tables(argv[1])
    except DataError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    rows = build_review(tables)
    out_path = os.path.join(os.getcwd(), OUTPUT_NAME)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter(row["retention_state"] for row in rows)
    print(f"wrote {out_path} ({len(rows)} companies)")
    for state in RETENTION_STATES:
        print(f"  {state}: {counts.get(state, 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
