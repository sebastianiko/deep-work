import tempfile
import time
import unittest
from unittest import mock

import daten
import sperre_core
from steuerung import Steuerung


class SteuerungTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        # Im Test nie echte Prozesse anfassen
        for name, value in (("list_processes", lambda: []), ("foreground_window", lambda: (None, 0, ""))):
            patch = mock.patch.object(sperre_core, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.sounds, self.strict = [], []
        daten.save_config(self.folder, daten.build_config({
            "programs": [{"name": "Teams", "exes": ["ms-teams.exe", "teams.exe"], "on": False}],
            "sites": [{"name": "a.de", "on": True}]}))
        self.app = self.create()

    def create(self):
        return Steuerung(self.folder, on_strict=lambda: self.strict.append(1), done_sound=lambda: self.sounds.append(1))

    def test_running_lock_only_gets_stricter(self):
        self.assertEqual(self.app.start("30"), "")
        self.app.toggle("sites", "a.de", False)
        self.app.remove("sites", "a.de")
        self.app.set_all("sites", False)
        self.assertTrue(self.app.state()["sites"][0]["on"])
        self.app.toggle("programs", "ms-teams.exe", True)
        self.app.add_sites("https://www.b.de/x")
        self.assertEqual(self.app.blocker.exes, {"ms-teams.exe", "teams.exe"})
        self.assertIn("b.de", self.app.blocker.needles)

    def test_strict_cannot_be_stopped_and_survives_restart(self):
        self.app.set_option("strict", True)
        self.app.start("30")
        self.app.stop()
        self.app.set_option("strict", False)
        self.app.tick()
        self.assertTrue(self.app.strict_running and self.strict)
        self.assertTrue(self.create().strict_running)

    def test_stop_and_expiry(self):
        self.app.start("30")
        self.app.stop()
        self.assertFalse(self.app.running)
        self.app.start("30")
        self.app.config["session_end"] = time.time() - 1
        self.app.tick()
        self.assertEqual((self.app.running, self.app.headline, self.sounds), (False, "Sperre abgelaufen", [1]))
        self.assertFalse(self.create().running)

    def test_input_errors(self):
        self.assertIn("Dauer", self.app.start("abc"))
        self.assertIn("Dauer", self.app.start("nan"))
        self.assertIn("Uhrzeit", self.app.start("25", "99:00"))
        self.app.set_all("sites", False)
        self.assertIn("mindestens", self.app.start("25"))
        self.assertFalse(self.app.running)

    def test_own_ui_cannot_be_blocked(self):
        self.assertTrue(self.app.add_program("x", "msedgewebview2.exe"))
        self.assertTrue(self.app.add_program("x", "DeepWork"))
        self.assertEqual(sperre_core.Blocker(["deepwork", "msedgewebview2"], []).exes, set())

    def test_search(self):
        self.app.installed = [("Spotify", "spotify.exe")]
        with mock.patch.object(sperre_core, "windowed_processes", lambda: {"excel.exe"}):
            self.assertEqual([r["exe"] for r in self.app.search("spo")["results"]], ["spotify.exe"])
            self.assertEqual([r["exe"] for r in self.app.search("team")["results"]], ["ms-teams.exe"])
            self.assertTrue(self.app.search("foo")["results"][0]["direct"])


if __name__ == "__main__":
    unittest.main()
