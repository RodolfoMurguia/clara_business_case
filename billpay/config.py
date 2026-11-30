"""Dashboard settings: cutoff, selector windows, linking threshold and page sizes.

The calculation windows of the five review columns live in review.py (they are part of
the case rules). This file only holds what the web pages add on top.
"""
import pandas as pd

# "Now" is 2026-07-06 09:00 Mexico City. The app never reads the system clock.
NOW = pd.Timestamp("2026-07-06 09:00:00")

# Data runs through 2026-07-05 23:59:59, so the exclusive end is the next midnight.
DATA_UNTIL = pd.Timestamp("2026-07-06 00:00:00")

# Selector windows: key -> (label, first moment, exclusive end). None = from the beginning.
WINDOWS = {
    "30d": ("Last 30 days", pd.Timestamp("2026-06-06 00:00:00"), DATA_UNTIL),
    "90d": ("Last 90 days", pd.Timestamp("2026-04-07 00:00:00"), DATA_UNTIL),
    "all": ("All time", None, DATA_UNTIL),
}
DEFAULT_WINDOW = "all"

# Chart bucket for each window: daily, weekly or monthly.
WINDOW_BUCKET = {"30d": "day", "90d": "week", "all": "month"}

# Linking focus threshold, in percent. This is our assumption, not part of the case.
THRESHOLDS = [10, 20, 30, 50]
DEFAULT_THRESHOLD = 20

LIST_PAGE_SIZE = 50
DETAIL_PAGE_SIZE = 25
RECENT_OBLIGATIONS = 25
