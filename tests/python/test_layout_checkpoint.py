"""Continuous layout measurements: input contracts and real browser observations."""

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("checkpoint_adapter", ROOT / "btklib/platform_adapter.py")
pa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pa)

BOX = {"selector": "#a", "x": 80, "y": 32, "width": 96, "height": 48}
PAGE = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{margin:0}button{position:fixed;left:80px;top:32px;width:96px;height:48px;padding:0;border:0}
button span{position:absolute;inset:0;display:grid;place-items:center}
#b{left:224px}
</style><button id=a><span id=label>A</span></button><button id=b>B</button>"""


@pytest.mark.parametrize("selectors", [[], None, "#a", [""], [" "], [42], ["#a", "#a"]])
def test_checkpoint_rejects_invalid_selectors_before_using_browser(selectors):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), selectors)


@pytest.mark.parametrize("duration", [0, -1, 60001, True, 1.5, "250"])
def test_checkpoint_rejects_invalid_duration_before_using_browser(duration):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), ["#a"], duration_ms=duration)


@pytest.mark.parametrize("targets", ["#a", ["#missing"], ["#a", "#a"], [42], [""]])
def test_checkpoint_targets_must_be_distinct_declared_selectors(targets):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), ["#a"], targets=targets)


@pytest.mark.parametrize("reference", [
    [],
    {"#a": BOX},
    [{**BOX, "selector": "#different"}],
    [{"selector": "#a", "x": 80, "y": 32, "height": 48}],
    [{**BOX, "x": float("nan")}],
    [{**BOX, "width": float("inf")}],
    [{**BOX, "height": "48"}],
])
def test_checkpoint_rejects_unusable_reference_geometry(reference):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), ["#a"], reference=reference)


def test_checkpoint_reference_must_cover_all_selected_elements():
    with pytest.raises(ValueError, match="include every selected element"):
        pa.layout_checkpoint(object(), ["#a", "#b"], reference=[BOX])


@pytest.fixture(scope="module", params=("chromium", "firefox", "webkit"))
def browser_name(request):
    return request.param


@pytest.fixture(scope="module")
def checkpoint_browser(browser_name):
    from playwright.sync_api import sync_playwright

    spec = importlib.util.spec_from_file_location("checkpoint_browser_finder", ROOT / "btk.py")
    finder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(finder)
    with sync_playwright() as pw:
        engine = getattr(pw, browser_name)
        found = finder.find_browser(browser_name, engine.executable_path)
        browser = engine.launch(**({"executable_path": found["path"]} if found["path"] else {}))
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def checkpoint_page(checkpoint_browser):
    page = checkpoint_browser.new_page(viewport={"width": 400, "height": 320})
    page.set_content(PAGE)
    try:
        yield page
    finally:
        page.close()


@pytest.mark.browser
def test_descendants_are_valid_hits_and_completed_window_is_recorded(checkpoint_page):
    page = checkpoint_page
    assert page.evaluate("document.elementFromPoint(128,56).id") == "label"
    result = pa.layout_checkpoint(page, ["#a", "#b"], duration_ms=48)
    assert result["ok"] and result["complete"] and not result["events"]
    assert result["selectors"] == result["targets"] == ["#a", "#b"]
    assert result["frames"] >= 1 and result["duration_ms"] == 48
    assert 0 <= result["sampled_ms"] <= result["elapsed_ms"]
    assert result["max_frame_gap_ms"] >= 0
    if result["frames"] > 1:
        assert result["sampled_ms"] > 0 and result["max_frame_gap_ms"] > 0
    assert result["boxes"][0] == BOX


@pytest.mark.browser
def test_six_points_find_side_blocker_while_legacy_center_stays_clear(checkpoint_page):
    page = checkpoint_page
    page.evaluate("""() => {
      Object.assign(document.querySelector('#a').style,
        {left: '80.25px', top: '32.5px', width: '95.5px', height: '47.5px'});
      const hit = document.elementFromPoint.bind(document);
      document.elementFromPoint = (x, y) => {
        if (!Number.isInteger(x) || !Number.isInteger(y)) throw Error('fractional hit coordinates');
        return hit(x, y);
      };
      const cover = Object.assign(document.createElement('div'), {id: 'cover'});
      cover.style.cssText = 'position:fixed;left:80px;top:32px;width:20px;height:48px;background:red';
      document.body.append(cover);
    }""")
    config = {"elements": ["#a"], "click": {"target": "#a"}}
    assert pa.layout(page, config)["ok"]
    result = pa.layout_checkpoint(page, ["#a"], duration_ms=32)
    assert result["complete"] and result["failed"] == ["occluded:#a"]
    event, = result["events"]
    blocked = event["occlusions"][0]["blocked"]
    assert [(p["x"], p["y"]) for p in blocked] == [(94, 44), (94, 68)]
    assert all(p["blocker"] == "#cover" for p in blocked)
    assert all(p["blocker_box"] == {"x": 80, "y": 32, "width": 20, "height": 48} for p in blocked)
    page.locator("#cover").evaluate("e => e.remove()")
    assert all(p["blocker_box"]["width"] == 20 for p in blocked)  # Historical geometry survives removal.
    assert event["affected_frames"] == result["frames"]
    assert event["frame"] == 1 and event["last_frame"] == result["frames"]
    assert 0 <= event["elapsed_ms"] <= event["last_elapsed_ms"] <= result["elapsed_ms"]


@pytest.mark.browser
def test_legacy_adapter_keeps_its_center_point_check(checkpoint_page):
    page = checkpoint_page
    page.evaluate("""() => {
      const cover = Object.assign(document.createElement('div'), {id: 'center-cover'});
      cover.style.cssText = 'position:fixed;left:124px;top:52px;width:8px;height:8px;background:red';
      document.body.append(cover);
    }""")
    assert "occluded:#a" in pa.layout(page, {"elements": ["#a"], "click": {"target": "#a"}})["failed"]


@pytest.mark.browser
def test_missing_and_ambiguous_selectors_report_counts(checkpoint_page):
    result = pa.layout_checkpoint(checkpoint_page, ["#missing", "button"], duration_ms=32)
    assert not result["ok"] and result["complete"]
    assert set(result["failed"]) == {"missing_or_ambiguous:#missing", "missing_or_ambiguous:button"}
    assert result["unmatched"] == [{"selector": "#missing", "count": 0}, {"selector": "button", "count": 2}]


@pytest.mark.browser
def test_explicit_targets_allow_noninteractive_geometry_and_flutter_forwarding(checkpoint_page):
    page = checkpoint_page
    page.locator("#a").evaluate("e => e.style.pointerEvents = 'none'")
    assert "occluded:#a" in pa.layout_checkpoint(page, ["#a", "#b"], duration_ms=16)["failed"]
    chosen = pa.layout_checkpoint(page, ["#a", "#b"], targets=["#b"], duration_ms=16)
    assert chosen["ok"] and chosen["targets"] == ["#b"] and len(chosen["boxes"]) == 2
    assert pa.layout_checkpoint(page, ["#a"], targets=[], duration_ms=16)["ok"]
    assert pa.layout_checkpoint(page, ["#a"], flutter_semantics=True, duration_ms=16)["ok"]


@pytest.mark.browser
@pytest.mark.parametrize(("style", "reason"), [
    ("visibility:hidden", "invisible:#a"),
    ("left:-8px", "outside:#a"),
])
def test_geometry_only_checkpoint_still_checks_visibility_and_viewport(checkpoint_page, style, reason):
    checkpoint_page.locator("#a").evaluate("(e, style) => e.style.cssText = style", style)
    result = pa.layout_checkpoint(checkpoint_page, ["#a"], targets=[], duration_ms=16)
    assert not result["ok"] and reason in result["failed"]


@pytest.mark.browser
@pytest.mark.parametrize("width", [20, 270, 320])
def test_scaled_svg_text_uses_client_bounds_not_css_scroll_dimensions(checkpoint_page, width):
    page = checkpoint_page
    page.set_content(f'''<style>body{{margin:0}}</style>
      <svg viewBox="0 0 20 8" width="{width}" height="{width * .4}">
        <text id="label" x="1.88" y=".5" font-size=".45"
              text-anchor="end" dominant-baseline="central">Row 1</text>
      </svg>''')
    result = pa.layout_checkpoint(page, ["#label"], targets=[], duration_ms=16)
    assert result["complete"] and result["ok"], result["failed"]
    box, = result["final_boxes"]
    assert box["width"] > 0 and box["height"] > 0
    actual = page.locator("#label").bounding_box()
    assert {k: box[k] for k in ("x", "y", "width", "height")} == pytest.approx(actual, abs=1e-5)
    page.locator("#label").evaluate("e => e.style.visibility = 'hidden'")
    hidden = pa.layout_checkpoint(page, ["#label"], targets=[], duration_ms=16)
    assert hidden["failed"] == ["invisible:#label"]


@pytest.mark.browser
def test_geometry_only_checkpoint_still_detects_html_text_clipping(checkpoint_page):
    page = checkpoint_page
    page.set_content('''<div id="label" style="width:300px;white-space:nowrap;overflow:hidden">
      Text that needs more than twenty pixels</div>''')
    assert pa.layout_checkpoint(page, ["#label"], targets=[], duration_ms=16)["ok"]
    page.locator("#label").evaluate("e => e.style.width = '20px'")
    clipped = pa.layout_checkpoint(page, ["#label"], targets=[], duration_ms=16)
    assert clipped["complete"] and clipped["failed"] == ["clipped:#label"]


@pytest.mark.browser
@pytest.mark.parametrize("transparent", ["#a", "body"])
def test_zero_opacity_on_target_or_ancestor_fails_except_flutter_semantics(checkpoint_page, transparent):
    page = checkpoint_page
    page.locator(transparent).evaluate("e => e.style.opacity = '0'")
    assert page.evaluate("document.elementFromPoint(128,56).id") == "label"
    config = {"elements": ["#a"], "click": {"target": "#a"}}
    assert pa.layout(page, config)["failed"] == ["invisible:#a"]
    result = pa.layout_checkpoint(page, ["#a"], targets=[], duration_ms=16)
    assert not result["ok"] and result["failed"] == ["invisible:#a"]
    assert pa.layout(page, {**config, "flutter_semantics": True})["ok"]
    assert pa.layout_checkpoint(page, ["#a"], flutter_semantics=True, duration_ms=16)["ok"]


@pytest.mark.browser
def test_recovered_100ms_ancestor_transparency_remains_a_failure(checkpoint_page):
    page = checkpoint_page
    page.evaluate("""() => {
      const request = window.requestAnimationFrame.bind(window);
      let frame = 0;
      window.fade = {started: null, ended: null};
      window.requestAnimationFrame = callback => request(now => {
        if (++frame === 3) {
          document.body.style.opacity = '0';
          window.fade.started = performance.now();
          setTimeout(() => {
            document.body.style.removeProperty('opacity');
            window.fade.ended = performance.now();
          }, 100);
        }
        callback(now);
      });
    }""")
    result = pa.layout_checkpoint(page, ["#a"], duration_ms=300)
    assert result["complete"] and not result["ok"] and result["failed"] == ["invisible:#a"]
    assert result["boxes"] == result["final_boxes"] == [BOX]
    event, = result["events"]
    assert 1 < event["frame"] <= event["last_frame"] < result["frames"]
    assert event["affected_frames"] >= 1 and event["boxes"] == [BOX]
    assert 0 <= event["elapsed_ms"] <= event["last_elapsed_ms"] < result["elapsed_ms"]
    fade = page.evaluate("window.fade")
    assert fade["ended"] is not None and fade["ended"] - fade["started"] >= 90
    assert pa.layout_checkpoint(page, ["#a"], duration_ms=16)["ok"]


@pytest.mark.browser
def test_offscreen_hits_record_absent_blocker_geometry(checkpoint_page):
    checkpoint_page.locator("#a").evaluate("e => e.style.left = '-120px'")
    result = pa.layout_checkpoint(checkpoint_page, ["#a"], duration_ms=16)
    assert set(result["failed"]) == {"outside:#a", "occluded:#a"}
    occlusion, = result["occlusions"]
    assert len(occlusion["blocked"]) == 6
    assert all(point["blocker"] is None and point["blocker_box"] is None for point in occlusion["blocked"])


@pytest.mark.browser
def test_reference_geometry_retains_one_pixel_tolerance(checkpoint_page):
    page = checkpoint_page
    # A full checkpoint can be reused when inspecting only a subset of its selectors.
    baseline = pa.layout_checkpoint(page, ["#a", "#b"], duration_ms=16)["boxes"]
    page.locator("#a").evaluate("e => e.style.left = '81px'")
    assert pa.layout_checkpoint(page, ["#a"], reference=baseline, duration_ms=16)["ok"]
    page.locator("#a").evaluate("e => e.style.left = '82px'")
    shifted = pa.layout_checkpoint(page, ["#a"], reference=baseline, duration_ms=16)
    assert shifted["failed"] == ["shift:#a"]
    shift, = shifted["shifts"]
    assert shift["expected"] == baseline[0]
    assert shift["actual"] == {**baseline[0], "x": 82}


@pytest.mark.browser
@pytest.mark.parametrize("first_frame", [False, True])
def test_stalled_animation_frames_finish_as_incomplete_and_cancel_pending_work(checkpoint_page, first_frame):
    page = checkpoint_page
    page.locator("#a").evaluate("e => e.style.visibility = 'hidden'")
    page.evaluate("""first => {
      let calls = 0;
      window.cancelledFrames = [];
      window.requestAnimationFrame = callback => {
        if (first && calls++ === 0) {
          queueMicrotask(() => callback(performance.now()));
          return 424241;
        }
        return 424242;
      };
      window.cancelAnimationFrame = id => window.cancelledFrames.push(id);
    }""", first_frame)
    result = pa.layout_checkpoint(page, ["#a"], targets=[], duration_ms=16)
    assert not result["ok"] and not result["complete"]
    assert "sampling_timeout" in result["failed"]
    assert result["frames"] == int(first_frame)
    assert result["sampled_ms"] == 0
    assert result["max_frame_gap_ms"] >= 1000
    assert 424242 in page.evaluate("window.cancelledFrames")
    if first_frame:
        assert "invisible:#a" in result["failed"]
