import unittest

from wirelime import updater


class UpdaterTests(unittest.TestCase):
    def test_versions(self):
        self.assertTrue(updater.is_newer("v1.0.1", "1.0.0"))
        self.assertTrue(updater.is_newer("1.1", "1.0.9"))
        self.assertTrue(updater.is_newer("2.0.0", "1.9.9"))
        self.assertFalse(updater.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(updater.is_newer("1.0", "1.0.0"))
        self.assertFalse(updater.is_newer("0.23.1", "1.0.0"))

    def test_release_parsing(self):
        data = {"tag_name": "v1.2.0", "body": "notes", "html_url": "https://github.com/x/y/releases/tag/v1.2.0",
                "assets": [{"name": "WireLime-Trailer.mp4", "browser_download_url": "https://github.com/a/b.mp4"},
                           {"name": "WireLime-Setup.exe", "digest": "sha256:ABCD",
                            "browser_download_url": "https://github.com/Prodigy488/WireLime/releases/download/v1.2.0/WireLime-Setup.exe"},
                           {"name": "WireLime-linux-x86_64.tar.gz",
                            "browser_download_url": "https://github.com/Prodigy488/WireLime/releases/download/v1.2.0/l.tar.gz"}]}
        win = updater.parse_release(data, "1.0.0", "win32")
        self.assertEqual(win["version"], "1.2.0")
        self.assertEqual(win["name"], "WireLime-Setup.exe")
        self.assertEqual(win["sha256"], "abcd")
        lin = updater.parse_release(data, "1.0.0", "linux")
        self.assertEqual(lin["name"], "WireLime-linux-x86_64.tar.gz")
        self.assertIsNone(updater.parse_release(data, "1.2.0", "win32"))
        self.assertIsNone(updater.parse_release(dict(data, draft=True), "1.0.0"))

    def test_untrusted_download_host_is_dropped(self):
        data = {"tag_name": "v2.0.0", "assets": [{"name": "WireLime-Setup.exe",
                "browser_download_url": "https://evil.example/WireLime-Setup.exe"}]}
        self.assertEqual(updater.parse_release(data, "1.0.0", "win32")["url"], "")


if __name__ == "__main__":
    unittest.main()
