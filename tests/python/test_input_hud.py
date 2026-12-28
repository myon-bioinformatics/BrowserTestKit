"""Unit tests for the test-only btklib.input_hud module."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from btklib import input_hud

ROOT = Path(__file__).resolve().parents[2]



def test_cold_parallel_toon_tables():
    # Exercise the actual HUD, MIDI and sign tables with no previously loaded
    # TOON codec; a serial parse in the parent cannot warm the child.
    from btklib.json_structure import parse_toon

    names = ["input_hud.toon", "midi_pad_map.toon", "emoji-signs.toon"]
    expected = [
        parse_toon((ROOT / "btklib" / name).read_text(encoding="utf-8"))
        for name in names
    ]
    script = """
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import json
import sys
from btklib.json_structure import parse_toon
names, expected = json.load(sys.stdin)
texts = [(Path("btklib") / name).read_text(encoding="utf-8") for name in names]
barrier = Barrier(16)
def check(worker):
    barrier.wait(timeout=10)
    for turn in range(25):
        index = (worker + turn) % len(texts)
        assert parse_toon(texts[index]) == expected[index]
with ThreadPoolExecutor(max_workers=16) as pool:
    list(pool.map(check, range(16)))
"""
    result = subprocess.run(
        [sys.executable, "-S", "-c", script],
        cwd=ROOT,
        input=json.dumps([names, expected]),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_normalize_key_and_parse_shortcut():
    assert input_hud.normalize_key("Primary") == "Ctrl"
    assert input_hud.normalize_key("ControlOrMeta") == "Ctrl"
    assert input_hud.normalize_key("s") == "S"
    assert input_hud.normalize_key("Tab") == "Tab"
    assert input_hud.normalize_key("Escape") == "Esc"
    assert input_hud.normalize_key("ArrowDown") == "Down"
    assert input_hud.normalize_key("Hankaku") == "半角"
    assert input_hud.normalize_key("Eisu") == "英数"
    assert input_hud.normalize_key("NonConvert") == "無変換"
    assert input_hud.normalize_key(" ") == "Space"

    assert input_hud.parse_shortcut("Primary+s") == ["Ctrl", "S"]
    assert input_hud.parse_shortcut("ControlOrMeta+Shift+z") == ["Ctrl", "Shift", "Z"]

    with pytest.raises(ValueError):
        input_hud.normalize_key("")
    with pytest.raises(ValueError):
        input_hud.parse_shortcut("   ")


def test_validate_state_full_and_negative_inputs():
    raw = {
        "schema": input_hud.SCHEMA,
        "shortcut": "Ctrl+S",
        "keys": ["Tab"],
        "ime": {"mode": "zenkaku", "composing": True, "text": "ほぞん"},
        "mouse": {
            "x": 320,
            "y": 240,
            "norm_x": 0.75,
            "norm_y": 0.25,
            "buttons": ["left"],
            "wheel_dy": -120,
            "dragging": True,
            "drag_from": [0.2, 0.2],
            "cursor": "grabbing",
        },
        "touch": {"active": True, "gesture": "swipe", "points": [{"id": 0, "norm_x": 0.4, "norm_y": 0.6}]},
        "focus": {"selector": "#save-btn", "role": "button", "tag": "button", "name": "保存"},
        "nav": {"url": "http://127.0.0.1:8765/", "can_back": True, "can_forward": False, "viewport": "390x844"},
        "toast": {"status": "ok", "label": "Ctrl+S 保存完了", "detail": "200 OK"},
        "scenario": {
            "network": "latency",
            "latency_ms": 800,
            "http_status": None,
            "color_scheme": "dark",
            "reduced_motion": True,
            "locale": "ja-JP",
        },
        "hit_test": {"status": "hit", "target": "#save-btn", "actual": "#save-btn"},
        "step": {"index": 2, "total": 5, "action": "shortcut:Primary+s", "settle_quiet": True, "dialog": "confirm"},
    }
    validated = input_hud.validate_state(raw)
    assert validated["keys"] == ["Tab", "Ctrl", "S"]
    assert validated["ime"]["composing"] is True
    assert validated["scenario"]["network"] == "latency"

    with pytest.raises(ValueError, match="schema"):
        input_hud.validate_state({"schema": "other/1"})
    with pytest.raises(ValueError, match="norm_x"):
        input_hud.validate_state({"mouse": {"norm_x": 1.5, "norm_y": 0.5}})
    with pytest.raises(ValueError, match="network"):
        input_hud.validate_state({"scenario": {"network": "broken"}})
    with pytest.raises(ValueError, match="toast.status"):
        input_hud.validate_state({"toast": {"status": "nope"}})
    with pytest.raises(ValueError, match="hit_test.status"):
        input_hud.validate_state({"hit_test": {"status": "unknown"}})


def test_hud_numeric_conversion_rejects_invalid_json_without_traceback(tmp_path, capsys):
    invalid = (10**400, -10**400, None, [], {})
    for field in ("x", "y", "norm_x", "norm_y", "wheel_dx", "wheel_dy"):
        for value in invalid:
            with pytest.raises(ValueError, match="mouse"):
                input_hud.validate_state({"mouse": {field: value}})
    for field in ("norm_x", "norm_y", "id"):
        for value in invalid:
            if field == "id" and type(value) is int:
                continue  # Integer IDs are not constrained to binary64.
            with pytest.raises(ValueError, match="touch point"):
                input_hud.validate_state({"touch": {"points": [{field: value}]}})

    state = input_hud.validate_state({"mouse": {"norm_x": "0.25"},
                                     "touch": {"points": [{"id": "3", "norm_y": "0.75"}]}})
    assert state["mouse"]["norm_x"] == 0.25
    assert state["touch"]["points"] == [{"id": 3, "norm_x": 0.5, "norm_y": 0.75}]

    path = tmp_path / "invalid.json"
    out = tmp_path / "hud.svg"
    for payload in ({"mouse": {"x": 10**400}}, {"touch": {"points": [{"norm_x": None}]}}):
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert input_hud.main(["--state", str(path), "--format", "svg", "--out", str(out)]) == 2
        captured = capsys.readouterr()
        assert captured.err.startswith("input_hud:")
        assert "Traceback" not in captured.err
        assert not captured.out
        assert not out.exists()


def test_states_from_observe_run_maps_actions_and_errors():
    from btk import parse_step, publish_step

    def record(action, status, index, **extra):
        return publish_step(parse_step(action), {"status": status, **extra},
                            url_before="http://localhost/", url_after="http://localhost/", index=index)

    snapshot = {"schema": "btk-page-observe/1",
                "environment": {"viewport": {"width": 390, "height": 844}},
                "sections": {"dialogs": {"items": [{"type": "alert"}]}}}
    run_doc = {
        "schema": "btk-page-observe-run/1",
        "steps": [
            record("shortcut:Primary+s", "done", 1, key_resolved="ControlOrMeta+s"),
            record("settle", "done", 2, quiet=False),
            record("swipe:id:canvas", "unsupported", 3),
            record("click:id:missing", "error", 4, reason="missing"),
            {"action": "hover", "index": 5},
        ],
        "observations": [snapshot, snapshot, snapshot, snapshot],
    }
    states = input_hud.states_from_observe_run(run_doc)
    assert len(states) == 5
    assert states[0]["keys"] == ["Ctrl", "S"]
    assert states[0]["nav"]["viewport"] == "390x844"
    assert states[0]["step"]["index"] == 1
    assert states[0]["step"]["total"] == 5
    assert states[1]["step"]["dialog"] == "alert"
    assert states[1]["step"]["settle_quiet"] is False
    assert [s["toast"]["status"] for s in states] == ["ok", "warn", "warn", "fail", "pending"]
    assert states[3]["toast"]["detail"] == "missing"
    assert states[3]["nav"]["viewport"] == "unknown"
    for state in states:
        assert state["mouse"]["cursor"] == "unknown"
        assert state["mouse"]["drag_from"] is None
        assert state["mouse"]["buttons"] == []
        assert state["touch"]["points"] == []
        assert state["touch"]["active"] is False
        assert 'r="5" fill="#ff5252"' not in input_hud.render_hud_svg(state)
    with pytest.raises(ValueError, match="btk-page-observe-run/1"):
        input_hud.states_from_observe_run({"steps": []})


def test_render_svg_html_and_js_escape_and_highlight():
    state = input_hud.validate_state({
        "shortcut": "Ctrl+S",
        "mouse": {"buttons": ["left"], "dragging": True, "drag_from": [0.1, 0.2], "norm_x": 0.8, "norm_y": 0.7},
        "toast": {"status": "ok", "label": "Ctrl+S <保存完了>"},
        "focus": {"selector": "#x<script>"},
        "hit_test": {"status": "occluded", "target": "#a", "actual": "#b"},
    })
    svg = input_hud.render_hud_svg(state)
    assert 'data-btk-hud="1"' in svg
    assert 'data-key="Ctrl" data-pressed="true"' in svg
    assert 'data-key="S" data-pressed="true"' in svg
    assert 'data-key="Tab" data-pressed="false"' in svg
    assert "Ctrl+S &lt;保存完了&gt;" in svg
    assert "#x&lt;script&gt;" in svg
    assert "HIT: OCCLUDED" in svg

    html_doc = input_hud.render_hud_html(state, standalone=True)
    assert "<!DOCTYPE html>" in html_doc
    assert 'id="btk-hud-state"' in html_doc

    mount = input_hud.hud_mount_js(state)
    unmount = input_hud.hud_unmount_js()
    assert "pointerEvents: 'none'" in mount
    assert "data-btk-hud-host" in unmount


def test_cli_runs_under_python_s(tmp_path):
    state_path = tmp_path / "state.json"
    out_path = tmp_path / "hud.html"
    state_path.write_text(json.dumps({"shortcut": "Ctrl+S", "toast": {"status": "ok", "label": "保存完了"}}), encoding="utf-8")

    ok = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.input_hud", "--state", str(state_path), "--format", "html", "--out", str(out_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert out_path.exists()
    assert 'data-key="S" data-pressed="true"' in out_path.read_text(encoding="utf-8")

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"scenario": {"network": "invalid"}}), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.input_hud", "--state", str(bad_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 2
    assert "scenario.network" in bad.stderr


def test_state_from_gif_step_and_evidence_gif_cli_flag():
    project = input_hud.state_from_gif_step
    press = {"press": "ControlOrMeta+s"}
    assert project(press)["toast"]["status"] == "pending"
    assert project(press, ok=False)["keys"] == []
    assert project(press, ok=True)["keys"] == ["Ctrl", "S"]

    for step in ({"fill": ["#title", "秘密の入力"]}, {"click": "#btn"}, {"select": ["#title", "x"]},
                 {"scroll": 400}, {"pointer": {"selector": "#btn", "preset": "finger"}}):
        state = project(step, ok=True)
        assert state["focus"]["selector"] is None and state["ime"]["mode"] == "unknown"
        assert "秘密の入力" not in json.dumps(state, ensure_ascii=False)
        assert state["mouse"]["buttons"] == [] and state["mouse"]["wheel_dy"] == 0
        assert state["mouse"]["cursor"] == "unknown" and state["hit_test"]["status"] is None
        assert state["scenario"]["locale"] is None and state["scenario"]["reduced_motion"] is None
        svg = input_hud.render_hud_svg(state)
        assert "1280x800" not in svg and "ONLINE" not in svg and 'r="5" fill="#ff5252"' not in svg

    layout = {"layout": ["#a"]}
    check = {"ok": True, "complete": True, "frames": 2, "targets": ["#a"]}
    assert project(layout, layout_check=check)["hit_test"]["status"] == "hit"
    for delta in ({"ok": False, "failed": ["shift:#a"]}, {"targets": []}, {"complete": False}):
        assert project(layout, layout_check={**check, **delta})["hit_test"]["status"] is None
    assert project({"layout": {"flutter_semantics": True}}, layout_check=check)["hit_test"]["status"] is None

    help_res = subprocess.run(
        [sys.executable, "-m", "btklib.evidence_gif", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_res.returncode == 0
    assert "--input-hud" in help_res.stdout


def test_gif_pointer_needs_matching_event_and_preserves_computed_cursor():
    pointer = {"selector": "#save", "action": "click"}
    down = {"event": "pointerdown", "input": "mouse", "target": "button", "buttons": 1}
    click = {"event": "click", "buttons": 0, "target": "button", "position": {"x": 0.1, "y": 0.8},
             "viewport": {"x": 0, "y": 0, "width": 320, "height": 480},
             "client": {"x": 32, "y": 384}, "cursor": 'url("private.png"), help'}
    record = {**pointer, "status": "observed", "events": [down, click]}

    def project(ok=True, **delta):
        return input_hud.state_from_gif_step({"pointer": pointer}, ok=ok, pointer_record={**record, **delta})

    state = project()
    assert state["mouse"]["cursor"] == "help" and state["mouse"]["buttons"] == []
    assert state["mouse"]["x"] == 32 and state["mouse"]["norm_y"] == 0.8
    assert "private.png" not in input_hud.render_hud_svg(state)
    for source in (None, "mouse"):
        assert project(events=[down, {**click, "input": source}])["hit_test"]["status"] == "hit"
    for change in ({"events": []}, {"events": [None]}, {"events": [down, {**click, "client": None}]},
                   {"events": [down, {**click, "input": "touch"}]}, {"events": [down, {**click, "target": None}]},
                   {"events": [{**down, "target": ""}, click]}, {"events": [click, down]}, {"events": [{**down, "input": "touch"}, click]},
                   {"events": [down, {**click, "position": {"x": 1, "y": 0}}]}, {"status": "viewport_changed"},
                   {"status": "document_changed"}, {"selector": "#other"}, {"action": "tap"}, {"ok": False}):
        state = project(**change)
        assert state["toast"]["status"] != "ok" and state["hit_test"]["status"] is None
        assert state["mouse"]["cursor"] == "unknown" and not state["touch"]["active"]


def test_tap_marks_matched_touch_release_independently_of_compatibility_click():
    down = {"event": "pointerdown", "input": "touch", "target": "button", "pointer_id": 2, "buttons": 1}
    up = {**down, "event": "pointerup", "same_target": True, "buttons": 0,
          "position": {"x": 0.3, "y": 0.2}, "client": {"x": 96, "y": 128},
          "viewport": {"x": 0, "y": 0, "width": 320, "height": 640}}
    click = {**up, "event": "click", "input": "mouse", "pointer_id": 1, "position": {"x": 0.4, "y": 0.5}}
    assert input_hud.pointer_event("tap", [down, up, click]) is up
    assert input_hud.pointer_event("tap", [down, up]) is up
    assert input_hud.pointer_event("tap", [down, click]) is None
    assert input_hud.pointer_event("tap", [up, down, click]) is None
    for invalid in ({"input": "mouse"}, {"input": None}, {"pointer_id": 3}, {"pointer_id": None},
                    {"same_target": False}, {"target": None}, {"buttons": 1}):
        assert input_hud.pointer_event("tap", [down, {**up, **invalid}, click]) is None


@pytest.mark.parametrize("gesture,source,completion", [("click", "mouse", "click"), ("tap", "touch", "pointerup")])
def test_gif_pointer_rejects_contradictory_button_evidence(gesture, source, completion):
    pointer = {"selector": "#save", "action": gesture}
    down = {"event": "pointerdown", "input": source, "target": "button", "pointer_id": 2, "buttons": 1}
    end = {**down, "event": completion, "buttons": 0, "same_target": True,
           "position": {"x": 0.1, "y": 0.2}, "client": {"x": 32, "y": 64},
           "viewport": {"x": 0, "y": 0, "width": 320, "height": 320}}

    def project(events):
        record = {**pointer, "status": "observed", "events": events}
        return input_hud.state_from_gif_step({"pointer": pointer}, ok=True, pointer_record=record)

    assert input_hud.pointer_event(gesture, [down, end]) is end
    assert project([down, end])["hit_test"]["status"] == "hit"
    for events in ([{**down, "buttons": value}, end] for value in (None, 0, 2, True)):
        assert input_hud.pointer_event(gesture, events) is None
        assert project(events)["hit_test"]["status"] is None
        assert project(events)["toast"]["status"] == "pending"
    for events in ([down, {**end, "buttons": value}] for value in (None, 1, 2, False)):
        assert input_hud.pointer_event(gesture, events) is None
        assert project(events)["hit_test"]["status"] is None
        assert project(events)["toast"]["status"] == "pending"


def test_passive_hover_rejects_pressed_button_evidence():
    pointer = {"selector": "#save", "action": "hover"}
    move = {"event": "pointermove", "input": "mouse", "target": "button", "buttons": 0,
            "position": {"x": 0.1, "y": 0.2}, "client": {"x": 32, "y": 64},
            "viewport": {"x": 0, "y": 0, "width": 320, "height": 320}, "cursor": "help"}

    def project(events):
        record = {**pointer, "status": "observed", "events": events}
        return input_hud.state_from_gif_step({"pointer": pointer}, ok=True, pointer_record=record)

    assert input_hud.pointer_event("hover", [move]) is move
    assert project([move])["hit_test"]["status"] == "hit"
    assert project([move])["mouse"]["cursor"] == "help"
    for value in (1, 2, 4, 3, None, False, 0.0, -1):
        dragged = {**move, "buttons": value}
        assert input_hud.pointer_event("hover", [move, dragged]) is None
        state = project([move, dragged])
        assert state["hit_test"]["status"] is None
        assert state["mouse"]["cursor"] == "unknown"
        assert state["toast"]["status"] == "pending"


@pytest.mark.parametrize("gesture,source,completion", [
    ("hover", "mouse", "pointermove"), ("click", "mouse", "click"), ("tap", "touch", "pointerup"),
])
def test_pointer_rejects_coordinates_outside_float_range(gesture, source, completion):
    pointer = {"selector": "#save", "action": gesture}
    down = {"event": "pointerdown", "input": source, "target": "button", "pointer_id": 2, "buttons": 1}
    end = {**down, "event": completion, "buttons": 0, "same_target": True,
           "position": {"x": 0.1, "y": 0.2}, "client": {"x": 32, "y": 64},
           "viewport": {"x": 0, "y": 0, "width": 320, "height": 320}}
    prefix = [] if gesture == "hover" else [down]
    assert input_hud.pointer_event(gesture, [*prefix, end]) is end
    for field in ("client", "position"):
        for axis in ("x", "y"):
            for value in (10**400, -10**400):
                altered = {**end, field: {**end[field], axis: value}}
                events = [*prefix, altered]
                assert input_hud.pointer_event(gesture, events) is None
                state = input_hud.state_from_gif_step(
                    {"pointer": pointer}, ok=True,
                    pointer_record={**pointer, "status": "observed", "events": events})
                assert state["hit_test"]["status"] is None
                assert state["toast"]["status"] == "pending"


@pytest.mark.parametrize("gesture,source,completion", [
    ("hover", "mouse", "pointermove"), ("click", "mouse", "click"), ("tap", "touch", "pointerup"),
])
def test_pointer_requires_consistent_measured_viewport(gesture, source, completion):
    pointer = {"selector": "#save", "action": gesture}
    down = {"event": "pointerdown", "input": source, "target": "button", "pointer_id": 2, "buttons": 1}
    viewport = {"x": 10.25, "y": 20.5, "width": 320.5, "height": 640.5}
    end = {**down, "event": completion, "buttons": 0, "same_target": True,
           "viewport": viewport, "client": {"x": 90.375, "y": 340.75},
           "position": {"x": 0.25, "y": 0.5}}
    prefix = [] if gesture == "hover" else [down]
    zero = {**end, "client": {"x": viewport["x"], "y": viewport["y"]}, "position": {"x": 0, "y": 0}}

    def project(event):
        events = [*prefix, event]
        return input_hud.state_from_gif_step(
            {"pointer": pointer}, ok=True,
            pointer_record={**pointer, "status": "observed", "events": events})

    for valid in (end, zero):
        assert input_hud.pointer_event(gesture, [*prefix, valid]) is valid
        assert project(valid)["hit_test"]["status"] == "hit"

    # Matching malformed plan/receipt identities must not self-certify a hit.
    for invalid_pointer in (
        None, [], {"selector": "#save"}, {"selector": "#save", "action": ""},
        {"action": gesture},
        *({**pointer, "selector": value} for value in (None, "", " ", 1, True, ["#save"], {})),
    ):
        record = {**(invalid_pointer if isinstance(invalid_pointer, dict) else {}),
                  "status": "observed", "events": [*prefix, end]}
        state = input_hud.state_from_gif_step(
            {"pointer": invalid_pointer}, ok=True, pointer_record=record)
        assert state["hit_test"]["status"] is None
        assert state["toast"]["status"] == "pending"
        assert state["mouse"]["cursor"] == "unknown" and not state["touch"]["active"]

    invalid = [{k: v for k, v in end.items() if k != "viewport"}]
    invalid += [{**end, "viewport": v} for v in (
        None, {}, [], {**viewport, "x": True}, {**viewport, "width": 0},
        {**viewport, "height": -1}, {**viewport, "width": 10**400}, {**viewport, "x": 11.25},
    )]
    invalid += [
        {**end, "position": {"x": 0.5, "y": 0.5}},
        {**end, "client": {"x": 90.375, "y": 341.75}},
        {**zero, "client": {"x": viewport["x"] - 1e-10, "y": viewport["y"]}},
    ]
    for altered in invalid:
        assert input_hud.pointer_event(gesture, [*prefix, altered]) is None
        state = project(altered)
        assert state["hit_test"]["status"] is None
        assert state["toast"]["status"] == "pending"
        assert state["mouse"]["cursor"] == "unknown" and not state["touch"]["active"]


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_native_drag_is_not_passive_hover(browser_name):
    from playwright.sync_api import sync_playwright
    from btklib.evidence_gif import observe_pointer

    pointer = {"selector": "#save", "action": "hover", "preset": "auto"}
    with sync_playwright() as pw, getattr(pw, browser_name).launch() as browser:
        page = browser.new_page(viewport={"width": 320, "height": 640})
        page.set_content('<button id="save" style="margin:80px;cursor:help">Save</button>')
        page.mouse.move(5, 5)
        page.mouse.down()
        try:
            _, marker, record = observe_pointer(page, pointer)
            assert any(e["event"] == "pointermove" and e["buttons"] == 1
                       for e in record["events"])
            assert marker is None and record["status"] == "not_observed"
        finally:
            page.mouse.up()
        page.mouse.move(5, 5)
        _, marker, record = observe_pointer(page, pointer)
        assert record["status"] == "observed"
        assert marker["label"] == "hover: help"


@pytest.mark.browser
def test_observed_hud_follows_focus_and_clears_after_blur():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(viewport={"width": 320, "height": 640}, color_scheme="dark", reduced_motion="reduce")
        page.set_content('<button>Next</button><input value="private-value">')
        state = input_hud.state_from_gif_step({"press": "Tab"})
        for expected in ("button", "input", "none"):
            if expected == "none":
                page.locator("input").blur()
            else:
                page.keyboard.press("Tab")
            input_hud.mount_observed_hud(page, state)
            text = page.locator("[data-btk-hud-host]").text_content()
            assert f"Focus: {expected} " in text
            assert "320x640 · dark · reduced" in text and "ONLINE" not in text
            assert "private-value" not in text
        assert state["focus"]["selector"] is None


@pytest.mark.parametrize("label", [
    "日本語🧪 & < >",
    '</script><span id=hud-inert-marker>marker</span>',
    '</ScRiPt><span id=hud-inert-marker>marker</span>',
    "<!--<script>literal",
    r"\u003c literal",
])
def test_standalone_hud_json_remains_inert_and_round_trips(label):
    state = input_hud.validate_state({"toast": {"status": "ok", "label": label}})
    doc = input_hud.render_hud_html(state)
    payload = doc.split('<script type="application/json" id="btk-hud-state">', 1)[1].split("</script>", 1)[0]
    assert "<" not in payload
    assert json.loads(payload) == state
    assert doc.count("</script>") == 1
    assert "<span id=hud-inert-marker>" not in doc


def test_mouse_displacement_requires_two_observations_in_one_viewport():
    pointer = {"selector": "#save", "action": "hover"}
    move = {"event": "pointermove", "input": "mouse", "target": "button", "buttons": 0,
            "position": {"x": 0.1, "y": 0.2}, "client": {"x": 32, "y": 64},
            "viewport": {"x": 0, "y": 0, "width": 320, "height": 320}, "cursor": "help"}
    first = {**pointer, "events": [move], "status": "observed"}
    end = {**move, "position": {"x": 0.8, "y": 0.5}, "client": {"x": 256, "y": 160}}
    last = {**first, "events": [end]}

    def project(previous, current=last):
        return input_hud.state_from_gif_step({"pointer": pointer}, ok=True, pointer_record=current,
                                             previous_pointer=previous)

    state = project(first)
    assert state["mouse"]["move_from"] == [0.1, 0.2]
    assert not state["mouse"]["dragging"] and state["mouse"]["drag_from"] is None
    assert '<line x1="572.0" y1="93.2" x2="712.0" y2="140.0" stroke="#80deea"' in input_hud.render_hud_svg(state)
    click = {**first, "action": "click", "events": [{**move, "event": "pointerdown", "buttons": 1},
                                                     {**move, "event": "click"}]}
    assert project(click)["mouse"]["move_from"] == [0.1, 0.2]
    # A damaged prior receipt must not crash the current valid observation
    # or invent a movement origin. A different valid target remains allowed.
    assert project({**first, "selector": "#other"})["mouse"]["move_from"] == [0.1, 0.2]
    for previous in (None, last, {**first, "status": "document_changed"}, {**first, "action": "tap"},
                     {**first, "events": [{**move, "buttons": 1}]},
                     {**first, "events": [{**move, "viewport": {"width": 640}}]},
                     [first], "damaged", 1, True, {k: v for k, v in first.items() if k != "selector"},
                     *({**first, "selector": value} for value in (None, "", " ", 1, []))):
        state = project(previous)
        assert state["mouse"]["move_from"] is None
        assert state["hit_test"]["status"] == "hit"
        assert state["toast"]["status"] == "ok"
        assert state["mouse"]["cursor"] == "help"
    assert project(first, {**last, "status": "not_observed"})["mouse"]["move_from"] is None
    with pytest.raises(ValueError, match="move_from"):
        input_hud.validate_state({"mouse": {"move_from": [0, float("nan")]}})
