"""Read and validate the eight BillPay CSV files.

Every file must exist. Only the columns in REQUIRED_COLUMNS are checked and used;
other columns in the files are ignored.

Problems that make the numbers wrong raise DataError, which names the file, column
and value. Unexpected category values only print a warning to stderr.
"""
import os
import sys
from collections import Counter

import numpy as np
import pandas as pd


class DataError(Exception):
    """A missing file, missing column, empty value, duplicate key, malformed line,
    encoding error or badly formatted value.

    The message always names the file (and the column, when it is one).
    """


TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
DATE_FORMAT = "%Y-%m-%d"
MONTH_FORMAT = "%Y-%m"

# Largest absolute value that fits in int64 once multiplied by 100 (cents).
MAX_CENTS = 9.2e18

# Columns each file must have. Empty list = the file must exist but nothing is read from it.
REQUIRED_COLUMNS = {
    "companies.csv": ["company_id", "activated_at"],
    "obligations.csv": ["company_id", "due_at", "amount_mxn", "settled_channel"],
    "payments.csv": ["payment_id", "company_id", "created_at", "status"],
    "payment_allocations.csv": ["payment_id", "method"],
    "data_coverage.csv": ["company_id", "period_start", "period_end", "status"],
    "monthly_economics.csv": ["company_id", "month", "contribution_mxn"],
    "matching_sessions.csv": [],
    "dashboard_snapshot.csv": [],
}

# Extra columns the dashboard pages read. They are checked only in full mode (when the
# web app will be served), so writing the CSV alone needs no more than before.
WEB_COLUMNS = {
    "companies.csv": [
        "acquisition_channel", "offer_code", "offer_ends_at", "industry", "state",
        "employee_band", "finance_team_size", "erp_type", "has_own_funds_account",
        "credit_line_mxn", "analytics_consent",
    ],
    "obligations.csv": ["obligation_id", "obligation_type", "supplier_id", "source", "issued_at"],
    "payments.csv": ["origin", "batch_id", "funding", "provider", "amount_mxn", "fee_mxn"],
    "data_coverage.csv": ["source", "reason"],
    "monthly_economics.csv": [
        "settled_payments", "credit_funded_mxn", "payment_fee_revenue_mxn",
        "financing_fee_revenue_mxn", "cost_of_funds_mxn", "provider_cost_mxn",
        "support_contacts", "support_cost_mxn",
    ],
    "matching_sessions.csv": ["company_id", "started_at", "minutes", "payments_linked"],
}

# Money and count columns of monthly_economics.csv used by the economics table.
ECONOMICS_MONEY = [
    "credit_funded_mxn", "payment_fee_revenue_mxn", "financing_fee_revenue_mxn",
    "cost_of_funds_mxn", "provider_cost_mxn", "support_cost_mxn",
]
ECONOMICS_COUNTS = ["settled_payments", "support_contacts"]

# Category values the rules expect (confirmed against the case data). Other values
# print a warning. An empty settled_channel is normal for obligations not yet settled.
EXPECTED_VALUES = {
    ("payments.csv", "status"): {"SETTLED", "REJECTED"},
    ("payment_allocations.csv", "method"): {"AUTO", "MANUAL"},
    ("data_coverage.csv", "status"): {"COMPLETE", "PARTIAL", "DISCONNECTED"},
    ("obligations.csv", "settled_channel"): {"BILLPAY", "OUTSIDE", "UNKNOWN", ""},
}


def load_tables(folder, full=False):
    """Return {file name: DataFrame} with the needed columns parsed to types.

    Timestamps and dates use the formats the files use (checked, not guessed).
    Money columns get a companion column in integer cents: amount_mxn -> amount_mxn_cents.
    full=True also checks and parses the columns the dashboard pages use (WEB_COLUMNS).
    """
    if not os.path.isdir(folder):
        raise DataError(f"data folder not found: {folder}")

    tables = {}
    for name, columns in REQUIRED_COLUMNS.items():
        wanted = columns + (WEB_COLUMNS.get(name, []) if full else [])
        tables[name] = _read_csv(folder, name, wanted)

    companies = tables["companies.csv"]
    payments = tables["payments.csv"]
    obligations = tables["obligations.csv"]
    coverage = tables["data_coverage.csv"]
    monthly = tables["monthly_economics.csv"]

    _set_datetime(companies, "companies.csv", "activated_at", TIMESTAMP_FORMAT)
    _set_datetime(payments, "payments.csv", "created_at", TIMESTAMP_FORMAT)
    _set_datetime(obligations, "obligations.csv", "due_at", DATE_FORMAT)
    _add_cents(obligations, "obligations.csv", "amount_mxn")
    _set_datetime(coverage, "data_coverage.csv", "period_start", DATE_FORMAT)
    _set_datetime(coverage, "data_coverage.csv", "period_end", DATE_FORMAT)
    _set_datetime(monthly, "monthly_economics.csv", "month", MONTH_FORMAT)
    _add_cents(monthly, "monthly_economics.csv", "contribution_mxn")
    if full:
        _parse_web_columns(tables)

    _check_unique(companies, "companies.csv", ["company_id"])
    _check_unique(payments, "payments.csv", ["payment_id"])
    _check_unique(monthly, "monthly_economics.csv", ["company_id", "month"])

    for (file, col), expected in EXPECTED_VALUES.items():
        _warn_unexpected(tables[file], file, col, expected)
    return tables


def _read_csv(folder, name, columns):
    path = os.path.join(folder, name)
    if not os.path.isfile(path):
        raise DataError(f"missing file: {path}")
    try:
        df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except pd.errors.EmptyDataError:
        raise DataError(f"{name}: file is empty (no header row)") from None
    except pd.errors.ParserError as exc:
        raise DataError(f"{name}: malformed line: {exc}") from None
    except UnicodeDecodeError as exc:
        raise DataError(f"{name}: encoding error, the file is not valid UTF-8: {exc}") from None
    # pandas silently uses the first column as index when each data line has one more field
    # than the header (for example a trailing comma). That shifts the values, so stop here.
    if not isinstance(df.index, pd.RangeIndex):
        raise DataError(f"{name}: malformed lines: more fields than the header")
    for col in df.columns:
        df[col] = df[col].str.strip()
    for col in columns:
        if col not in df.columns:
            raise DataError(f"{name}: missing column '{col}'")
    return df


def _check_filled(df, file, col):
    empty = df.index[df[col] == ""]
    if len(empty):
        raise DataError(f"{file}: column '{col}' is empty in line {empty[0] + 2}")


def _parse_web_columns(tables):
    """Parse the columns only the dashboard pages use."""
    companies = tables["companies.csv"]
    _set_datetime(companies, "companies.csv", "offer_ends_at", TIMESTAMP_FORMAT, allow_blank=True)
    _add_cents(companies, "companies.csv", "credit_line_mxn")

    payments = tables["payments.csv"]
    _add_cents(payments, "payments.csv", "amount_mxn")
    _add_cents(payments, "payments.csv", "fee_mxn")

    _set_datetime(tables["obligations.csv"], "obligations.csv", "issued_at", DATE_FORMAT)

    sessions = tables["matching_sessions.csv"]
    _set_datetime(sessions, "matching_sessions.csv", "started_at", TIMESTAMP_FORMAT)
    _add_int(sessions, "matching_sessions.csv", "minutes")
    _add_int(sessions, "matching_sessions.csv", "payments_linked")

    monthly = tables["monthly_economics.csv"]
    for col in ECONOMICS_MONEY:
        _add_cents(monthly, "monthly_economics.csv", col)
    for col in ECONOMICS_COUNTS:
        _add_int(monthly, "monthly_economics.csv", col)


def _set_datetime(df, file, col, fmt, allow_blank=False):
    text = df[col]
    if allow_blank:
        text = text.where(text != "", np.nan)  # blank -> missing -> NaT
    else:
        _check_filled(df, file, col)
    try:
        df[col] = pd.to_datetime(text, format=fmt)
    except (ValueError, TypeError) as exc:
        raise DataError(f"{file}: column '{col}' does not match format {fmt}: {exc}") from None


def _add_int(df, file, col):
    """Replace a column of digits with int64 values. Blank or fractional values are errors."""
    _check_filled(df, file, col)
    numbers = pd.to_numeric(df[col], errors="coerce")
    values = numbers.to_numpy(dtype=float)
    bad = df.index[~np.isfinite(values) | (values != np.round(values)) | (np.abs(values) >= MAX_CENTS)]
    if len(bad):
        raise DataError(
            f"{file}: column '{col}' must be a whole number, "
            f"line {bad[0] + 2}: {df.at[bad[0], col]!r}"
        )
    df[col] = numbers.astype("int64")


def _add_cents(df, file, col):
    _check_filled(df, file, col)
    cents = pd.to_numeric(df[col], errors="coerce") * 100
    values = cents.to_numpy(dtype=float)
    bad = df.index[~np.isfinite(values) | (np.abs(values) >= MAX_CENTS)]
    if len(bad):
        raise DataError(
            f"{file}: column '{col}' must be a finite number within range, "
            f"line {bad[0] + 2}: {df.at[bad[0], col]!r}"
        )
    df[col + "_cents"] = cents.round().astype("int64")


def _check_unique(df, file, key_cols):
    duplicated = df.duplicated(subset=key_cols, keep=False)
    if not duplicated.any():
        return
    first = df.index[duplicated][0]
    same_key = df.index[(df[key_cols] == df.loc[first, key_cols]).all(axis=1)]
    key_text = ", ".join(f"{c}={df.at[first, c]}" for c in key_cols)
    lines = ", ".join(str(i + 2) for i in same_key)
    raise DataError(f"{file}: duplicate {' + '.join(key_cols)} ({key_text}) in lines {lines}")


def _warn_unexpected(df, file, col, expected):
    unexpected = Counter(v for v in df[col] if v not in expected)
    if unexpected:
        seen = ", ".join(f"{v!r}: {n}" for v, n in unexpected.most_common())
        allowed = ", ".join(repr(v) if v else "(empty)" for v in sorted(expected))
        print(
            f"warning: {file}: unexpected {col} values {seen} (expected {allowed})",
            file=sys.stderr,
        )
