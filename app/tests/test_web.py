"""Web routes, called in-process (no network)."""
import os
import re
import tempfile
import unittest

from tests.asgi_client import get_text
from tests.support import (
    company,
    full_coverage,
    make_app,
    obligation,
    payment,
)

# Three companies: C-ACTIVE (settled payment in May), C-LAPSED, C-NEW (immature).
ROWS = {
    "companies.csv": [
        company("C-ACTIVE"),
        company("C-LAPSED"),
        company("C-NEW", "2026-03-01 10:00:00"),
    ],
    "payments.csv": [payment("P1", "C-ACTIVE", "2026-05-10 10:00:00")],
    "data_coverage.csv": [full_coverage("C-ACTIVE"), full_coverage("C-LAPSED")],
    "obligations.csv": [
        obligation("O1", "C-LAPSED", "2026-04-10", "10.00", "OUTSIDE"),
        obligation("O2", "C-LAPSED", "2026-05-10", "10.00", "OUTSIDE"),
    ],
}


class WebTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.app = make_app(os.path.join(cls._tmp.name, "data"), ROWS)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def get(self, target):
        return get_text(self.app, target)


class ListRouteTest(WebTestCase):
    def test_list_responds_200_and_shows_active_companies_by_default(self):
        status, headers, html = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("Data as of 5 Jul 2026", html)
        self.assertIn("C-ACTIVE", html)
        self.assertNotIn("C-LAPSED", html)
        self.assertIn("1</strong> companies", html)

    def test_state_all_shows_everyone(self):
        _, _, html = self.get("/?state=ALL")
        for company_id in ("C-ACTIVE", "C-LAPSED", "C-NEW"):
            self.assertIn(company_id, html)

    def test_invalid_parameters_fall_back_to_defaults_without_error(self):
        for query in (
            "?state=BOGUS", "?page=zzz", "?page=-4", "?page=99999", "?sort=nope&dir=up",
            "?state=&sort=&dir=&page=", "?state=ACTIVE&state=LAPSED", "?sort=volume&dir=asc",
        ):
            with self.subTest(query=query):
                status, _, html = self.get("/" + query)
                self.assertEqual(status, 200)
                self.assertIn("companies", html)

    def test_unknown_page_is_a_404_page_with_a_link_to_the_list(self):
        status, _, html = self.get("/does-not-exist")
        self.assertEqual(status, 404)
        self.assertIn('href="/"', html)

    def test_static_files_are_served_locally(self):
        for target, kind in (("/static/app.css", "text/css"), ("/static/app.js", "javascript")):
            status, headers, body = self.get(target)
            self.assertEqual(status, 200)
            self.assertIn(kind, headers["content-type"])

    def test_pages_do_not_reference_external_resources(self):
        pages = [self.get(t)[2] for t in ("/", "/?state=ALL", "/does-not-exist")]
        pages.append(self.get("/static/app.css")[2])
        for html in pages:
            self.assertEqual(re.findall(r"https?://", html), [])


if __name__ == "__main__":
    unittest.main()
