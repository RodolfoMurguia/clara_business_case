"""run.py as a real server: URL, port fallback, clean Ctrl+C. Uses the loopback interface only."""
import os
import queue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

from tests.support import company, write_folder

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_PY = os.path.join(APP_DIR, "run.py")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = write_folder(os.path.join(self._tmp.name, "data"), {"companies.csv": [company("C1")]})
        self.out_dir = os.path.join(self._tmp.name, "out")
        os.makedirs(self.out_dir)

    def start(self, port):
        proc = subprocess.Popen(
            [sys.executable, RUN_PY, self.data_dir, "--no-browser", "--port", str(port)],
            cwd=self.out_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        lines = queue.Queue()

        def read_lines():
            for line in proc.stdout:
                lines.put(line)

        reader = threading.Thread(target=read_lines, daemon=True)
        reader.start()

        def cleanup():
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            reader.join(timeout=5)
            proc.stdout.close()
            proc.stderr.close()

        self.addCleanup(cleanup)
        return proc, lines

    def wait_for_url(self, lines, timeout=30):
        seen = []
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            seen.append(line)
            if "Dashboard:" in line:
                return line.split("Dashboard:")[1].split()[0], "".join(seen)
        self.fail("server did not announce its URL. Output so far:\n" + "".join(seen))

    def stop(self, proc):
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=15)
        return proc.stderr.read()

    def test_serves_the_dashboard_and_stops_cleanly_on_ctrl_c(self):
        port = free_port()
        proc, lines = self.start(port)
        url, _ = self.wait_for_url(lines)
        self.assertEqual(url, f"http://127.0.0.1:{port}/")
        with urllib.request.urlopen(url, timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("BillPay Review", response.read().decode("utf-8"))
        stderr = self.stop(proc)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", stderr)

    def test_busy_port_moves_to_the_next_free_one(self):
        with socket.socket() as blocker:
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            busy = blocker.getsockname()[1]
            proc, lines = self.start(busy)
            url, output = self.wait_for_url(lines)
            self.assertNotEqual(url, f"http://127.0.0.1:{busy}/")
            self.assertIn(f"port {busy} is busy", output)
            self.stop(proc)


if __name__ == "__main__":
    unittest.main()
