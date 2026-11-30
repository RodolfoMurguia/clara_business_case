# BillPay Review

A local dashboard for the "Payments Mexico" case. It is used by Customer Success to find
**ACTIVE companies whose payments are not linked automatically**, open a company, and see
what to fix. Everything else on screen is context for that decision.

It also writes `company_review.csv` (one row per company: retention state, BillPay share,
not-auto-matched share and contribution for Apr–Jun 2026).

## Quick start

```sh
./start.sh data                # data/ holds the eight CSV files
```

The first run creates `.venv` and installs `requirements.txt`. The browser opens when the
server answers. Press Ctrl+C to stop.

Only the CSV (no web server), with dependencies already installed:

```sh
python3 run.py data --no-serve
```

Options: `--no-serve`, `--no-browser`, `--port 8000` (if the port is busy, the next free one is used).

**Network is needed once, for the install. After that it runs fully offline:** no CDN,
no remote fonts, no analytics. CSS, JS and charts are served from this repository.

`company_review.csv` is written to the current directory. A problem in the data (missing file
or column, duplicate key, bad number or date, bad encoding) prints the file and column and exits
with a non-zero code before any server starts. Use any folder with the same files and columns.

## Tests

```sh
.venv/bin/python -m unittest
```

Tests use small synthetic data. They do not pin any count from the case.

## Project layout

```
start.sh  run.py  requirements.txt  README.md  .gitignore
billpay/   load.py (read and validate) · review.py (the five columns) · metrics.py (dashboard numbers)
           charts.py (SVG) · web.py (routes) · config.py · fmt.py · templates/ · static/
tests/     unittest, synthetic data
data/      the eight CSV files (not in git)
```

## Screens

- **List (`/`)**: retention cards (click to filter, tooltip with the rule), two LAPSED
  comparisons, the **linking focus** card, and the table "Who to call first". Filters, order and
  page are in the URL, so a link can be shared. *Export CSV* downloads every filtered row in
  table order. *Clear filters* shows all companies.
- **Company (`/company/{id}`)**: header, a rule-based "Why this state" sentence, the review
  columns with their fixed windows, a period selector (30 days / 90 days / all time), **Payments
  to fix** (with CSV export), volume and fees, how they pay, invoices and obligations, data
  connection timeline, manual matching time and monthly economics. *Back* keeps the list filters.

## Definitions

- **Settled payment**: `status = SETTLED`. Rejected payments add no volume or fees and are counted apart.
- **Link status**: AUTO (at least one AUTO allocation), MANUAL (allocations, none AUTO),
  UNLINKED (no allocation). **Not auto-matched** = MANUAL + UNLINKED, the same base as the
  `not_auto_matched_share_3m` column. One function in `billpay/review.py` defines it.
- **Volume** = sum of `amount_mxn` of settled payments. **Fees** = sum of `fee_mxn` of settled
  payments only. Revenue and costs come from `monthly_economics.csv`. **Contribution** is monthly only.
- The five review columns use their own fixed windows (Apr–Jun 2026 or the rule's window) and
  do not change with the period selector. They are computed only in `billpay/review.py`.

## Assumptions

- "Now" is 2026-07-06 09:00 (Mexico City). Data runs through 2026-07-05 23:59:59. The system clock is never used.
- Coverage counts any `COMPLETE` period, whatever the source. "Through day X" includes all of that day.
- No economics rows in a window is `0.00`. July has no rows and none are invented.
- Selector windows: 30 days = 2026-06-06 to the cutoff (daily chart); 90 days = 2026-04-07 to the
  cutoff (weekly chart); all time = everything (monthly chart). The windows end at the cutoff.
- **Linking focus threshold** (10, 20, 30, 50%; default 20%) **is our assumption, not part of the
  case.** The threshold is inclusive and uses the `not_auto_matched_share_3m` value (3 decimals).
  A company with no settled payments in Apr–Jun has no share and is left out.
- Invoices and obligations are filtered by **issue date**. Government obligations have an issue date
  too, so the same rule applies to all. "Not known as paid" does not mean unpaid.
- Table filters combine (all must match). Empty values show a dash and always sort last.
- Companies without `analytics_consent = Y` show "Not measured", not zero.
- The data is loaded once at startup. Restart to read changed files.

## Known limits

- Local use only: no login, no editing, no database, no deployment.
- Charts are static SVG (no zoom or hover details beyond tooltips).
- Layout was checked in Chrome at 1280 px and 390 px. Other browsers were not checked.
- `requirements.txt` keeps `pandas>=2.2.2,<2.4` for Python 3.9 to 3.13 and uses pandas 3.1 on
  Python 3.14+ (older pandas has no wheels there). It was tested with Python 3.15.2, pandas 3.1.1,
  FastAPI 0.165.0, Starlette 1.10.0, uvicorn 0.55.0 and Jinja2 3.1.6. **Python 3.9 to 3.13 and the
  pandas 2.x pin were not run.** The code was only checked for 3.9 syntax.
- The case data was committed to this repository before this work started. It is now ignored, but it
  remains in the earlier history.

## AI output I checked or discarded

