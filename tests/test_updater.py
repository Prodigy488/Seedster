import unittest

from seedster import updater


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
                "assets": [{"name": "Seedster-Trailer.mp4", "browser_download_url": "https://github.com/a/b.mp4"},
                           {"name": "Seedster-Setup.exe", "digest": "sha256:ABCD",
                            "browser_download_url": "https://github.com/Prodigy488/Seedster/releases/download/v1.2.0/Seedster-Setup.exe"},
                           {"name": "Seedster-linux-x86_64.tar.gz",
                            "browser_download_url": "https://github.com/Prodigy488/Seedster/releases/download/v1.2.0/l.tar.gz"}]}
        win = updater.parse_release(data, "1.0.0", "win32")
        self.assertEqual(win["version"], "1.2.0")
        self.assertEqual(win["name"], "Seedster-Setup.exe")
        self.assertEqual(win["sha256"], "abcd")
        lin = updater.parse_release(data, "1.0.0", "linux")
        self.assertEqual(lin["name"], "Seedster-linux-x86_64.tar.gz")
        self.assertIsNone(updater.parse_release(data, "1.2.0", "win32"))
        self.assertIsNone(updater.parse_release(dict(data, draft=True), "1.0.0"))

    def test_untrusted_download_host_is_dropped(self):
        data = {"tag_name": "v2.0.0", "assets": [{"name": "Seedster-Setup.exe",
                "browser_download_url": "https://evil.example/Seedster-Setup.exe"}]}
        self.assertEqual(updater.parse_release(data, "1.0.0", "win32")["url"], "")


if __name__ == "__main__":
    unittest.main()
