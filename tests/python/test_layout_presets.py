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


def _outcome(validate, spec):
    try:
        return validate(spec)
    except ValueError as error:
        return ("ValueError", str(error))


def test_validation_follows_the_schema_owner_pysaiyanweboo():
    """🧬 PySaiyanWeBoo owns pswb-layout-presets/1; this validator mirrors it for the sweep. Same verdict, same message,
    on the fixed cases and on seeded random specs that sit on every bound (12 presets, 32-char id, 60-char label,
    120-char note, 4-digit lengths)."""
    import random

    pytest.importorskip("pysaiyanweboo")
    from pswlib import theme as owner
    assert (lp.SCHEMA, lp.CANDIDATES, lp.MAX_PRESETS) == (
        owner.LAYOUT_PRESETS_SCHEMA, owner.LAYOUT_CANDIDATES_SCHEMA, owner.MAX_LAYOUT_PRESETS)
    rng = random.Random(20261226)
    ids = ["a", "grid8", "a" * 32, "a" * 33, "A", "8a", "a_b", "", 7, None]
    labels = ["x", "x" * 60, "x" * 61, "", "   ", 3]
    names = ["--ui-a", "--ui-" + "a" * 48, "--ui-" + "a" * 49, "--ui-A", "color", "--ui-"]
    values = ["0", "1px", "9999px", "10000px", "1.125rem", "1.1234rem", "50%", "1fr", "1 px", "red", "1px;}", "", 1]
    notes = ["", "n" * 120, "n" * 121, None, 5]

    good_ids = ["a", "grid8", "a" * 32, "x-1"]
    good_values = ["0", "1px", "9999px", "1.125rem", "50%", "1fr"]

    def valid(count):
        chosen = rng.sample(names[:2] + ["--ui-b"], rng.choice([1, 2]))
        return {"schema": lp.SCHEMA, "presets": [
            {"id": f"{rng.choice(good_ids)[:28]}-{index}", "label": rng.choice(labels[:2]),
             "vars": {name: rng.choice(good_values) for name in chosen},
             **({"note": rng.choice(notes[:2])} if rng.random() < 0.5 else {})} for index in range(count)]}

    specs = [SPEC, None, [], {}, {**SPEC, "presets": "x"}]
    specs += [{**SPEC, **change} for change in (
        {"schema": "other"}, {"presets": []}, {"default": "nope"}, {"default": None},
        {"presets": SPEC["presets"] * 4}, {"presets": [dict(p, id=f"p{i}") for i, p in enumerate(SPEC["presets"] * 4)]},
        {"presets": [dict(p, id=f"p{i}") for i, p in enumerate(SPEC["presets"] * 5)][:13]})]
    for _ in range(600):
        spec = valid(rng.choice([1, 2, 3, 12, 13, 0]))
        if spec["presets"] and rng.random() < 0.6:  # one change, at or just past a bound
            row = rng.choice(spec["presets"])
            field = rng.choice(["id", "label", "note", "name", "value", "extra", "default", "schema", "row"])
            if field in ("id", "label", "note"):
                row[field] = rng.choice({"id": ids, "label": labels, "note": notes}[field])
            elif field == "name":
                row["vars"][rng.choice(names)] = "1px"
            elif field == "value":
                row["vars"][next(iter(row["vars"]))] = rng.choice(values)
            elif field == "extra":
                row["extra"] = 1
            elif field == "default":
                spec["default"] = rng.choice(ids + [spec["presets"][-1]["id"]])
            elif field == "schema":
                spec["schema"] = "pswb-layout-presets/2"
            else:
                spec["presets"][rng.randrange(len(spec["presets"]))] = "not an object"
        specs.append(spec)
    seen = {"accepted": 0, "rejected": 0}
    for spec in specs:
        mine = _outcome(lp.validate_presets, spec)
        assert mine == _outcome(owner.validate_layout_presets, spec), spec
        seen["rejected" if isinstance(mine, tuple) else "accepted"] += 1
    assert seen["accepted"] >= 100 and seen["rejected"] >= 100, seen  # both sides of the boundary were exercised
