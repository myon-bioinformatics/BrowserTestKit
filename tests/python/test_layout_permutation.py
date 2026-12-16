"""Tests for ontology-linked button layout permutation, press, and outcome verification."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pytest

from btklib import layout_permutation as lp


class _FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector
        self.first = self

    def scroll_into_view_if_needed(self, timeout=10000):
        return None

    def wait_for(self, state="visible", timeout=10000):
        return None

    def bounding_box(self):
        return self.page.boxes.get(self.selector, {"x": 10.0, "y": 10.0, "width": 80.0, "height": 32.0})

    def evaluate(self, script, arg):
        return self.page.hit_map.get(self.selector, {"tag": "button", "self": True})

    def is_visible(self):
        return True

    def inner_text(self):
        return self.page.texts.get(self.selector, "")

    def get_attribute(self, name):
        return None

    def count(self):
        return 1

    def click(self):
        self.page.clicked.append(self.selector)


class _FakeMouse:
    def __init__(self, page):
        self.page = page

    def click(self, x, y):
        self.page.clicks.append((x, y))
        for sel, box in self.page.boxes.items():
            if box["x"] <= x <= box["x"] + box["width"] and box["y"] <= y <= box["y"] + box["height"]:
                if self.page.hit_map.get(sel, {}).get("self", True):
                    self.page.on_press(sel)
                    break


class _FakePage:
    def __init__(self):
        self.viewport_size = {"width": 800, "height": 600}
        self.url = "http://localhost:8000/"
        self.boxes = {
            "#save": {"x": 20.0, "y": 20.0, "width": 80.0, "height": 36.0},
            "#cancel": {"x": 120.0, "y": 20.0, "width": 80.0, "height": 36.0},
        }
        self.hit_map = {
            "#save": {"tag": "button", "self": True},
            "#cancel": {"tag": "button", "self": True},
        }
        self.texts = {"#status": "idle"}
        self.classes = set()
        self.clicks = []
        self.clicked = []
        self.mouse = _FakeMouse(self)
        self.touchscreen = None
        self.undo_calls = []
        self.class_snapshots = []

    def locator(self, selector):
        return _FakeLocator(self, selector)

    def on(self, event, fn):
        return None

    def off(self, event, fn):
        return None

    def remove_listener(self, event, fn):
        return None

    def set_viewport_size(self, vp):
        self.viewport_size = dict(vp)

    def on_press(self, sel):
        if "broken-layout" in self.classes and sel == "#save":
            return  # Simulates handler failing in a rearranged layout!
        if sel == "#save":
            self.texts["#status"] = "saved"
        elif sel == "#cancel":
            self.texts["#status"] = "cancelled"

    def evaluate(self, script, arg=None):
        if "navigator.maxTouchPoints" in script:
            return False
        if "entries.sort" in script:
            return {"local": {"keys": 0, "fingerprint": "fnv1a32:00000000"}, "session": None}
        if "classList.add" in script and isinstance(arg, list):
            self.class_snapshots.append(self.classes.copy())
            self.classes.update(arg[1])
            self.classes.difference_update(arg[2])
            return "class-token"
        if "window.__btkLpSaved" in script and isinstance(arg, list):
            return "tok-1"
        if "delete window.__btkLpSaved" in script:
            if arg == "class-token":
                self.classes = self.class_snapshots.pop()
            else:
                self.undo_calls.append(arg)
            return True
        return None


class LayoutPermutationTests(unittest.TestCase):
    def test_permutation_resolution_and_spec_validation(self):
        self.assertEqual(lp.resolve_permutation(3, "identity"), [0, 1, 2])
        self.assertEqual(lp.resolve_permutation(3, "reverse"), [2, 1, 0])
        self.assertEqual(lp.resolve_permutation(3, "rotate_left"), [1, 2, 0])
        self.assertEqual(lp.resolve_permutation(3, "rotate_right"), [2, 0, 1])
        self.assertEqual(lp.resolve_permutation(3, ["swap", 0, 2]), [2, 1, 0])
        self.assertEqual(lp.resolve_permutation(3, [1, 0, 2]), [1, 0, 2])

        for bad in ("unknown", [0, 0, 1], [0, 1], ["swap", 0, 3], True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lp.resolve_permutation(3, bad)

        with self.assertRaises(ValueError):
            lp.validate_spec({"buttons": [], "variants": [{"id": "a"}]})
        with self.assertRaises(ValueError):
            lp.validate_spec({
                "buttons": [
                    {"concept": "dup", "locator": "id:a", "expect": [{"kind": "visible", "locator": "id:a"}]},
                    {"concept": "dup", "locator": "id:b", "expect": [{"kind": "visible", "locator": "id:b"}]},
                ],
                "variants": [{"id": "v1"}],
            })

    def test_verify_coverage_and_ontology_integration(self):
        spec = {
            "buttons": [
                {"concept": "action:save", "locator": "id:save",
                 "expect": [{"kind": "text_contains", "locator": "id:status", "text": "saved"}]},
                {"concept": "action:cancel", "locator": "id:cancel",
                 "expect": [{"kind": "text_contains", "locator": "id:status", "text": "cancelled"}]},
            ],
            "variants": [{"id": "default"}, {"id": "reversed"}],
        }
        full_obs = [
            {"concept": "action:save", "variant": "default", "hit_ok": True, "side_effects_ok": True,
             "outcomes": [{"kind": "text_contains", "ok": True}]},
            {"concept": "action:cancel", "variant": "default", "hit_ok": True, "side_effects_ok": True,
             "outcomes": [{"kind": "text_contains", "ok": True}]},
            {"concept": "action:save", "variant": "reversed", "hit_ok": True, "side_effects_ok": True,
             "outcomes": [{"kind": "text_contains", "ok": True}]},
            {"concept": "action:cancel", "variant": "reversed", "hit_ok": True, "side_effects_ok": True,
             "outcomes": [{"kind": "text_contains", "ok": True}]},
        ]

        # Test standalone AND with real ONTO / OnTautoLogy if present as siblings.
        root = Path(__file__).resolve().parents[3]
        onto_mod = ontautology_mod = None
        if (root / "ONTO" / "onto.py").is_file() and (root / "OnTautoLogy" / "ontautology.py").is_file():
            sys.path.insert(0, str(root / "ONTO"))
            sys.path.insert(0, str(root / "OnTautoLogy"))
            import onto as onto_mod  # type: ignore
            import ontautology as ontautology_mod  # type: ignore

        ok_res = lp.verify_coverage(spec, full_obs, onto=onto_mod, ontautology=ontautology_mod)
        self.assertEqual(ok_res["status"], "pass")
        self.assertEqual(ok_res["untested"], [])
        self.assertEqual(ok_res["summary"], {"total_required": 4, "tested": 4, "passed": 4, "failed": 0, "untested": 0})

        # Missing case (untested) must fail even if the tested ones passed.
        partial = lp.verify_coverage(spec, full_obs[:3], onto=onto_mod, ontautology=ontautology_mod)
        self.assertEqual(partial["status"], "fail")
        self.assertEqual(partial["untested"], [{"concept": "action:cancel", "variant": "reversed"}])
        self.assertFalse(partial["facts"]["all_concepts_exercised"])

        # Clicked, but outcome failed -> must fail!
        bad_outcome = [*full_obs[:3], {**full_obs[3], "outcomes": [{"kind": "text_contains", "ok": False}]}]
        failed = lp.verify_coverage(spec, bad_outcome, onto=onto_mod, ontautology=ontautology_mod)
        self.assertEqual(failed["status"], "fail")
        self.assertFalse(failed["facts"]["all_outcomes_matched"])
        self.assertEqual(sum(e["relation"] == "observedIn" for e in partial["ontology_graph"]["edges"]), 3)

        # The declared plan is independent of the observed list.
        for invalid in (
            [*full_obs, full_obs[0]],
            [*full_obs, {**full_obs[0], "variant": "unknown"}],
            [{**full_obs[0], "hit_ok": "false"}, *full_obs[1:]],
            [{**full_obs[0], "outcomes": [{"kind": "visible", "ok": True}]}, *full_obs[1:]],
            [{**full_obs[0], "outcomes": [{"kind": "text_contains", "ok": "false"}]}, *full_obs[1:]],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                lp.verify_coverage(spec, invalid)
        two_checks = {**spec, "buttons": [
            {**spec["buttons"][0], "expect": [*spec["buttons"][0]["expect"],
                                               {"kind": "visible", "locator": "id:status"}]},
            spec["buttons"][1],
        ]}
        with self.assertRaises(ValueError):
            lp.verify_coverage(two_checks, full_obs)

        # Replaying retained records must not change coverage or observe again.
        self.assertTrue(lp._check_report(ok_res)[0])
        self.assertFalse(lp._check_report(partial)[0])
        self.assertFalse(lp._check_report(failed)[0])
        for invalid in (
            {**ok_res, "records": []},
            {**ok_res, "records": ok_res["records"][:-1]},
            {**ok_res, "records": [*ok_res["records"], ok_res["records"][0]]},
            {**ok_res, "summary": {**ok_res["summary"], "passed": True}},
            {**ok_res, "plan": None},
            {"schema": lp.SCHEMA, "status": "pass", "records": [],
             "summary": {"total_required": 0, "passed": 0, "failed": 0, "untested": 0}},
        ):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                lp._check_report(invalid)

    def test_run_layout_matrix_detects_broken_rearranged_outcome_and_restores(self):
        spec = {
            "buttons": [
                {"concept": "action:save", "locator": "css:#save",
                 "expect": [{"kind": "text_equals", "locator": "css:#status", "text": "saved"}]},
                {"concept": "action:cancel", "locator": "css:#cancel",
                 "expect": [{"kind": "text_equals", "locator": "css:#status", "text": "cancelled"}]},
            ],
            "variants": [
                {"id": "default", "dom_order": "identity"},
                {"id": "reversed", "dom_order": "reverse", "viewport": "390x844"},
                {"id": "broken_class", "add_class": ["broken-layout"]},
            ],
        }
        page = _FakePage()
        report = lp.run_layout_matrix(
            page,
            spec,
            reset_fn=lambda p, v, b: p.texts.__setitem__("#status", "idle"),
        )

        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["summary"]["total_required"], 6)
        self.assertEqual(report["summary"]["passed"], 5)
        self.assertEqual(report["summary"]["failed"], 1)
        self.assertEqual(page.classes, set())
        self.assertEqual(page.viewport_size, {"width": 800, "height": 600})
        self.assertEqual(page.undo_calls, ["tok-1", "tok-1"])

        # Passing matrix without the broken-layout variant.
        clean_spec = {**spec, "variants": spec["variants"][:2]}
        clean_report = lp.run_layout_matrix(
            page,
            clean_spec,
            reset_fn=lambda p, v, b: p.texts.__setitem__("#status", "idle"),
        )
        self.assertEqual(clean_report["status"], "pass")

        with tempfile.TemporaryDirectory() as tmp:
            ok_path = Path(tmp) / "ok.json"
            fail_path = Path(tmp) / "fail.json"
            ok_path.write_text(json.dumps(clean_report), encoding="utf-8")
            fail_path.write_text(json.dumps(report), encoding="utf-8")

            r_ok = subprocess.run(
                [sys.executable, "-S", "-m", "btklib.layout_permutation", "check", str(ok_path)],
                cwd=Path(__file__).resolve().parents[2],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)

            r_fail = subprocess.run(
                [sys.executable, "-S", "-m", "btklib.layout_permutation", "check", str(fail_path)],
                cwd=Path(__file__).resolve().parents[2],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_fail.returncode, 1, r_fail.stderr)


@pytest.mark.browser
def test_dom_order_preserves_mixed_slots_and_rejects_lost_restoration():
    from playwright.sync_api import Error, sync_playwright

    html = ('<div id="row">前<button id="a" data-btk-lp-idx="keep">A</button>'
            '<!--gap--><span id="gap">中</span>文字<button id="b">B</button>'
            '<button id="c">C</button>後</div>')
    buttons = [{"locator": f"id:{name}"} for name in "abc"]
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 640})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for order in itertools.permutations(range(3)):
                    page.set_content(html)
                    original = page.locator("#row").inner_html()
                    page.evaluate("window.originalNodes = Array.from(document.querySelector('#row').childNodes)")
                    undo = lp.apply_variant(page, {"dom_order": list(order)}, buttons)
                    assert page.locator("#row button").evaluate_all(
                        "(els) => els.map(e => e.id)") == ["abc"[i] for i in order]
                    assert page.evaluate(
                        "Array.from(document.querySelector('#row').childNodes).every("
                        "(node, i) => node.tagName === 'BUTTON' || node === window.originalNodes[i])")
                    lp.restore_variant(page, undo)
                    assert page.locator("#row").inner_html() == original
                    assert page.evaluate(
                        "Array.from(document.querySelector('#row').childNodes).every("
                        "(node, i) => node === window.originalNodes[i])")
        page.set_content(html)
        original = page.locator("#row").inner_html()
        with pytest.raises(Error, match="duplicate button elements"):
            lp.apply_variant(page, {"dom_order": "reverse"},
                             [buttons[0], {"locator": "css:button:first-of-type"}])
        assert page.locator("#row").inner_html() == original
        undo = lp.apply_variant(page, {"dom_order": "reverse"}, buttons)
        page.locator("#gap").evaluate("(el) => el.remove()")
        changed = page.locator("#row").inner_html()
        with pytest.raises(Error, match="layout changed before restoration"):
            lp.restore_variant(page, undo)
        assert page.locator("#row").inner_html() == changed
        with pytest.raises(RuntimeError, match="restoration token missing"):
            lp.restore_variant(page, undo)


@pytest.mark.browser
def test_css_order_restores_priority_and_preserves_unrelated_styles():
    from playwright.sync_api import Error, sync_playwright

    html = ('<style>#row {display:flex} #c {order:20 !important}</style>'
            '<div id="row"><button id="a" style="order: 5 !important; color: red">A</button>'
            '<button id="b">B</button><button id="c" style="">C</button></div>')
    buttons = [{"locator": f"id:{name}"} for name in "abc"]
    snapshot = ("() => Array.from(document.querySelectorAll('#row button')).map(e => ["
                "e.style.getPropertyValue('order'), e.style.getPropertyPriority('order'), "
                "e.hasAttribute('style'), getComputedStyle(e).order])")
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 640})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for order in itertools.permutations(range(3)):
                    page.set_content(html)
                    original = page.evaluate(snapshot)
                    undo = lp.apply_variant(page, {"css_order": list(order)}, buttons)
                    assert [int(row[3]) for row in page.evaluate(snapshot)] == [
                        order.index(i) for i in range(3)]
                    lp.restore_variant(page, undo)
                    assert page.evaluate(snapshot) == original
        page.set_content(html)
        undo = lp.apply_variant(page, {"css_order": "reverse"}, buttons)
        page.locator("#b").evaluate("(e) => e.style.color = 'blue'")
        lp.restore_variant(page, undo)
        assert page.locator("#b").evaluate("(e) => e.style.color") == "blue"
        for change in ("e => e.remove()", "e => e.style.order = '77'"):
            page.set_content(html)
            undo = lp.apply_variant(page, {"css_order": "reverse"}, buttons)
            page.locator("#b").evaluate(change)
            changed = page.evaluate(snapshot)
            with pytest.raises(Error, match="CSS order changed before restoration"):
                lp.restore_variant(page, undo)
            assert page.evaluate(snapshot) == changed


@pytest.mark.browser
def test_combined_layout_failure_restores_completed_steps():
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(viewport={"width": 800, "height": 600})
        page.set_content('<html class="original"><body>hello</body></html>')
        with pytest.raises(Error, match="missing style target"):
            lp.apply_variant(page, {
                "viewport": "320x640",
                "add_class": ["mutated"],
                "remove_class": ["original"],
                "css_styles": {"#missing": {"color": "red"}},
            }, [])
        assert page.viewport_size == {"width": 800, "height": 600}
        assert page.locator("html").get_attribute("class") == "original"

        page.set_viewport_size({"width": 320, "height": 640})
        with pytest.raises(RuntimeError, match="layout restoration token missing"):
            lp.restore_variant(page, [
                ("viewport", {"width": 800, "height": 600}),
                ("reorder", "missing-token"),
            ])
        assert page.viewport_size == {"width": 800, "height": 600}


@pytest.mark.browser
def test_class_restoration_uses_original_node_and_rejects_stale_state():
    from playwright.sync_api import Error, sync_playwright

    cases = (
        ('<div id="a" class="original"></div>', ".original", ["changed"], ["original"]),
        ('<div id="a"></div>', "#a", ["both"], ["both"]),
        ('<div id="a"></div>', "#a", ["temp"], []),
        ('<div id="a" class="x  y"></div>', "#a", ["temp"], ["x"]),
    )
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 640})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for html, selector, added, removed in cases:
                    page.set_content(html)
                    before = page.locator("#a").get_attribute("class")
                    undo = lp.apply_variant(page, {
                        "class_target": selector, "add_class": added, "remove_class": removed,
                    }, [])
                    lp.restore_variant(page, undo)
                    assert page.locator("#a").get_attribute("class") == before

        for change in ("e => e.remove()", "e => e.classList.add('external')",
                       "e => e.replaceWith(e.cloneNode(true))"):
            page.set_content(cases[0][0])
            undo = lp.apply_variant(page, {
                "class_target": "#a", "add_class": ["changed"], "remove_class": ["original"],
            }, [])
            page.locator("#a").evaluate(change)
            changed = page.locator("body").inner_html()
            with pytest.raises(Error, match="layout class changed before restoration"):
                lp.restore_variant(page, undo)
            assert page.locator("body").inner_html() == changed
            with pytest.raises(RuntimeError, match="restoration token missing"):
                lp.restore_variant(page, undo)


@pytest.mark.browser
def test_style_restoration_uses_original_nodes_and_exact_attributes():
    from playwright.sync_api import Error, sync_playwright

    cases = (
        ('<div id="a" style="color: green !important"></div>',
         {'[style="color: green !important"]': {"color": "red"}}),
        ('<div id="a"></div>', {"#a": {"color": "red"}}),
        ('<div id="a" class="alias" style="color: green !important"></div>',
         {"#a": {"color": "red"}, ".alias": {"color": "blue"}}),
        ('<div id="a" style="margin: 2px !important; color: green"></div>',
         {"#a": {"marginLeft": "8px", "margin": "3px"}}),
    )
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page()
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 640})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for html, overrides in cases:
                    page.set_content(html)
                    before = page.locator("body").inner_html()
                    undo = lp.apply_variant(page, {"css_styles": overrides}, [])
                    assert page.locator("body").inner_html() != before
                    lp.restore_variant(page, undo)
                    assert page.locator("body").inner_html() == before

                for change in ("e => e.remove()", "e => e.replaceWith(e.cloneNode(true))",
                               "e => e.style.color = 'purple'"):
                    page.set_content('<div id="a"></div><div id="b"></div>')
                    undo = lp.apply_variant(page, {
                        "css_styles": {"#a": {"color": "red"}, "#b": {"color": "blue"}},
                    }, [])
                    page.locator("#b").evaluate(change)
                    changed = page.locator("body").inner_html()
                    with pytest.raises(Error, match="layout style changed before restoration"):
                        lp.restore_variant(page, undo)
                    assert page.locator("body").inner_html() == changed
                    with pytest.raises(RuntimeError, match="restoration token missing"):
                        lp.restore_variant(page, undo)


@pytest.mark.browser
def test_layout_preflight_rejects_invalid_later_targets_without_writes():
    from playwright.sync_api import Error, sync_playwright

    html = '<div id="a" class="original" style="color:green"></div><div id="b" style="color:black"></div>'
    invalid = (
        {"css_styles": {"#a": {"color": "red"}, "#missing": {"color": "blue"}}},
        {"css_styles": {"#a": {"color": "red"}, "[": {"color": "blue"}}},
        {"css_styles": {"#a": {"color": "red"}, "#b": None}},
        {"class_target": "#a", "add_class": ["changed", "bad token"]},
    )
    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(viewport={"width": 800, "height": 600})
        for variant in invalid:
            page.set_content(html)
            before = page.locator("body").inner_html()
            with pytest.raises(Error):
                lp.apply_variant(page, {"viewport": "320x640", **variant}, [])
            assert page.locator("body").inner_html() == before
            assert page.viewport_size == {"width": 800, "height": 600}

        undo = lp.apply_variant(page, {
            "class_target": "#a", "add_class": ["changed"], "remove_class": ["original"],
            "css_styles": {"#a": {"color": "red"}, "#b": {"color": "blue"}},
        }, [])
        assert page.locator("#a").get_attribute("class") == "changed"
        assert page.locator("#a").evaluate("el => el.style.color") == "red"
        assert page.locator("#b").evaluate("el => el.style.color") == "blue"
        lp.restore_variant(page, undo)
        assert page.locator("#a").get_attribute("class") == "original"
        assert page.locator("#a").evaluate("el => el.style.color") == "green"
        assert page.locator("#b").evaluate("el => el.style.color") == "black"


def test_combined_layout_preserves_application_and_rollback_errors():
    page = _FakePage()
    with patch.object(page, "set_viewport_size", side_effect=[None, RuntimeError("restore failed")]):
        with pytest.raises(ExceptionGroup) as caught:
            lp.apply_variant(page, {"viewport": "320x640", "dom_order": "invalid"},
                             [{"locator": "id:save"}])
    assert [type(exc) for exc in caught.value.exceptions] == [ValueError, RuntimeError]
    assert str(caught.value.exceptions[1]) == "restore failed"


if __name__ == "__main__":
    unittest.main()
