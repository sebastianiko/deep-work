import tempfile
import time
import unittest
from unittest import mock

import daten
import sperre_core
from steuerung import Steuerung, plan_breaks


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
        return Steuerung(self.folder, on_strict=lambda: self.strict.append(1), sound=self.sounds.append)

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
        self.assertEqual((self.app.running, self.app.headline, self.sounds), (False, "Sperre abgelaufen", ["done"]))
        self.assertFalse(self.create().running)

    def move(self, seconds):
        """Laesst die Sperre so aussehen, als waere sie schon laenger gelaufen."""
        config = self.app.config
        config["session_start"] -= seconds
        config["session_end"] -= seconds
        config["session_breaks"] = [[begin - seconds, end - seconds] for begin, end in config["session_breaks"]]

    def pomodoro(self, minutes="120"):
        self.app.set_option("pomodoro", True)
        self.assertEqual(self.app.start(minutes), "")

    def test_plan_breaks(self):
        self.assertEqual(plan_breaks(120, 25, 5), [(30, 35), (60, 65), (90, 95)])
        self.assertEqual(plan_breaks(60, 25, 5), [(30, 35)])
        self.assertEqual(len(plan_breaks(180, 25, 5)), 5)
        self.assertEqual(plan_breaks(45, 25, 5), [(30, 35)])
        self.assertEqual(plan_breaks(44, 25, 5), [])
        self.assertEqual(plan_breaks(4, 1, 1), [(2, 3)])

    def test_pomodoro_frees_everything_during_breaks(self):
        page = (1, "Start | a.de")
        self.app.set_option("strict", True)
        self.pomodoro()
        with mock.patch.object(sperre_core, "list_processes", lambda: [(7, "chrome.exe")]), \
                mock.patch.object(sperre_core, "foreground_window", lambda: (1, 7, page[1])):
            self.assertEqual(self.app.tick(), page)
            self.move(31 * 60)
            self.assertIsNone(self.app.tick())
            self.app.stop()
            self.app.toggle("sites", "a.de", False)
            self.assertTrue(self.app.strict_running and self.app.state()["sites"][0]["on"])
            self.assertIsNone(self.app.break_warning())
            self.move(3.5 * 60)
            end = self.app.break_warning()
            self.assertAlmostEqual(end - time.time(), 30, delta=2)
            self.app.dismiss_warning()
            self.assertIsNone(self.app.break_warning())
            self.move(60)
            self.assertEqual(self.app.tick(), page)
        self.assertEqual(self.sounds, ["blocked", "break", "resume"])
        self.move(90 * 60)
        self.app.tick()
        self.assertEqual((self.app.running, self.sounds[-1]), (False, "done"))
        self.assertEqual(self.app.state()["breaks"], [])

    def test_skip_break_jumps_to_end_of_break(self):
        self.app.set_option("strict", True)
        self.pomodoro("180")
        self.app.skip_break()  # ausserhalb einer Pause wirkungslos
        self.assertAlmostEqual(self.app.config["session_end"] - time.time(), 180 * 60, delta=2)
        self.move(31 * 60)
        self.app.tick()
        self.app.skip_break()
        self.app.skip_break()  # Doppelklick
        config = self.app.config
        self.assertAlmostEqual(config["session_end"] - time.time(), 145 * 60, delta=2)
        self.assertAlmostEqual(config["session_end"] - config["session_start"], 180 * 60, delta=2)
        self.assertAlmostEqual(config["session_breaks"][1][0] - time.time(), 25 * 60, delta=2)
        self.app.tick()
        self.assertEqual((self.app.running, self.app.resting, self.sounds), (True, False, ["break", "resume"]))
        self.assertFalse(self.create().resting)

    def test_restart_during_break_keeps_break(self):
        self.pomodoro()
        self.move(31 * 60)
        self.app.update_layout(maximized=True)
        self.app = self.create()
        self.assertTrue(self.app.running and self.app.resting)
        self.assertIsNone(self.app.tick())
        self.assertEqual(self.sounds, [])
        self.move(5 * 60)
        self.app.tick()
        self.assertEqual(self.sounds, ["resume"])

    def test_blocked_sound_is_not_repeated_constantly(self):
        self.app.start("30")
        with mock.patch.object(self.app.blocker, "tick", lambda: ["x.exe beendet"]):
            for _ in range(5):
                self.app.tick()
            self.assertEqual(self.sounds, ["blocked"])
            self.app.quiet_until = 0
            self.app.set_option("sounds", False)
            self.app.tick()
        self.assertEqual(self.sounds, ["blocked"])

    def test_pomodoro_options(self):
        self.app.set_option("focus", 999)
        self.app.set_option("pause", 0)
        self.assertEqual((self.app.config["focus"], self.app.config["pause"]), (240, 1))
        self.app.set_option("pause", 10)
        self.app.start("30")
        self.app.set_option("pause", 20)
        self.app.set_option("pomodoro", True)
        self.assertEqual((self.app.config["pause"], self.app.config["pomodoro"]), (10, False))
        self.assertEqual(self.app.state()["breaks"], [])

    def test_closing_hint_disappears_and_hits_are_not_listed(self):
        self.app.start("30")
        self.assertIn("geschlossen", self.app.state()["info"])
        self.app.info_until = 0
        with mock.patch.object(self.app.blocker, "tick", lambda: ["x.exe beendet"]):
            self.app.tick()
        self.assertEqual(self.app.state()["info"], "")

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
