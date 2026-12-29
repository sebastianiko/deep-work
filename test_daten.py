import json
import os
import tempfile
import time
import unittest

import daten


class DatenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = os.path.join(self.tmp.name, "ziel")

    def legacy(self, name, content, age):
        folder = os.path.join(self.tmp.name, name)
        os.makedirs(folder)
        path = os.path.join(folder, "config.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.utime(path, (time.time() - age,) * 2)
        return folder

    def test_import_takes_newest_and_keeps_originals(self):
        old = self.legacy("alt", '{"programs": [], "sites": []}', 1000)
        content = json.dumps({"programs": [], "sites": [{"name": "a.de", "on": True}], "minutes": 120,
                              "geometry": "465x757+2344+109"})
        new = self.legacy("neu", content, 10)
        broken = self.legacy("kaputt", "{", 1)
        self.assertEqual(daten.import_legacy(self.target, [old, new, broken, "fehlt"]), os.path.join(new, "config.json"))
        config = daten.load_config(self.target)
        self.assertEqual((config["sites"], config["minutes"]), ([{"name": "a.de", "on": True}], 120))
        self.assertEqual(config["window"], [2344, 109, 481, 796])
        for path in (os.path.join(new, "config.json"), os.path.join(self.target, daten.BACKUP_NAME)):
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), content)

    def test_import_never_overwrites(self):
        daten.save_config(self.target, daten.build_config({"minutes": 77}))
        self.assertIsNone(daten.import_legacy(self.target, [self.legacy("alt", "{}", 1)]))
        self.assertEqual(daten.load_config(self.target)["minutes"], 77)

    def test_broken_config_is_kept(self):
        folder = self.legacy("kaputt", "{nicht lesbar", 1)
        with self.assertLogs(level="ERROR"):
            daten.load_config(folder)
        backups = [name for name in os.listdir(folder) if name.startswith("config.defekt-")]
        self.assertEqual(len(backups), 1)

    def test_oldest_format_is_migrated(self):
        config = daten.build_config({"presets": ["Teams"], "extra_exes": "spotify", "keywords": "https://www.a.de/x",
                                     "history_sites": ["b.de"]})
        self.assertEqual([p["name"] for p in config["programs"] if p["on"]], ["Teams", "spotify"])
        self.assertEqual(config["sites"], [{"name": "a.de", "on": True}, {"name": "b.de", "on": False}])


if __name__ == "__main__":
    unittest.main()
