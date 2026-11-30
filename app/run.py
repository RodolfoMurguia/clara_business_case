"""Compute company_review.csv from a folder with the BillPay CSV files, then serve the dashboard.

Usage:
    python3 run.py <data_folder> [--no-serve] [--no-browser] [--port 8000]

The CSV is written to the current directory. With --no-serve the program stops after that.
"""
import argparse
import csv
import os
import socket
import sys
import threading
import time
import webbrowser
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
HOST = "127.0.0.1"


def main(argv):
    parser = argparse.ArgumentParser(description="BillPay Review: write company_review.csv and serve the dashboard.")
    parser.add_argument("data_folder", help="folder with the eight BillPay CSV files")
    parser.add_argument("--no-serve", action="store_true", help="write the CSV and exit")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--port", type=int, default=8000, help="first port to try (default 8000)")
    args = parser.parse_args(argv[1:])

    try:
        tables = load_tables(args.data_folder, full=not args.no_serve)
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

    if args.no_serve:
        return 0
    return serve(tables, args.port, open_browser=not args.no_browser)


def serve(tables, first_port, open_browser):
    # Imported here so --no-serve works with only pandas installed.
    import uvicorn

    from billpay.metrics import Data
    from billpay.web import create_app

    port = find_free_port(first_port)
    if port != first_port:
        print(f"port {first_port} is busy, using {port}")
    app = create_app(Data(tables))
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="warning"))

    url = f"http://{HOST}:{port}/"
    threading.Thread(target=announce_when_ready, args=(server, url, open_browser), daemon=True).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass  # Ctrl+C: uvicorn has already shut down cleanly
    print("Stopped.")
    return 0


def find_free_port(first_port, tries=50):
    """First port from first_port up with nothing listening on it."""
    for port in range(first_port, first_port + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.2)
            if probe.connect_ex((HOST, port)) != 0:
                return port
    raise SystemExit(f"error: no free port found from {first_port} to {first_port + tries - 1}")


def announce_when_ready(server, url, open_browser):
    """Print the URL and open the browser once the server accepts connections."""
    deadline = time.time() + 30
    while not server.started:
        if time.time() > deadline:
            return
        time.sleep(0.05)
    print(f"Dashboard: {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass  # no browser available: keep serving


if __name__ == "__main__":
    sys.exit(main(sys.argv))
