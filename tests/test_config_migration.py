import json
import os
import tempfile
import unittest
from pathlib import Path


class MigrationTests(unittest.TestCase):
    def test_old_settings_are_carried_over_once(self):
        tmp = tempfile.mkdtemp()
        old = Path(tmp) / "WireLime"
        old.mkdir()
        (old / "config.json").write_text(json.dumps({"theme": "Sunset"}))
        os.environ["APPDATA"] = tmp
        from seedster import config
        d = config.app_dir()
        self.assertEqual(d.name, "Seedster")
        self.assertEqual(json.loads((d / "config.json").read_text())["theme"], "Sunset")
        (d / "config.json").write_text(json.dumps({"theme": "Ocean"}))
        config.app_dir()                      # a second start must not overwrite the new copy
        self.assertEqual(json.loads((d / "config.json").read_text())["theme"], "Ocean")
        self.assertTrue((old / "config.json").exists())   # the old folder is left alone


if __name__ == "__main__":
    unittest.main()
