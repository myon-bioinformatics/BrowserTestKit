"""Source and rendered SEO field snapshots."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import btk
from btklib.seo_snapshot import SCHEMA, compare_fields, parse_source, source_snapshot

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "seo_snapshot.html"


def _have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def test_parse_source_reads_declared_fields_and_gaps():
    record = parse_source(FIXTURE.read_text(encoding="utf-8"))
    assert record["title"] == "Source title"
    assert record["canonical"] == "https://example.test/source"
    assert record["robots"] == "index,follow"
    assert record["lang"] == "ja"
    assert record["h1"] == ["案内"]
    assert record["description"] is None
    assert record["jsonld_types"] == ["WebPage"]
    assert record["images_missing_alt"]
    assert record["links_without_href"] == ["hrefなし"]


def test_compare_fields_lists_only_changed_keys():
    source = {"title": "A", "description": None, "canonical": "/", "robots": None, "lang": "ja",
              "h1": ["A"], "hreflang": [], "jsonld_types": []}
    rendered = {**source, "title": "B", "description": "now"}
    changed = compare_fields(source, rendered)
    assert [item["field"] for item in changed] == ["title", "description"]


def test_cli_source_and_help():
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    help_run = subprocess.run([sys.executable, "-S", "-m", "btklib.seo_snapshot", "--help"],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert help_run.returncode == 0 and "usage" in help_run.stdout.lower()
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.seo_snapshot", "source", str(FIXTURE)],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["schema"] == SCHEMA and payload["title"] == "Source title"
    snap = source_snapshot(str(FIXTURE))
    assert snap["h1"] == ["案内"]


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_rendered_page_sees_script_rewritten_title_and_description():
    from btklib.seo_snapshot import page_snapshot
    report = page_snapshot(str(FIXTURE), width=800, height=600)
    assert report["source"]["title"] == "Source title"
    assert report["rendered"]["title"] == "Rendered title"
    assert report["rendered"]["description"] == "描画後の説明"
    assert report["rendered"]["document"]["status"] in (200, None) or isinstance(report["rendered"]["document"]["status"], int)
    fields = {item["field"] for item in report["changed"]}
    assert {"title", "description"} <= fields
    assert report["rendered"]["images_missing_alt"]
    assert "hrefなし" in report["rendered"]["links_without_href"]
