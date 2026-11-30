# BillPay Review

BillPay Review reads the data files provided by Clara and builds the **company review**:
the status of every account at a cut-off date (data through 5 Jul 2026, "now" is 6 Jul 2026
09:00 Mexico City).

**Dashboard feature added by Rodolfo Murguía.** On top of the report, a local dashboard lets
Operations, Customer Success and Product follow each client in one place: its retention
status, the effort and volume it generates, the impact of operations (for example payments
that are not linked automatically) and any interruptions in its data integrations. It is a
retention and monitoring board to review a client together with those teams.

## Requirements

- Python 3.9 or newer.
- Internet access **once**, to install dependencies. After that it runs offline.

## Run it

Put the eight data files in a folder (this guide uses `data/`), then run one of these from
the repository root. The first run creates `.venv` and installs everything by itself.

**With the dashboard** (writes the report and opens the dashboard in your browser):

```sh
./start.sh data
```

Press Ctrl+C to stop it.

**Report only, no dashboard:**

```sh
./start.sh data --no-serve
```

### Where is the report?

The report is `company_review.csv`. It is written to the **folder where you run the command**
(the repository root if you follow this guide). The command prints the full path and how many
companies are in each retention state.

### Options

| Option | What it does |
|---|---|
| `--no-serve` | Write the report and exit. No dashboard. |
| `--no-browser` | Start the dashboard without opening the browser. |
| `--port 8000` | First port to try. If it is busy, the next free one is used. |

### If something goes wrong

- `error: ...` names the file and column with the problem. Fix the data and run again; nothing
  is written and no dashboard starts.
- "Python 3.9 or newer is required": install a newer Python and run again.
- After changing code or data, stop the dashboard (Ctrl+C) and start it again. Data is read
  once at startup.

## Input data

The eight files provided by Clara, in the folder you pass to the command:

| File | What it has |
|---|---|
| `companies.csv` | One row per company: activation date and profile. |
| `payments.csv` | Payments and their status. |
| `payment_allocations.csv` | How payments were linked to obligations (AUTO or MANUAL). |
| `obligations.csv` | Invoices and obligations: due date, amount, settlement channel. |
| `data_coverage.csv` | Periods in which each company's data connection was complete, partial or disconnected. |
| `monthly_economics.csv` | Monthly revenue, costs and contribution per company. |
| `matching_sessions.csv` | Manual matching sessions and their minutes. |
| `dashboard_snapshot.csv` | Cohort snapshot from the case. It must exist but is not used. |

Any folder with the same files and columns works.

## What the report contains

One row per company in `companies.csv`:

| Column | Meaning |
|---|---|
| `company_id` | The company. |
| `retention_state` | The first rule that applies, in the order below. |
| `billpay_share_3m` | Share of obligations due Apr–Jun 2026 that were settled through BillPay (by amount). Empty if there are none. |
| `not_auto_matched_share_3m` | Share of settled payments created Apr–Jun 2026 with no AUTO link (by number of payments). Empty if there are none. |
| `contribution_3m_mxn` | Contribution for Apr, May and Jun 2026. |

Retention states:

1. `IMMATURE`: activated on or after 8 Jan 2026.
2. `ACTIVE`: at least one settled payment from 1 May to 5 Jul 2026.
3. `INSUFFICIENT_DATA`: some day from 1 Apr to 30 Jun 2026 has no COMPLETE data coverage.
4. `NOT_DUE`: fewer than two of Apr, May and Jun 2026 have an obligation due.
5. `LAPSED`: everything else.

## The dashboard

- **List (`/`)**: companies by retention state, where LAPSED concentrates, the **linking
  focus** (ACTIVE companies whose payments are not auto-matched) and the table "Who to call
  first", with filters, ordering and CSV export.
- **Company (`/company/{id}`)**: why it has its state, volume and fees, how it pays, invoices
  and obligations, data connection timeline, manual matching time, monthly economics and the
  payments to fix.

The linking-focus threshold (10, 20, 30 or 50%) is our assumption, not part of the case.

## Tests

```sh
.venv/bin/python -m unittest
```

## Assumptions

- Coverage counts any COMPLETE period, whatever its source. "Through day X" includes all of day X.
- No economics rows in a window means `0.00`. July has no rows and none are invented.
- Dashboard periods: 30 days (from 6 Jun 2026), 90 days (from 7 Apr 2026) or all time.
- Invoices are filtered by issue date. "Not known as paid" does not mean unpaid.
- Companies without analytics consent show "Not measured", not zero.

## Known limits

- Local use only: no login, no editing, no database.
- Checked with Python 3.15 and pandas 3.1 only. `requirements.txt` also allows Python 3.9 to
  3.13 with pandas 2.2 or 2.3, but those were not run.
- Layout checked in Chrome only.
- The case data was committed to this repository before the dashboard was built. It is now
  ignored but remains in the earlier history.

## Project layout

```
start.sh  run.py  requirements.txt  README.md
billpay/   load.py · review.py (the report) · metrics.py · charts.py · web.py · templates/ · static/
tests/     unittest, synthetic data
data/      the eight files (not in git)
```

## AI output I checked or discarded

