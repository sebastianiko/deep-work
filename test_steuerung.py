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
        self.assertEqual(set(self.app.blocker.exes), {"ms-teams.exe", "teams.exe"})
        self.assertTrue(sperre_core.title_matches("Start | b.de", self.app.blocker.needles))

    def test_strict_cannot_be_stopped_and_survives_restart(self):
        self.app.set_option("strict", True)
        self.app.start("30")
        self.app.stop()
        self.app.set_option("strict", False)
        self.app.tick()
        self.assertTrue(self.app.strict_running and self.strict)
        self.assertTrue(self.create().strict_running)

    def test_volume_can_change_during_strict_lock_and_is_kept(self):
        self.app.set_option("strict", True)
        self.app.start("30")
        self.app.set_option("volume", 0.3)
        self.assertEqual(self.create().state()["volume"], 0.3)
        self.app.set_option("volume", 7)
        self.assertEqual(self.app.state()["volume"], 1)

    def test_stop_and_expiry(self):
        self.app.start("30")
        self.app.stop()
        self.assertFalse(self.app.running)
        self.app.start("30")
        self.app.config["session_end"] = time.time() - 1
        self.app.tick()
        self.assertEqual((self.app.running, self.app.headline, self.sounds), (False, "Sperre abgelaufen", [1]))
        self.assertFalse(self.create().running)

    def test_result_disappears_after_list_change(self):
        self.app.start("30")
        self.app.stop()
        self.assertEqual(self.app.state()["headline"], "Sperre beendet")
        self.app.toggle("sites", "a.de", False)
        self.assertEqual(self.app.state()["headline"], "Bereit")

    def test_icon_path_of_any_exe_in_entry(self):
        self.app.paths = {"teams.exe": "T", "x.exe": "X"}
        self.assertEqual([self.app.exe_path(key) for key in ("ms-teams.exe", "x.exe", "y.exe")], ["T", "X", ""])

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
        self.assertEqual(sperre_core.Blocker(["deepwork", "msedgewebview2", "explorer"], []).exes, {})
        self.assertTrue(self.app.add_program("x", "explorer"))

    def test_old_entry_for_protected_program_is_not_active(self):
        self.app.set_all("sites", False)
        self.app.config["programs"].append({"name": "cmd", "exes": ["cmd.exe"], "on": True})
        self.assertIn("mindestens", self.app.start("25"))

    def test_search(self):
        self.app.installed = [("Spotify", "spotify.exe")]
        with mock.patch.object(sperre_core, "windowed_processes", lambda: {"excel.exe"}):
            self.assertEqual([r["exe"] for r in self.app.search("spo")["results"]], ["spotify.exe"])
            self.assertEqual([r["exe"] for r in self.app.search("team")["results"]], ["ms-teams.exe"])
            self.assertEqual([r["exe"] for r in self.app.search("teams.exe")["results"]], ["ms-teams.exe"])
            self.assertEqual([r["exe"] for r in self.app.search(r"C:\Prog\ms-teams.exe")["results"]], ["ms-teams.exe"])
            self.assertEqual(self.app.search(".exe")["results"], [])
            self.assertTrue(self.app.search("foo")["results"][0]["direct"])


if __name__ == "__main__":
    unittest.main()
