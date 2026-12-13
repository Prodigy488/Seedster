"""Source parsers, tested against canned responses (no network)."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wirelime import sources  # noqa: E402

RSS = b"""<?xml version="1.0"?>
<rss xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
<item><title>Ubuntu ISO</title><link>http://x/dl/1</link>
<enclosure url="http://x/dl/1.torrent" length="3000000000" type="application/x-bittorrent"/>
<torznab:attr name="seeders" value="42"/><torznab:attr name="magneturl" value="magnet:?xt=urn:btih:abc"/>
<category>Software</category></item>
<item><title>No link</title></item>
</channel></rss>"""


class SourceTests(unittest.TestCase):
    def run_source(self, cfg, body, query="q"):
        with mock.patch.object(sources, "http_get", return_value=body) as g:
            res = sources.make_source(cfg).search(query)
        return res, g.call_args[0][0]

    def test_internet_archive(self):
        body = json.dumps({"response": {"docs": [
            {"identifier": "my item", "title": ["A Title"], "mediatype": "audio", "item_size": 1048576},
            {"title": "no identifier"}]}}).encode()
        res, url = self.run_source({"type": "internet_archive", "name": "IA"}, body, "jazz")
        self.assertIn("advancedsearch.php", url)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].title, "A Title")
        self.assertEqual(res[0].size, 1048576)
        self.assertEqual(res[0].link, "https://archive.org/download/my%20item/my%20item_archive.torrent")

    def test_rss_torznab(self):
        res, url = self.run_source({"type": "rss", "name": "R", "url": "http://x/api?q={query}"},
                                   RSS, "a b")
        self.assertEqual(url, "http://x/api?q=a+b")
        self.assertEqual(len(res), 1)
        r = res[0]
        self.assertEqual((r.title, r.seeds, r.size, r.kind), ("Ubuntu ISO", 42, 3000000000, "Software"))
        self.assertTrue(r.link.startswith("magnet:"))

    def test_json(self):
        cfg = {"type": "json", "name": "J", "url": "http://x/s?q={query}",
               "options": {"results_path": "data.items", "title": "name", "size": "bytes",
                           "seeds": "s", "link_template": "magnet:?xt=urn:btih:{hash}&dn={title_q}"}}
        body = json.dumps({"data": {"items": [{"name": "Foo Bar", "bytes": "1.5 GB", "s": 7, "hash": "ff00"}]}}).encode()
        res, _ = self.run_source(cfg, body)
        self.assertEqual(res[0].link, "magnet:?xt=urn:btih:ff00&dn=Foo%20Bar")
        self.assertEqual((res[0].seeds, res[0].size), (7, int(1.5 * 1024**3)))

    def test_html(self):
        cfg = {"type": "html", "name": "H", "url": "http://site.test/search?q={query}",
               "options": {"row_regex": r'<a href="(?P<link>[^"]+)">(?P<title>[^<]+)</a>\s*<i>(?P<size>[^<]+)</i>\s*<b>(?P<seeds>\d+)</b>'}}
        body = b'<a href="/t/1.torrent">One &amp; Two</a> <i>700 MB</i> <b>12</b>'
        res, _ = self.run_source(cfg, body)
        self.assertEqual(res[0].title, "One & Two")
        self.assertEqual(res[0].link, "http://site.test/t/1.torrent")
        self.assertEqual((res[0].size, res[0].seeds), (700 * 1024**2, 12))

    def test_torznab_leechers_and_nyaa_style(self):
        body = (b'<rss xmlns:torznab="t" xmlns:nyaa="n"><channel>'
                b'<item><title>A</title><link>http://x/a.torrent</link>'
                b'<torznab:attr name="seeders" value="10"/><torznab:attr name="peers" value="25"/></item>'
                b'<item><title>B</title><link>http://x/b</link><nyaa:seeders>5</nyaa:seeders>'
                b'<nyaa:leechers>2</nyaa:leechers><nyaa:infoHash>' + b"cd" * 20 + b'</nyaa:infoHash></item>'
                b'</channel></rss>')
        res, _ = self.run_source({"type": "rss", "name": "R", "url": "http://x/?q={query}"}, body)
        self.assertEqual((res[0].seeds, res[0].leeches), (10, 15))
        self.assertEqual((res[1].seeds, res[1].leeches), (5, 2))
        self.assertTrue(res[1].link.startswith("magnet:?xt=urn:btih:" + "cd" * 20))

    def test_health_stars(self):
        from wirelime.sources import health_stars
        self.assertIsNone(health_stars(None, None))
        self.assertEqual([health_stars(s, 0) for s in (0, 1, 5, 20, 100, 500)], [0, 1, 2, 3, 4, 5])
        self.assertEqual(health_stars(20, 200), 2)  # swamped swarm loses a star

    def test_auto_magnet_table(self):
        page = b"""<table>
        <tr><th>Name</th><th>Size</th><th>SE</th><th>LE</th></tr>
        <tr><td><a href="/t/1">Ubuntu 24.04</a> <a href="magnet:?xt=urn:btih:aaaa&amp;dn=Ubuntu+24.04+ISO">magnet</a></td>
            <td>5.7 GB</td><td>1,204</td><td>33</td></tr>
        <tr><td><a href="magnet:?xt=urn:btih:bbbb&amp;dn=Other">m</a></td><td>700 MiB</td><td class="seeds">7</td><td class="leeches">9</td></tr>
        </table>"""
        cfg = {"type": "auto", "name": "Site", "url": "http://x/s/{query}/1/"}
        res, url = self.run_source(cfg, page, "ubuntu")
        self.assertEqual(url, "http://x/s/ubuntu/1/")
        self.assertEqual(len(res), 2)
        self.assertEqual((res[0].title, res[0].size, res[0].seeds, res[0].leeches),
                         ("Ubuntu 24.04 ISO", int(5.7 * 1024**3), 1204, 33))
        self.assertEqual((res[1].seeds, res[1].leeches, res[1].size), (7, 9, 700 * 1024**2))

    def test_auto_detail_pages_and_failure(self):
        page = (b'<table><tr><td><a href="/torrent/9/Cool-Film/">Cool Film</a></td>'
                b'<td class="coll-2 seeds">40</td><td class="coll-3 leeches">3</td>'
                b'<td>1.4 GB</td></tr></table>')
        res, _ = self.run_source({"type": "auto", "name": "S", "url": "http://x.test/s/{query}/"}, page)
        self.assertEqual((res[0].link, res[0].seeds, res[0].kind), ("http://x.test/torrent/9/Cool-Film/", 40, "page"))
        with self.assertRaises(ValueError):
            self.run_source({"type": "auto", "name": "S", "url": "http://x.test/s/{query}/"}, b"<html>nothing</html>")

    def test_http_errors_are_friendly(self):
        import urllib.error
        err = urllib.error.HTTPError("https://archive.org/x", 403, "Forbidden", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(sources.FetchError) as cm:
                sources.http_get("https://archive.org/x")
        self.assertIn("restricted", str(cm.exception))

    def test_validation(self):
        with self.assertRaises(ValueError):
            sources.fill_query("http://x/nope", "q")
        with self.assertRaises(ValueError):
            sources.http_get("file:///C:/Windows/win.ini")
        with self.assertRaises(ValueError):
            self.run_source({"type": "html", "name": "H", "url": "http://x/{query}",
                             "options": {"row_regex": "(?P<title>x)"}}, b"x")


if __name__ == "__main__":
    unittest.main()
