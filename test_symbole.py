import os
import tempfile
import unittest
from unittest import mock

import symbole

PNG = b"\x89PNG\r\n\x1a\nbild"


class SymboleTest(unittest.TestCase):
    def fake(self, pages):
        return mock.patch.object(symbole, "fetch", side_effect=lambda url: (pages.get(url, b""), url))

    def test_host(self):
        self.assertEqual(symbole.site_host("kicker.de"), "kicker.de")
        self.assertEqual(symbole.site_host("m\u00fcller.de"), "xn--mller-kva.de")
        for name in ("youtube", "a b.de", "..\\x.de", "a..de", "a.de:80", ""):
            self.assertEqual(symbole.site_host(name), "", name)

    def test_cached_after_first_download_and_forgotten(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.fake({"https://a.de/favicon.ico": PNG}) as fetch:
                first = symbole.site_icon("a.de", folder)
                count = fetch.call_count
                self.assertTrue(first.startswith("data:image/png;base64,"))
                self.assertEqual(symbole.site_icon("a.de", folder), first)
                self.assertEqual(fetch.call_count, count)
            symbole.forget_site("a.de", folder)
            self.assertEqual(os.listdir(folder), [])

    def test_html_instead_of_image_falls_back_to_links(self):
        html = b'<link rel="icon" href="/klein.png"><link rel="apple-touch-icon" href="/gross.png">'
        pages = {"https://a.de/apple-touch-icon.png": b"<!DOCTYPE html>", "https://a.de/": html, "https://a.de/gross.png": PNG}
        with self.fake(pages):
            self.assertEqual(symbole.download("a.de"), PNG)

    def test_bad_links_and_oversized_images_are_skipped(self):
        html = b'<link rel="icon" href="https://[x/a.png"><link rel="icon" href="/riesig.png"><link rel="icon" href="/ok.png">'
        pages = {"https://a.de/": html, "https://a.de/riesig.png": PNG + bytes(symbole.MAX_BYTES), "https://a.de/ok.png": PNG}
        with self.fake(pages):
            self.assertEqual(symbole.download("a.de"), PNG)
        self.assertEqual(symbole.fetch("https://a.de/my icon.png")[0], b"")

    def test_damaged_cache_is_replaced(self):
        with tempfile.TemporaryDirectory() as folder, self.fake({"https://a.de/favicon.ico": PNG}):
            with open(os.path.join(folder, "a.de"), "wb") as fh:
                fh.write(b"kaputt")
            self.assertTrue(symbole.site_icon("a.de", folder))

    def test_www_fallback(self):
        with self.fake({"https://www.a.de/favicon.ico": PNG}):
            self.assertEqual(symbole.download("a.de"), PNG)

    def test_keyword_and_failure_give_no_icon(self):
        with tempfile.TemporaryDirectory() as folder, self.fake({}) as fetch:
            self.assertEqual(symbole.site_icon("youtube", folder), "")
            fetch.assert_not_called()
            self.assertEqual(symbole.site_icon("a.de", folder), "")
            self.assertEqual(os.listdir(folder), [])


if __name__ == "__main__":
    unittest.main()
