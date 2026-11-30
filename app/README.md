# BillPay company review (step 1: calculation and CSV)

Reads the eight BillPay CSV exports and writes `company_review.csv`: one row per company
with its retention state and three 3-month metrics. This step is the calculation and the
CSV only. There is no web interface and no server.

## Install (once, needs network)

Use Python 3.12 (see the note below), then from this folder:

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The only dependency is `pandas>=2.2.2,<2.4` (see `requirements.txt`).

Note: on Python 3.15 there is no prebuilt pandas 2.3 wheel. In testing, `pandas 2.3.3`
built from source on Python 3.15.2 crashed (segmentation fault) on a plain
`pd.to_datetime` call. Use an interpreter that pandas 2.2/2.3 supports.

## Run

```sh
.venv/bin/python run.py <data_folder>
```

`<data_folder>` must contain the eight files: `companies.csv`, `obligations.csv`,
`payments.csv`, `payment_allocations.csv`, `matching_sessions.csv`, `data_coverage.csv`,
`monthly_economics.csv`, `dashboard_snapshot.csv`.

The script writes `company_review.csv` to the **current directory**, prints its full path,
and prints the number of companies per `retention_state`. It needs no network access.

If a file or column is missing, or a value cannot be read, it prints a message naming the
file (and column) and exits with code 1. A wrong number of arguments exits with code 2.

Output columns: `company_id`, `retention_state`, `billpay_share_3m`,
`not_auto_matched_share_3m`, `contribution_3m_mxn`. Shares have 3 decimals, money has
2 decimals, decimal point, no thousands separator. An empty share means its denominator was
zero.

## Tests

```sh
.venv/bin/python -m unittest -v
```

The tests use small synthetic folders written to temporary directories, not the case data.
They cover rule order, date boundaries, coverage periods, due months, the share and money
formulas, input validation, and an end-to-end run of `run.py`.

## Assumptions and decisions

Fixed by the brief:

- "Now" is 2026-07-06 09:00 (Mexico City). The data is taken as it is at the cutoff, so
  settlements and links made in July count.
- Retention rules are applied in order; the first match wins:
  1. `IMMATURE`: `activated_at >= 2026-01-08 00:00:00`.
  2. `ACTIVE`: a `SETTLED` payment created in `[2026-05-01, 2026-07-06)`.
  3. `INSUFFICIENT_DATA`: a day in `[2026-04-01, 2026-07-01)` is not inside a `COMPLETE` period.
  4. `NOT_DUE`: fewer than two of April, May and June 2026 have an obligation with `due_at` in that month.
  5. `LAPSED`: everything else.
- `billpay_share_3m`: obligations with `due_at` in `[2026-04-01, 2026-07-01)` and
  `settled_channel` `BILLPAY` or `OUTSIDE`. Amount-weighted.
- `not_auto_matched_share_3m`: `SETTLED` payments created in `[2026-04-01, 2026-07-01)`.
  Counted by payment. A payment counts as auto-matched if it has any `AUTO` allocation,
  with no date filter on allocations.
- `contribution_3m_mxn`: sum of `contribution_mxn` for 2026-04, 2026-05 and 2026-06.

Decisions made for this step:

- Coverage counts any `COMPLETE` period of the company, whatever its `source`
  (`SAT_SYNC` or `ERP_SYNC`). `PARTIAL` and `DISCONNECTED` periods do not count.
- Overlapping or contiguous periods are merged. A gap of one day or more breaks coverage.
- "Through day X" includes all of day X, implemented as "less than the next day".
- No economics rows in the window gives `0.00`.
- Obligations with `settled_channel` `UNKNOWN` or blank are left out of the BillPay share
  (both numerator and denominator).
- Money is summed in integer cents and shares are rounded half-up, so output does not
  depend on float rounding.
- Only the columns the rules read are checked. `matching_sessions.csv` and
  `dashboard_snapshot.csv` must exist but are not read.
- Timestamps and dates are parsed with the formats the files use
  (`%Y-%m-%d %H:%M:%S`, `%Y-%m-%d`, `%Y-%m`). A value in another format is an error.

## AI output I checked or discarded

