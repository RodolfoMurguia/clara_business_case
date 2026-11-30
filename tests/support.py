"""Helpers to write small synthetic BillPay folders for the tests."""
import csv
import os

# Real headers of the eight input files (names checked against the data folder).
HEADERS = {
    "companies.csv": [
        "company_id", "activated_at", "acquisition_channel", "offer_code", "offer_ends_at",
        "industry", "state", "employee_band", "finance_team_size", "erp_type",
        "has_own_funds_account", "credit_line_mxn", "analytics_consent",
    ],
    "obligations.csv": [
        "obligation_id", "company_id", "obligation_type", "supplier_id", "source", "issued_at",
        "due_at", "due_source", "amount_mxn", "settled_at", "settled_channel", "channel_source",
    ],
    "payments.csv": [
        "payment_id", "company_id", "created_at", "origin", "batch_id", "funding", "provider",
        "amount_mxn", "status", "fee_mxn",
    ],
    "payment_allocations.csv": [
        "allocation_id", "payment_id", "obligation_id", "allocated_mxn", "method", "allocated_at",
    ],
    "matching_sessions.csv": [
        "session_id", "company_id", "started_at", "minutes", "payments_linked",
    ],
    "data_coverage.csv": [
        "company_id", "source", "period_start", "period_end", "status", "reason",
    ],
    "monthly_economics.csv": [
        "company_id", "month", "settled_payments", "credit_funded_mxn", "payment_fee_revenue_mxn",
        "financing_fee_revenue_mxn", "cost_of_funds_mxn", "provider_cost_mxn", "support_contacts",
        "support_cost_mxn", "contribution_mxn",
    ],
    "dashboard_snapshot.csv": [
        "cohort_month", "tenure_period", "cohort_size", "companies_with_payment",
        "retention_pct", "metric_version",
    ],
}


def write_folder(folder, rows=None):
    """Write all eight files into folder. rows: {file name: [dict, ...]}.

    Files without rows get only a header. Keys missing from a dict are written blank.
    """
    rows = rows or {}
    os.makedirs(folder, exist_ok=True)
    for name, headers in HEADERS.items():
        with open(os.path.join(folder, name), "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows.get(name, []))
    return folder


def company(company_id, activated_at="2025-03-01 10:00:00", **extra):
    row = {
        "company_id": company_id, "activated_at": activated_at,
        "acquisition_channel": "SALES", "offer_code": "", "offer_ends_at": "",
        "industry": "RETAIL", "state": "CDMX", "employee_band": "11-50",
        "finance_team_size": "2", "erp_type": "NONE", "has_own_funds_account": "N",
        "credit_line_mxn": "100000.00", "analytics_consent": "Y",
    }
    row.update(extra)
    return row


def payment(payment_id, company_id, created_at, status="SETTLED", amount="100.00", **extra):
    row = {
        "payment_id": payment_id, "company_id": company_id, "created_at": created_at,
        "status": status, "amount_mxn": amount, "origin": "SINGLE", "batch_id": "",
        "funding": "CREDIT_LINE", "provider": "PROV_A", "fee_mxn": "9.00",
    }
    row.update(extra)
    return row


def obligation(obligation_id, company_id, due_at, amount, channel, **extra):
    row = {
        "obligation_id": obligation_id, "company_id": company_id, "due_at": due_at,
        "amount_mxn": amount, "settled_channel": channel, "obligation_type": "SUPPLIER_INVOICE",
        "supplier_id": "SUP-12345", "source": "SAT_SYNC", "issued_at": "2026-03-01",
    }
    row.update(extra)
    return row


def allocation(allocation_id, payment_id, method, allocated_at="2026-05-10 09:00:00"):
    return {
        "allocation_id": allocation_id, "payment_id": payment_id,
        "method": method, "allocated_at": allocated_at,
    }


def coverage(company_id, start, end, status="COMPLETE", source="SAT_SYNC", reason=""):
    return {
        "company_id": company_id, "source": source, "period_start": start,
        "period_end": end, "status": status, "reason": reason,
    }


def economics(company_id, month, contribution, **extra):
    row = {
        "company_id": company_id, "month": month, "settled_payments": "1",
        "credit_funded_mxn": "0.00", "payment_fee_revenue_mxn": "0.00",
        "financing_fee_revenue_mxn": "0.00", "cost_of_funds_mxn": "0.00",
        "provider_cost_mxn": "0.00", "support_contacts": "0", "support_cost_mxn": "0.00",
        "contribution_mxn": contribution,
    }
    row.update(extra)
    return row


def session(session_id, company_id, started_at, minutes="30", payments_linked="2"):
    return {
        "session_id": session_id, "company_id": company_id, "started_at": started_at,
        "minutes": minutes, "payments_linked": payments_linked,
    }


def full_coverage(company_id):
    """A COMPLETE period that covers the whole 3-month window."""
    return coverage(company_id, "2025-01-01", "2026-07-05")


def two_months_due(company_id):
    """Obligations due in April and May 2026, so the company is not NOT_DUE."""
    return [
        obligation(f"{company_id}-A", company_id, "2026-04-10", "100.00", "OUTSIDE"),
        obligation(f"{company_id}-M", company_id, "2026-05-10", "100.00", "OUTSIDE"),
    ]


def make_app(folder, rows):
    """Write rows to folder, load everything in full mode and return the web app."""
    from billpay.load import load_tables
    from billpay.metrics import Data
    from billpay.web import create_app

    write_folder(folder, rows)
    return create_app(Data(load_tables(folder, full=True)))


def make_data(folder, rows):
    """Same as make_app but returns the Data object (no web)."""
    from billpay.load import load_tables
    from billpay.metrics import Data

    write_folder(folder, rows)
    return Data(load_tables(folder, full=True))
