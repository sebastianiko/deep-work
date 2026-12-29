import datetime
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import sperre_core
from sperre_core import (Blocker, build_needles, list_processes, normalize_exe, parse_list, parse_sites,
                         title_matches)


class MatchingTest(unittest.TestCase):
    def test_domain_matches_page_title(self):
        needles = build_needles(["https://www.youtube.com/watch", "reddit"])
        self.assertTrue(title_matches("Lofi Mix - YouTube — Mozilla Firefox", needles))
        self.assertTrue(title_matches("r/python - Reddit - Google Chrome", needles))
        self.assertFalse(title_matches("Jira Board - Mozilla Firefox", needles))

    def test_short_domain_label_is_not_derived(self):
        self.assertFalse(title_matches("Example - Mozilla Firefox", build_needles(["x.com"])))

    def test_browser_name_does_not_count(self):
        needles = build_needles(["maps.google.com", "microsoft.com", "mozilla.org"])
        for title in ("Wetter - Google Chrome", "Wetter \u2014 Mozilla Firefox", "Wetter \u2014 Mozilla Firefox Privater Modus",
                      "Wetter - Profil 1 \u2013 Microsoft\u200b Edge", "Mozilla Firefox"):
            self.assertFalse(title_matches(title, needles), title)
        self.assertTrue(title_matches("Berlin - Google Maps - Google Chrome", needles))
        self.assertTrue(title_matches("Google Chrome herunterladen - Google Chrome", needles))

    def test_page_about_a_browser_still_matches(self):
        for site, title in (("opera", "Opera \u2013 Wikipedia - Google Chrome"), ("opera.com", "Opera - Download - Google Chrome"),
                            ("brave", "Merida - Brave (2012) - Rotten - Google Chrome"), ("vivaldi", "Vivaldi - Wikipedia \u2014 Mozilla Firefox")):
            self.assertTrue(title_matches(title, build_needles([site])), title)
        self.assertFalse(title_matches("Wetter - Google Chrome Beta", build_needles(["google.com"])))

    def test_domain_is_not_found_inside_other_domain(self):
        self.assertFalse(title_matches("Netflix.com - Google Chrome", build_needles(["x.com"])))
        self.assertTrue(title_matches("www.x.com - Google Chrome", build_needles(["x.com"])))
        self.assertFalse(title_matches("Jira - Google Chrome", build_needles(["?a.b", "https://?a.b"])))

    def test_derived_name_only_as_whole_word(self):
        needles = build_needles(["bild.de"])
        self.assertFalse(title_matches("Bildung in Bayern - Google Chrome", needles))
        self.assertTrue(title_matches("Aktuelle News | BILD.de - Google Chrome", needles))
        self.assertTrue(title_matches("Bildung", build_needles(["bild"])))  # Stichwort: auch Wortteile

    def test_parse_sites_ignores_path_query_and_port(self):
        for text, sites in (("https://www.faz.net/aktuell/a,b-123.html", ["faz.net"]), ("https://www.welt.de/x;y=1", ["welt.de"]),
                            ("https://a.de/x,https://b.de/y", ["a.de", "b.de"]), ("https://a.de/x, c.de", ["a.de", "c.de"]),
                            ("https://a.de?x=1", ["a.de"]), ("a.de:8080", ["a.de"]), ("c#.net", ["c#.net"]),
                            ("https://a.de/x, youtube; ZDF mediathek", ["a.de", "youtube", "zdf mediathek"]),
                            ("https://a.de/,www.b.de", ["a.de", "b.de"])):
            self.assertEqual(parse_sites(text), sites, text)

    def test_parse_sites_splits_pasted_links(self):
        text = "https://www.transfermarkt.de/\nhttps://www.youtube.com/watch?v=1 kicker.de, hacker news; YouTube.com"
        self.assertEqual(parse_sites(text), ["transfermarkt.de", "youtube.com", "kicker.de", "hacker news"])

    def test_program_index_and_search(self):
        index = sperre_core.parse_program_lines([
            r"Excel|C:\Office\EXCEL.EXE",
            r"Microsoft Excel 2021|C:\Office\EXCEL.EXE",
            r"Spotify|C:\Users\x\Spotify.exe",
            r"Uninstall Spotify|C:\Users\x\unins000.exe",
            r"Slack|C:\Users\x\Update.exe",
            r"Explorer Plus|C:\Tools\xplus.exe",
        ])
        self.assertEqual(index, [("Excel", "excel.exe"), ("Explorer Plus", "xplus.exe"), ("Spotify", "spotify.exe")])
        self.assertEqual(sperre_core.search_programs(index, " ex"), [("Excel", "excel.exe"), ("Explorer Plus", "xplus.exe")])
        self.assertEqual(sperre_core.search_programs(index, "plus"), [("Explorer Plus", "xplus.exe")])
        self.assertEqual(sperre_core.search_programs(index, ""), [])

    def test_parse_and_normalize(self):
        self.assertEqual(parse_list("a.exe, b ;\n c"), ["a.exe", "b", "c"])
        self.assertEqual(normalize_exe(r'"C:\Tools\Spotify.EXE"'), "spotify.exe")
        self.assertEqual(normalize_exe("slack"), "slack.exe")


class WatchdogTest(unittest.TestCase):
    def test_parse_until(self):
        now = datetime.datetime(2026, 1, 5, 11, 30)
        self.assertEqual(sperre_core.parse_until("12:00", now), 30)
        self.assertEqual(sperre_core.parse_until(" 12.15 ", now), 45)
        self.assertEqual(sperre_core.parse_until("11", now), 23.5 * 60)  # schon vorbei -> morgen
        for bad in ("", "25:00", "12:60", "abc", "12:5"):
            self.assertIsNone(sperre_core.parse_until(bad, now))

    def test_watchdog_restarts_app_until_session_ends(self):
        alive = iter([True, False, True, False])
        active = iter([True, True, True, True, False])
        starts = []
        sperre_core.run_watchdog(lambda: next(active), lambda: next(alive), lambda: starts.append(1),
                                 cooldown=0, sleep=lambda _: None)
        self.assertEqual(len(starts), 2)

    def test_mutex_marks_running_process(self):
        name = sperre_core.mutex_names(tempfile.gettempdir())[0] + ".test"
        self.assertFalse(sperre_core.mutex_exists(name))
        handle = sperre_core.acquire_mutex(name)
        self.assertTrue(handle and sperre_core.mutex_exists(name))
        self.assertIsNone(sperre_core.acquire_mutex(name))
        sperre_core.k32.CloseHandle(handle)
        self.assertFalse(sperre_core.mutex_exists(name))


class BlockedPageTest(unittest.TestCase):
    def run_tick(self, blocker, foreground, covered_title="", usable=True):
        procs = [(10, "firefox.exe"), (20, "winword.exe"), (os.getpid(), "pythonw.exe")]
        with mock.patch.multiple(
            sperre_core,
            list_processes=lambda: procs,
            foreground_window=lambda: foreground,
            window_title=lambda hwnd: covered_title,
            window_usable=lambda hwnd: usable,
        ):
            return blocker.tick()

    def test_overlay_lifecycle(self):
        blocker = Blocker([], ["youtube.com"], grace=0)
        self.run_tick(blocker, (1, 10, "Jira - Mozilla Firefox"))
        self.assertIsNone(blocker.blocked_page)

        events = self.run_tick(blocker, (1, 10, "Mix - YouTube - Mozilla Firefox"))
        self.assertEqual(blocker.blocked_page, (1, "Mix - YouTube - Mozilla Firefox"))
        self.assertEqual(len(events), 1)

        # Fokus liegt auf dem Sperrbildschirm: Sperre bleibt, ohne erneut zu zaehlen.
        events = self.run_tick(blocker, (99, os.getpid(), ""), covered_title="Mix - YouTube - Mozilla Firefox")
        self.assertEqual(blocker.blocked_page[0], 1)
        self.assertEqual(events, [])

        # Tab geschlossen -> verdecktes Fenster zeigt andere Seite.
        self.run_tick(blocker, (99, os.getpid(), ""), covered_title="Jira - Mozilla Firefox")
        self.assertIsNone(blocker.blocked_page)

    def test_page_stays_covered_behind_other_app(self):
        blocker = Blocker([], ["youtube.com"], grace=0)
        self.run_tick(blocker, (1, 10, "Mix - YouTube - Mozilla Firefox"))
        self.run_tick(blocker, (2, 20, "Dokument1 - Word"), covered_title="Mix - YouTube - Mozilla Firefox")
        self.assertEqual(blocker.blocked_page[0], 1)
        self.run_tick(blocker, (2, 20, "Dokument1 - Word"), covered_title="Mix - YouTube - Mozilla Firefox", usable=False)
        self.assertIsNone(blocker.blocked_page)  # minimiert oder geschlossen


class ProgramPathsTest(unittest.TestCase):
    def test_paths_by_exe_name(self):
        lines = ["Word|C:\\Office\\WINWORD.EXE", "", "Ohne Ziel"]
        self.assertEqual(sperre_core.program_paths(lines), {"winword.exe": "C:\\Office\\WINWORD.EXE"})

    def test_store_app_has_path_but_no_search_entry(self):
        lines = ["|C:\\Apps\\ms-teams.exe"]
        self.assertEqual(sperre_core.program_paths(lines), {"ms-teams.exe": "C:\\Apps\\ms-teams.exe"})
        self.assertEqual(sperre_core.parse_program_lines(lines), [])


class KillTest(unittest.TestCase):
    def test_added_program_gets_its_own_grace(self):
        asked, killed = [], []
        with mock.patch.multiple(sperre_core, list_processes=lambda: [(1, "a.exe"), (2, "b.exe")],
                                 close_windows=asked.append, terminate=lambda pid: not killed.append(pid)):
            blocker = Blocker(["a.exe"], [], grace=0)
            blocker.tick()
            blocker.extend(["a.exe", "b.exe"], [])
            blocker.tick()
        self.assertEqual((asked, killed), ([{2}], [1, 1]))

    def test_blocked_process_is_terminated_after_grace(self):
        tmp = tempfile.mkdtemp()
        exe = os.path.join(tmp, "sperre_testproc.exe")
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "ping.exe"), exe)
        proc = subprocess.Popen([exe, "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            time.sleep(0.5)
            blocker = Blocker(["sperre_testproc"], [], grace=1.0)
            self.assertEqual(blocker.tick(), [])
            self.assertIsNone(proc.poll())
            time.sleep(1.1)
            self.assertEqual(blocker.tick(), ["sperre_testproc.exe beendet"])
            proc.wait(timeout=5)
            self.assertNotIn(proc.pid, [pid for pid, _ in list_processes()])
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
