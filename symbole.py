"""Logos der gesperrten Webseiten: direkt von der Seite geladen, danach aus dem Zwischenspeicher."""

import base64
import http.client
import logging
import os
import re
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin

MAX_BYTES = 500_000
TIMEOUT = 8
MAGIC = (
    (b"\x89PNG\r\n", "image/png"), (b"\x00\x00\x01\x00", "image/x-icon"), (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF8", "image/gif"),
)


def site_host(name):
    """Domain in ASCII-Schreibweise; "" bei Stichwoertern wie "youtube"."""
    try:
        host = name.encode("idna").decode()
    except UnicodeError:
        return ""
    return host if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) else ""


def image_type(data):
    """Bildtyp anhand des Inhalts, denn manche Seiten liefern statt des Logos eine HTML-Seite."""
    for magic, mime in MAGIC:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    head = data[:1000].lstrip().lower()
    if head.startswith((b"<svg", b"<?xml")) and b"<svg" in head:
        return "image/svg+xml"
    return ""


class _IconLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        rel = (attrs.get("rel") or "").lower()
        if tag == "link" and "icon" in rel and "mask" not in rel and attrs.get("href"):
            self.links.append(("apple" not in rel, attrs["href"]))


def icon_links(html, base):
    """Im HTML angegebene Logos als volle Adressen, die groesseren apple-touch-icons zuerst."""
    parser = _IconLinks()
    parser.feed(html)
    links = []
    for _, href in sorted(parser.links, key=lambda link: link[0]):
        try:
            links.append(urljoin(base, href))
        except ValueError:  # ungueltige Adresse
            pass
    return [link for link in links if link.startswith("https://")]


def fetch(url):
    """(Inhalt, endgueltige Adresse); b"" wenn nicht erreichbar."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 DeepWork"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.read(MAX_BYTES + 1), response.url
    except (OSError, ValueError, http.client.HTTPException):
        return b"", url


def fetch_image(url):
    data, _ = fetch(url)
    return data if len(data) <= MAX_BYTES and image_type(data) else b""


def download(host):
    hosts = [host] if host.startswith("www.") else [host, "www." + host]  # manche Seiten antworten nur unter www
    for name in hosts:
        for path in ("apple-touch-icon.png", "favicon.ico"):
            data = fetch_image(f"https://{name}/{path}")
            if data:
                return data
    for name in hosts:
        page, base = fetch(f"https://{name}/")
        for link in icon_links(page.decode("utf-8", "replace"), base)[:3]:
            data = fetch_image(link)
            if data:
                return data
    return b""


def site_icon(name, folder):
    """Logo als Data-URL, sonst ""."""
    host = site_host(name)
    if not host:
        return ""
    path = os.path.join(folder, host)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        data = b""
    if not image_type(data):
        data = download(host)
        if data:
            try:
                os.makedirs(folder, exist_ok=True)
                with open(path, "wb") as fh:
                    fh.write(data)
            except OSError:
                logging.exception("Logo nicht speicherbar: %s", host)
    mime = image_type(data)
    return f"data:{mime};base64,{base64.b64encode(data).decode()}" if mime else ""


def forget_site(name, folder):
    host = site_host(name)
    if host:
        try:
            os.remove(os.path.join(folder, host))
        except OSError:
            pass
