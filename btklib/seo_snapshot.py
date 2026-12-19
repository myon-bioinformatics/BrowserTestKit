#!/usr/bin/env python3
"""Record the SEO fields a browser has after JavaScript, and compare them with the source HTML.

This is an observation, not a ranking score. Static HTML reading stays a
baseline for the compare; the rendered record comes from Chromium.

    python -S -m btklib.seo_snapshot source fixtures/seo_snapshot.html
    python -m btklib.seo_snapshot page fixtures/seo_snapshot.html --size 800x600

Exit codes: 0 OK; 2 usage or input error.
"""
from __future__ import annotations

import argparse, json, os, subprocess, sys
from html.parser import HTMLParser
from pathlib import Path

import btk
from btklib.measure_tools import _launch_flags, _no_sandbox, _null_serve, _page_href, _target_url, _wait_devtools
from btklib.page_text import load as load_html

SCHEMA = "btk-seo-snapshot/1"
COMPARE_KEYS = ("title", "description", "canonical", "robots", "lang", "h1", "hreflang", "jsonld_types")

RENDER_JS = r"""
(() => {
  const meta = (name) => {
    const el = document.querySelector('meta[name="' + name + '"]');
    return el ? (el.getAttribute('content') || '') : null;
  };
  const links = (rel) => [...document.querySelectorAll('link[rel="' + rel + '"]')].map((el) => ({
    href: el.getAttribute('href'), hreflang: el.getAttribute('hreflang')
  }));
  const jsonld = [...document.querySelectorAll('script[type="application/ld+json"]')].map((el) => {
    try {
      const data = JSON.parse(el.textContent || '');
      const items = Array.isArray(data) ? data : [data];
      return {ok: true, types: items.map((item) => item && item['@type'] || null)};
    } catch (error) {
      return {ok: false, types: [], error: String(error)};
    }
  });
  return {
    url: location.href,
    title: document.title || '',
    lang: document.documentElement.getAttribute('lang'),
    description: meta('description'),
    robots: meta('robots'),
    googlebot: meta('googlebot'),
    meta_viewport: meta('viewport'),
    canonical: (document.querySelector('link[rel="canonical"]') || {}).href || null,
    hreflang: links('alternate').filter((item) => item.hreflang),
    h1: [...document.querySelectorAll('h1')].map((el) => (el.innerText || '').replace(/\s+/g, ' ').trim()),
    jsonld,
    jsonld_types: jsonld.flatMap((item) => item.types),
    images_missing_alt: [...document.querySelectorAll('img')].filter((el) => !el.hasAttribute('alt')).map((el) => el.getAttribute('src')),
    links_without_href: [...document.querySelectorAll('a')].filter((el) => !el.hasAttribute('href')).map((el) => (el.textContent || '').replace(/\s+/g, ' ').trim()),
  };
})()
"""


class _SourceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self._in_h1 = False
        self._h1 = []
        self._h1_text = []
        self.lang = None
        self.description = None
        self.robots = None
        self.googlebot = None
        self.meta_viewport = None
        self.canonical = None
        self.hreflang = []
        self.jsonld = []
        self._in_jsonld = False
        self._jsonld_text = []
        self.images_missing_alt = []
        self.links_without_href = []
        self._a_text = None

    def handle_starttag(self, tag, attrs):
        attr = {k: v for k, v in attrs}
        if tag == "html" and self.lang is None:
            self.lang = attr.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag == "h1":
            self._in_h1 = True
            self._h1_text = []
        elif tag == "meta":
            name = (attr.get("name") or "").lower()
            content = attr.get("content")
            if name == "description":
                self.description = content
            elif name == "robots":
                self.robots = content
            elif name == "googlebot":
                self.googlebot = content
            elif name == "viewport":
                self.meta_viewport = content
        elif tag == "link":
            rel = (attr.get("rel") or "").lower().split()
            if "canonical" in rel:
                self.canonical = attr.get("href")
            if "alternate" in rel and attr.get("hreflang"):
                self.hreflang.append({"href": attr.get("href"), "hreflang": attr.get("hreflang")})
        elif tag == "script" and (attr.get("type") or "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._jsonld_text = []
        elif tag == "img" and "alt" not in attr:
            self.images_missing_alt.append(attr.get("src"))
        elif tag == "a":
            self._a_text = [] if "href" not in attr else None

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "h1" and self._in_h1:
            self._in_h1 = False
            self._h1.append(" ".join("".join(self._h1_text).split()))
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            raw = "".join(self._jsonld_text)
            try:
                data = json.loads(raw)
                items = data if isinstance(data, list) else [data]
                self.jsonld.append({"ok": True, "types": [item.get("@type") if isinstance(item, dict) else None for item in items]})
            except json.JSONDecodeError as error:
                self.jsonld.append({"ok": False, "types": [], "error": str(error)})
        elif tag == "a" and self._a_text is not None:
            self.links_without_href.append(" ".join("".join(self._a_text).split()))
            self._a_text = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_h1:
            self._h1_text.append(data)
        if self._in_jsonld:
            self._jsonld_text.append(data)
        if self._a_text is not None:
            self._a_text.append(data)

    def record(self) -> dict:
        return {
            "title": " ".join(self.title.split()),
            "lang": self.lang,
            "description": self.description,
            "robots": self.robots,
            "googlebot": self.googlebot,
            "meta_viewport": self.meta_viewport,
            "canonical": self.canonical,
            "hreflang": self.hreflang,
            "h1": self._h1,
            "jsonld": self.jsonld,
            "jsonld_types": [kind for item in self.jsonld for kind in item.get("types") or []],
            "images_missing_alt": self.images_missing_alt,
            "links_without_href": self.links_without_href,
        }


def parse_source(html: str) -> dict:
    parser = _SourceParser()
    parser.feed(html)
    parser.close()
    return parser.record()


def compare_fields(source: dict, rendered: dict) -> list[dict]:
    changed = []
    for key in COMPARE_KEYS:
        if source.get(key) != rendered.get(key):
            changed.append({"field": key, "source": source.get(key), "rendered": rendered.get(key)})
    return changed


def source_snapshot(target: str) -> dict:
    loaded = load_html(target)
    record = parse_source(loaded["html"])
    return {"schema": SCHEMA, "kind": "source", "url": loaded["url"], "status": loaded["status"], **record}


def _document_response(client, navigation, url) -> dict:
    frame_id, loader_id = navigation.get("frameId"), navigation.get("loaderId")
    response = {}
    for ev in client.events:
        if ev.get("method") != "Network.responseReceived":
            continue
        params = ev.get("params", {})
        if params.get("type") != "Document":
            continue
        candidate = params.get("response", {})
        same_frame = params.get("frameId") == frame_id if frame_id else candidate.get("url") == url
        if same_frame and (not loader_id or params.get("loaderId") == loader_id):
            response = candidate
    headers = {str(k).lower(): v for k, v in (response.get("headers") or {}).items()}
    return {"status": response.get("status"), "mime_type": response.get("mimeType"),
            "x_robots_tag": headers.get("x-robots-tag"), "url": response.get("url")}


def rendered_snapshot(target: str, *, width=800, height=600, timeout_s=30.0) -> dict:
    resolved = btk.resolve_chromium()
    page, root = _target_url(target, None)
    server = btk.serve_static(root) if root is not None else None
    with (server or _null_serve()) as base:
        url = _page_href(page, base)
        with btk._chromium_profile() as profile_dir:
            cmd = [resolved["path"], f"--user-data-dir={profile_dir}",
                   *_launch_flags(headed=False, width=width, height=height, no_sandbox=_no_sandbox()),
                   "about:blank"]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=os.name == "posix")
            client = None
            try:
                client = btk._CdpLiteClient(_wait_devtools(profile_dir, proc, timeout_s), timeout_s=timeout_s)
                btk._cdp_viewport(client, width, height)
                client.call("Network.enable")
                navigation = btk._cdp_navigate(client, url, timeout_s=timeout_s)
                rendered = btk._cdp_eval(client, RENDER_JS)
                document = _document_response(client, navigation, url)
                return {"schema": SCHEMA, "kind": "rendered", "chromium": resolved,
                        "viewport": {"width": width, "height": height},
                        "document": document, **rendered}
            finally:
                if client is not None:
                    client.close()
                btk._stop_chromium(proc)


def page_snapshot(target: str, *, width=800, height=600, timeout_s=30.0) -> dict:
    source = source_snapshot(target)
    rendered = rendered_snapshot(target, width=width, height=height, timeout_s=timeout_s)
    return {"schema": SCHEMA, "kind": "compare", "source": source, "rendered": rendered,
            "changed": compare_fields(source, rendered)}


def parse_size(text: str) -> tuple[int, int]:
    raw = text.lower().replace(" ", "")
    if "x" not in raw:
        raise ValueError("size must be WxH")
    width, height = (int(part) for part in raw.split("x", 1))
    if width < 1 or height < 1:
        raise ValueError("size must be positive")
    return width, height


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    source = sub.add_parser("source", help="read SEO fields from source HTML without a browser")
    source.add_argument("target")
    page = sub.add_parser("page", help="render the page in Chromium and compare with the source HTML")
    page.add_argument("target")
    page.add_argument("--size", default="800x600")
    args = parser.parse_args(argv)
    try:
        if args.command == "source":
            result = source_snapshot(args.target)
        else:
            width, height = parse_size(args.size)
            result = page_snapshot(args.target, width=width, height=height)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
