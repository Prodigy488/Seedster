"""Search auto-setup, tested against small fake sites served from localhost."""
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seedster import discover, sources  # noqa: E402

ROWS = ("<table>" + "".join(
    f'<tr><td><a href="magnet:?xt=urn:btih:{"%040x" % (i + 1)}&dn=Linux+{i}">Linux ISO {i}</a></td>'
    f"<td>1.{i} GB</td><td>{20 + i}</td><td>{i}</td></tr>" for i in range(4)) + "</table>").encode()


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, code=200, ctype="text/html"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        site = u.path.split("/")[1] if u.path.count("/") >= 1 else ""
        rest = "/" + "/".join(u.path.split("/")[2:])
        if site == "blocked":
            return self.send(b"no", 403)
        if site == "ospen":
            if rest == "/":
                return self.send(b'<html><head><title>Open Tracker - home</title><link rel="search" '
                                 b'type="application/opensearchdescription+xml" href="/ospen/os.xml"></head></html>')
            if rest == "/os.xml":
                return self.send(b'<OpenSearchDescription><Url type="text/html" '
                                 b'template="http://127.0.0.1:%d/ospen/find?term={searchTerms}&amp;p={startPage?}"/>'
                                 b'</OpenSearchDescription>' % self.server.server_port, ctype="text/xml")
            if rest == "/find" and q.get("term"):
                return self.send(ROWS)
        if site == "formsite":
            if rest == "/":
                return self.send(b'<html><title>Form Site</title><form action="/formsite/lookup" method="get" '
                                 b'id="searchform"><input type="text" name="kw"><input type="hidden" name="cat" '
                                 b'value="7"></form></html>')
            if rest == "/lookup" and q.get("kw") and q.get("cat") == ["7"]:
                return self.send(ROWS)
        if site == "common":
            if rest == "/":
                return self.send(b"<html><title>Plain</title><body>hello</body></html>")
            if rest == "/search/linux/":
                return self.send(ROWS)
        if site == "empty":
            return self.send(b"<html><title>Nothing</title></html>")
        self.send(b"nope", 404)


class DiscoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_opensearch(self):
        cfg = discover.discover(f"{self.base}/ospen/")
        self.assertIn("/ospen/find?term={query}", cfg["url"])
        self.assertNotIn("{startPage", cfg["url"])
        self.assertEqual(cfg["name"], "Open Tracker")
        self.assertEqual(cfg["type"], "auto")
        self.assertGreaterEqual(cfg["_found"], 4)

    def test_search_form(self):
        cfg = discover.discover(f"{self.base}/formsite/")
        self.assertTrue(cfg["url"].endswith("/formsite/lookup?kw={query}&cat=7"), cfg["url"])
        self.assertEqual(cfg["name"], "Form Site")

    def test_common_pattern(self):
        cfg = discover.discover(f"{self.base}/common/")
        self.assertTrue(cfg["url"].endswith("/common/search/{query}/"), cfg["url"])

    def test_blocked_site_is_reported_not_bypassed(self):
        with self.assertRaises(sources.FetchError) as cm:
            discover.discover(f"{self.base}/blocked/")
        self.assertIn("block", str(cm.exception).lower())

    def test_nothing_found(self):
        with self.assertRaises(discover.NotFound):
            discover.discover(f"{self.base}/empty/")

    def test_rejects_address_that_already_has_query(self):
        with self.assertRaises(ValueError):
            discover.discover("https://x.example/search/{query}/")

    def test_adds_https(self):
        self.assertEqual(discover._normalise("site.example/x"), "https://site.example/x")


if __name__ == "__main__":
    unittest.main()
