"""Tests for btklib/layout_presets.py transferred from PySaiyanWeBoo's tools/layout_presets.py."""
from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from btklib import layout_presets as lp  # noqa: E402


SPEC = {
    "schema": lp.SCHEMA,
    "default": "grid8",
    "presets": [
        {"id": "grid8", "label": "8px grid", "vars": {"--ui-matrix-col": "160px", "--ui-matrix-gap": "8px"}},
        {"id": "compact", "label": "Compact", "vars": {"--ui-matrix-col": "120px", "--ui-matrix-gap": "4px"}},
        {"id": "wide", "label": "Wide", "vars": {"--ui-matrix-col": "320px", "--ui-matrix-gap": "16px"}},
    ],
}


def test_validate_presets_accepts_valid_spec():
    data = lp.validate_presets(SPEC)
    assert data["default"] == "grid8"
    assert [preset["id"] for preset in data["presets"]] == ["grid8", "compact", "wide"]


@pytest.mark.parametrize("change", [
    {"schema": "other"},
    {"presets": []},
    {"default": "nope"},
    {"presets": [{"id": "A", "label": "x", "vars": {"--ui-a": "1px"}}]},
    {"presets": [{"id": "a", "label": "", "vars": {"--ui-a": "1px"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"--ui-a": "red"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"color": "1px"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"--ui-a": "1px;}body{x:1px"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"--ui-a": "1px"}}, {"id": "a", "label": "y", "vars": {"--ui-a": "2px"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"--ui-a": "1px"}}, {"id": "b", "label": "y", "vars": {"--ui-b": "2px"}}]},
    {"presets": [{"id": "a", "label": "x", "vars": {"--ui-a": "1px"}, "extra": 1}]},
])
def test_validate_presets_rejects_invalid_spec(change):
    with pytest.raises(ValueError):
        lp.validate_presets({**SPEC, **change})


def test_candidates_aggregates_passing_and_failing_presets():
    data = lp.validate_presets(SPEC)
    rows = [
        {"preset": "grid8", "width": 320, "ok": True, "failed": [], "items": 4},
        {"preset": "compact", "width": 320, "ok": True, "failed": [], "items": 4},
        {"preset": "wide", "width": 320, "ok": False, "failed": ["horizontal_overflow"], "items": 4},
        {"preset": "wide", "width": 1280, "ok": True, "failed": [], "items": 4},
    ]
    result = lp.candidates(data, rows)
    assert result["schema"] == lp.CANDIDATES
    assert result["default"] == "grid8"
    assert result["by_width"] == {"320": ["grid8", "compact"], "1280": ["wide"]}
    assert result["every_width_has_a_candidate"] is True
    assert result["presets"]["wide"] == {"passed": [1280], "failed": [320]}
    assert lp.candidates(data, rows[2:3])["every_width_has_a_candidate"] is False


@pytest.mark.parametrize("widths,items", [
    ([], "li"),
    ([100], "li"),
    ([3841], "li"),
    ([True], "li"),
    ([320], ""),
    ([320], "   "),
])
def test_sweep_rejects_invalid_bounds_before_browser(widths, items):
    with pytest.raises(ValueError):
        lp.sweep("file:///x", SPEC, widths, items=items)


def _fake_playwright(outcomes):
    state = {"browser_closed": False, "pages": []}

    class FakeLocator:
        def __init__(self, page, selector):
            self.page = page
            self.selector = selector

        def click(self):
            self.page.clicks.append(self.selector)

    class FakePage:
        def __init__(self, viewport):
            self.viewport = viewport
            self.clicks = []
            self.closed = False
            self.url = None

        def goto(self, url):
            self.url = url

        def locator(self, selector):
            return FakeLocator(self, selector)

        def evaluate(self, script, arg=None):
            if arg is None:
                return None
            preset = self.clicks[-1].split('value="', 1)[1].split('"', 1)[0]
            return outcomes[(self.viewport["width"], preset, arg)]

        def close(self):
            self.closed = True

    class FakeBrowser:
        def new_page(self, *, viewport):
            page = FakePage(viewport)
            state["pages"].append(page)
            return page

        def close(self):
            state["browser_closed"] = True

    @contextmanager
    def sync_playwright():
        class PW:
            class chromium:
                @staticmethod
                def launch():
                    return FakeBrowser()

        yield PW()

    pkg = ModuleType("playwright")
    sync = ModuleType("playwright.sync_api")
    sync.sync_playwright = sync_playwright
    pkg.sync_api = sync
    return state, {"playwright": pkg, "playwright.sync_api": sync}


def test_sweep_and_cli_record_candidates_and_exit_status(tmp_path):
    outcomes = {
        (320, "grid8", ".tile"): {"failed": [], "items": 4},
        (320, "compact", ".tile"): {"failed": [], "items": 4},
        (320, "wide", ".tile"): {"failed": ["horizontal_overflow"], "items": 4},
        (1280, "grid8", ".tile"): {"failed": [], "items": 4},
        (1280, "compact", ".tile"): {"failed": [], "items": 4},
        (1280, "wide", ".tile"): {"failed": [], "items": 4},
    }
    state, modules = _fake_playwright(outcomes)
    spec_path = tmp_path / "presets.json"
    out_path = tmp_path / "candidates.json"
    html_path = tmp_path / "viewer.html"
    spec_path.write_text(json.dumps(SPEC), encoding="utf-8")
    html_path.write_text("<!doctype html>", encoding="utf-8")

    with patch.dict(sys.modules, modules):
        code = lp.main([
            "sweep", str(html_path), "--presets", str(spec_path),
            "--widths", "320", "1280", "--items", ".tile", "--out", str(out_path),
        ])
    assert code == 0
    assert state["browser_closed"] is True
    assert all(page.closed for page in state["pages"])
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["every_width_has_a_candidate"] is True
    assert saved["by_width"] == {"320": ["grid8", "compact"], "1280": ["grid8", "compact", "wide"]}
    assert saved["presets"]["wide"] == {"passed": [1280], "failed": [320]}

    # When no preset passes at a width, CLI writes evidence and exits 1.
    all_fail = {key: {"failed": ["no_items"], "items": 0} for key in outcomes}
    _, fail_modules = _fake_playwright(all_fail)
    out_fail = tmp_path / "failed.json"
    with patch.dict(sys.modules, fail_modules):
        code = lp.main([
            "sweep", str(html_path), "--presets", str(spec_path),
            "--widths", "320", "1280", "--items", ".tile", "--out", str(out_fail),
        ])
    assert code == 1
    assert json.loads(out_fail.read_text(encoding="utf-8"))["every_width_has_a_candidate"] is False
