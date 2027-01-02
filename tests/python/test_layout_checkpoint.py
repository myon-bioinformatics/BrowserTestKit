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


@pytest.mark.parametrize("base", ["div", "#abc", "#日本語", "#α"])
def test_checkpoint_rejects_ambiguous_overlap_labels_before_sampling(base):
    # Both pairs concatenate to base + ":hover:focus"; all four are
    # syntactically valid CSS selectors, not duplicate selector strings.
    selectors = [base, "hover:focus", base + ":hover", "focus"]
    with pytest.raises(ValueError, match="ambiguous overlap reason"):
        pa.layout_checkpoint(object(), selectors, targets=[])
    with pytest.raises(ValueError, match="ambiguous overlap reason"):
        pa.layout_options({"selectors": selectors, "targets": []})
    # Preserve colon-bearing identifiers and pseudo-classes when the
    # ordered pair labels are distinct. No browser call is necessary.
    for names in (selectors[:-1], list(reversed(selectors)),
                  [base + ":hover", "#other:focus", "#third"]):
        assert pa.layout_options(names)["selectors"] == names


@pytest.mark.parametrize("duration", [0, -1, 60001, True, 1.5, "250"])
def test_checkpoint_rejects_invalid_duration_before_using_browser(duration):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), ["#a"], duration_ms=duration)


@pytest.mark.parametrize("targets", ["#a", ["#missing"], ["#a", "#a"], [42], [""]])
def test_checkpoint_targets_must_be_distinct_declared_selectors(targets):
    with pytest.raises(ValueError):
        pa.layout_checkpoint(object(), ["#a"], targets=targets)


@pytest.mark.parametrize("regions", [
    [], {"#missing": [0, 0, 1, 1]}, {"#a": [0, 0, 1]}, {"#a": [0, 0, 0, 1]},
    {"#a": [0, .6, 1, .5]}, {"#a": [-.1, 0, 1, 1]},
    {"#a": [0, 0, True, 1]}, {"#a": [0, 0, float("nan"), 1]},
    {"#a": [0, 0, float("inf"), 1]}, {"#a": "invalid"},
])
def test_checkpoint_rejects_invalid_hit_regions(regions):
    with pytest.raises(ValueError, match="hit_regions"):
        pa.layout_checkpoint(object(), ["#a"], hit_regions=regions)


def test_checkpoint_requires_painted_hit_target_for_declared_region():
    regions = {"#a": [0, .6, 1, .4]}
    for options in ({"targets": []}, {"flutter_semantics": True}):
        with pytest.raises(ValueError, match="hit_regions"):
            pa.layout_checkpoint(object(), ["#a"], hit_regions=regions, **options)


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


@pytest.mark.parametrize("selectors", ["", None, " "])
def test_view_audit_rejects_invalid_view_selector(selectors):
    with pytest.raises(ValueError, match="view_selector"):
        pa.view_audit_checkpoint(object(), selectors, "a")


@pytest.mark.parametrize("options", [
    {"ready_attribute": ""}, {"ready_attribute": "two words"}, {"ready_attribute": 2},
    {"scroll_selectors": "#a"}, {"scroll_selectors": ["#a", "#a"]}, {"scroll_selectors": [""]},
])
def test_view_audit_rejects_bad_configuration(options):
    with pytest.raises(ValueError):
        pa.view_audit_checkpoint(object(), ".view", "a", **options)


@pytest.mark.browser
def test_view_audit_scopes_observations_and_distinguishes_route_readiness(checkpoint_page):
    page = checkpoint_page
    page.set_content(r"""<style>
        .inner {width:80px;white-space:nowrap}.wide{display:inline-block;width:160px}
        .scroller{overflow:auto}.clipped{overflow:hidden}
        img{width:16px;height:16px}
        </style>
        <section class="view" id="a" data-ran>
          <h1>title</h1><h2>repeat</h2><h2>repeat</h2>
          <img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7">
          <img src="data:image/png;base64,bad"><img><img hidden src="data:image/png;base64,bad">
          <p>raw \(x\)</p><p>raw `markup`</p>
          <pre>example \(x\) `literal`</pre><math><mi>x</mi></math>
          <div id="scroll" class="inner scroller"><span class="wide">scroll</span></div>
          <div id="clip" class="inner clipped"><span class="wide">clip</span></div>
          <div class="inner" hidden><span class="wide">hidden</span></div>
        </section>
        <section class="view" id="b" hidden><h1>repeat</h1><img src="data:image/png;base64,bad"></section>""")
    cfg = {"ready_attribute": "data-ran", "scroll_selectors": [".inner"]}
    observed = pa.view_audit_checkpoint(page, ".view", "a", **cfg)
    assert observed["ok"] and observed["ready"] and observed["observed"]
    assert observed["active_ids"] == ["a"] and observed["matched"] == 1
    assert observed["images"] == {"loaded": 1, "pending": 0, "broken": 1, "empty": 1, "hidden": 1}
    assert observed["headings"] == {"count": 3, "h1": 1, "duplicate_titles": 1}
    assert observed["markup"] == {"math_candidates": 1, "backtick_candidates": 1}
    assert [box["kind"] for box in observed["scrollboxes"][0]["boxes"]] == ["local_scroll", "clipped"]
    assert observed["scrollboxes"][0]["hidden"] == 1 and not observed["horizontal_overflow"]
    assert "repeat" not in str(observed) and "data:image" not in str(observed)

    wrong = pa.view_audit_checkpoint(page, ".view", "b", **cfg)
    assert not wrong["ok"] and not wrong["observed"] and wrong["images"] is None
    missing = pa.view_audit_checkpoint(page, ".view", "missing", **cfg)
    assert not missing["ok"] and missing["matched"] == 0
    page.evaluate("document.getElementById('b').hidden=false")
    stale = pa.view_audit_checkpoint(page, ".view", "b", **cfg)
    assert not stale["ok"] and stale["active_ids"] == ["a", "b"] and not stale["ready"]
    page.evaluate("document.getElementById('a').hidden=true")
    waiting = pa.view_audit_checkpoint(page, ".view", "b", **cfg)
    assert not waiting["ok"] and waiting["active_ids"] == ["b"] and not waiting["ready"]
    page.evaluate("document.getElementById('b').setAttribute('data-ran','')")
    ready = pa.view_audit_checkpoint(page, ".view", "b", **cfg)
    assert ready["ok"] and ready["images"]["broken"] == 1


@pytest.mark.browser
def test_descendants_are_valid_hits_and_completed_window_is_recorded(checkpoint_page):
    page = checkpoint_page
    assert page.evaluate("document.elementFromPoint(128,56).id") == "label"
    plan = pa.layout_options({"selectors": ["#a", "#b"], "duration_ms": 48})
    result = pa.layout_checkpoint(page, **plan)
    assert result["ok"] and result["complete"] and not result["events"]
    assert pa.evaluate_layout_checkpoint(result, expected_layout=plan)["ok"]
    # A structurally valid geometry-only receipt is not evidence of the
    # independently requested hit tests. Reuse the same browser observation.
    with pytest.raises(ValueError, match="differ from expected_layout"):
        pa.evaluate_layout_checkpoint({**result, "targets": []}, expected_layout=plan)
    assert result["selectors"] == result["targets"] == ["#a", "#b"]
    assert result["frames"] >= 1 and result["duration_ms"] == 48
    assert 0 <= result["sampled_ms"] <= result["elapsed_ms"]
    assert result["max_frame_gap_ms"] >= 0
    if result["frames"] > 1:
        assert result["sampled_ms"] > 0 and result["max_frame_gap_ms"] > 0
    assert result["boxes"][0] == BOX
    assert pa.evaluate_layout_checkpoint(result)["ok"]
    # A real native receipt must retain the target declaration even without
    # a custom hit region; evaluate the same observation without recapture.
    for altered in ({key: value for key, value in result.items() if key != "targets"},
                    {**result, "targets": ["#undeclared"]}):
        with pytest.raises(ValueError, match="targets"):
            pa.evaluate_layout_checkpoint(altered)
    for field in ("duration_ms", "elapsed_ms", "sampled_ms", "first_frame_ms", "max_frame_gap_ms"):
        altered = {key: value for key, value in result.items() if key != field}
        with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
            pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
        pa.evaluate_layout_checkpoint({**result, "sampled_ms": 0}, allow_overlap=True)
    assert pa.evaluate_layout_checkpoint(result)["ok"]
    for field in ("occlusions", "shifts", "unmatched"):
        altered = {key: value for key, value in result.items() if key != field}
        with pytest.raises(ValueError, match=f"inconsistent layout checkpoint {field} evidence"):
            pa.evaluate_layout_checkpoint(altered)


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
    assert not result["ok"] and result["complete"], result
    assert set(result["failed"]) == {"missing_or_ambiguous:#missing", "missing_or_ambiguous:button"}
    assert result["unmatched"] == [{"selector": "#missing", "count": 0}, {"selector": "button", "count": 2}]


@pytest.mark.browser
def test_late_active_frames_get_the_full_observation_window(checkpoint_page):
    # Drive the actual sampler with a deterministic clock/queue while retaining
    # the browser DOM. No delays or global timer changes are needed. The old
    # invocation deadline (1032ms) interrupts the last legitimate frame at 1036.
    result = checkpoint_page.evaluate("""source => {
      let now=0, next=0, cursor=0;
      const times=[990,1006,1020,1036], queue=new Map();
      const performance={now:()=>now};
      const setTimeout=(fn,ms)=>{const id=++next;queue.set(id,{fn,at:now+ms});return id;};
      const clearTimeout=id=>queue.delete(id);
      const requestAnimationFrame=fn=>{
        const id=++next;
        if (cursor<times.length) queue.set(id,{fn,at:times[cursor++]});
        return id;
      };
      const cancelAnimationFrame=id=>queue.delete(id);
      const sampler=eval(source);
      const pending=sampler({elements:['#missing','button'],targets:['#missing','button'],
        duration_ms:32,reference:null,flutter_semantics:false,six_points:true});
      while(queue.size){
        const [id,task]=[...queue].sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0];
        queue.delete(id);now=task.at;task.fn(now);
      }
      return pending;
    }""", pa.FRAME_LAYOUT_JS)
    assert not result["ok"] and result["complete"], result
    assert result["frames"] == 4 and result["sampled_ms"] == 46, result
    assert result["first_frame_ms"] == 990 and result["max_frame_gap_ms"] == 990, result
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
    flutter = pa.layout_checkpoint(page, ["#a"], flutter_semantics=True, duration_ms=16)
    assert flutter["ok"]
    plan = {"selectors": ["#a"], "duration_ms": 16}
    assert pa.evaluate_layout_checkpoint(flutter, expected_layout={**plan, "flutter_semantics": True})["ok"]
    with pytest.raises(ValueError, match="differ from expected_layout"):
        pa.evaluate_layout_checkpoint(flutter, expected_layout=plan)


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
      const recover = () => {
        const at = performance.now();
        if (window.fade.started !== null && window.fade.ended === null && at - window.fade.started >= 100) {
          document.body.style.removeProperty('opacity');
          window.fade.ended = at;
        }
      };
      window.requestAnimationFrame = callback => request(now => {
        // The first sample is the visible baseline. Start the blackout just before the second sample.
        if (++frame === 2) {
          document.body.style.opacity = '0';
          window.fade.started = performance.now();
          setTimeout(recover, 100);
        } else {
          // Under runner contention a due timer may not run before the next paint. Recover in that frame too,
          // but never before the same clock has observed 100ms of real opacity loss.
          recover();
        }
        callback(now);
      });
    }""")
    # Leave room for a recovered frame even when the runner's early frame delivery is delayed.
    # The blackout remains 100ms; no sampler threshold or failure condition is relaxed.
    result = pa.layout_checkpoint(page, ["#a"], duration_ms=500)
    assert result["complete"] and not result["ok"] and result["failed"] == ["invisible:#a"]
    assert result["boxes"] == result["final_boxes"] == [BOX]
    event, = result["events"]
    assert 2 == event["frame"] <= event["last_frame"] < result["frames"]
    assert event["affected_frames"] >= 1 and event["boxes"] == [BOX]
    assert 0 <= event["elapsed_ms"] <= event["last_elapsed_ms"] < result["elapsed_ms"]
    fade = page.evaluate("window.fade")
    assert fade["ended"] is not None and fade["ended"] - fade["started"] >= 100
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
    receipt = pa.layout_checkpoint(page, ["#a"], reference=baseline, duration_ms=16)
    assert receipt["ok"]
    plan = {"selectors": ["#a"], "duration_ms": 16, "reference": baseline}
    assert pa.evaluate_layout_checkpoint(receipt, expected_layout=plan)["ok"]
    assert pa.evaluate_layout_checkpoint(receipt, expected_layout={**plan, "reference": baseline[::-1]})["ok"]
    for key in ("boxes", "final_boxes"):
        altered = {**receipt, key: [{**receipt[key][0], "x": 82}]}
        for allow in (False, True):
            with pytest.raises(ValueError, match="unreported reference shift"):
                pa.evaluate_layout_checkpoint(altered, expected_layout=plan, allow_overlap=allow)
    for reference in (None, [{**baseline[0], "x": 81}, *baseline[1:]]):
        with pytest.raises(ValueError, match="differ from expected_layout"):
            pa.evaluate_layout_checkpoint(receipt, expected_layout={**plan, "reference": reference})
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


@pytest.mark.browser
@pytest.mark.parametrize("first_frame", [False, True])
def test_watchdog_waits_for_monotonic_deadline_after_early_timer(checkpoint_page, first_frame):
    # A browser's reported clock can lag the native timer by one millisecond.
    # Simulate the discrepancy deterministically, without changing the sample window.
    page = checkpoint_page
    page.locator("#a").evaluate("e => e.style.visibility = 'hidden'")
    page.evaluate("""first => {
      let clock = 0, calls = 0;
      const schedule = window.setTimeout.bind(window);
      Object.defineProperty(performance, 'now', {configurable:true, value:() => clock});
      window.watchdogDelays = [];
      window.cancelledFrames = [];
      window.setTimeout = (callback, delay) => {
        window.watchdogDelays.push(delay);
        return schedule(() => { clock += delay >= 1000 ? delay - 1 : delay; callback(); }, 0);
      };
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
    deadline = 1000 + 16 * int(first_frame)
    assert not result["ok"] and not result["complete"]
    assert "sampling_timeout" in result["failed"]
    assert result["frames"] == int(first_frame) and result["sampled_ms"] == 0
    assert result["elapsed_ms"] == result["max_frame_gap_ms"] == deadline
    assert page.evaluate("window.watchdogDelays") == ([1000, 1016, 1] if first_frame else [1000, 1])
    assert 424242 in page.evaluate("window.cancelledFrames")
    if first_frame:
        assert "invisible:#a" in result["failed"]


@pytest.mark.browser
def test_scaled_svg_text_uses_viewport_geometry_not_css_scroll_boxes(checkpoint_page):
    page = checkpoint_page
    page.set_content("""<!doctype html><style>body{margin:0}</style>
        <svg width="280" height="112" viewBox="0 0 20 8" style="overflow:hidden">
          <text id="row" x="1.88" y="0.5" font-size=".45"
                text-anchor="end" dominant-baseline="central">条件 1</text>
          <rect id="cell" x="2.08" y=".08" width="1.84" height=".84"/>
        </svg>""")
    page.evaluate("() => document.fonts.ready")
    result = pa.layout_checkpoint(page, ["#row", "#cell"], targets=[], duration_ms=48)
    assert result["complete"] and result["ok"], result
    # Still within the browser viewport but beyond the SVG's clipping edge.
    page.locator("#row").evaluate("e => {e.setAttribute('text-anchor','start'); e.setAttribute('x','19.9')}")
    result = pa.layout_checkpoint(page, ["#row", "#cell"], targets=[], duration_ms=48)
    assert result["complete"] and result["failed"] == ["clipped:#row"], result
    # Overflow-visible SVG may intentionally draw beyond its canvas.
    page.locator("svg").evaluate("e => e.style.overflow='visible'")
    result = pa.layout_checkpoint(page, ["#row", "#cell"], targets=[], duration_ms=48)
    assert result["complete"] and result["ok"], result
    page.locator("#row").evaluate("e => e.setAttribute('x','2.08')")
    result = pa.layout_checkpoint(page, ["#row", "#cell"], targets=[], duration_ms=48)
    assert result["complete"] and "overlap:#row:#cell" in result["failed"], result


@pytest.mark.browser
def test_overlap_policy_reuses_real_receipt_without_waiving_clipping(checkpoint_page):
    from copy import deepcopy

    page = checkpoint_page
    page.set_content("""<!doctype html><style>body{margin:0}</style>
        <svg width="280" height="112" style="overflow:hidden">
          <text id="a" x="24" y="40" font-size="16">ABC123</text>
          <text id="b" x="24" y="40" font-size="16">関係ABC</text>
        </svg>""")
    receipt = pa.layout_checkpoint(page, ["#a", "#b"], targets=[], duration_ms=48)
    assert receipt["complete"] and receipt["failed"] == ["overlap:#a:#b"], receipt
    original = deepcopy(receipt)
    strict = pa.evaluate_layout_checkpoint(receipt)
    allowed = pa.evaluate_layout_checkpoint(receipt, allow_overlap=True)
    assert not strict["ok"] and strict["failed"] == receipt["failed"]
    assert allowed["ok"] and allowed["accepted"] == receipt["failed"]
    assert not allowed["failed"] and receipt == original
    pair = pa.evaluate_layout_checkpoint(receipt, allow_overlap=[("#b", "#a")])
    assert pair == {**allowed, "allow_overlap": [["#a", "#b"]]}
    assert not pa.evaluate_layout_checkpoint(receipt, allow_overlap=[])["ok"]
    for invalid in (["#a", "#b"], [("#a", "#missing")], [("#a", "#a")],
                    [("#a", "#b"), ("#b", "#a")], [(1, "#b")]):
        with pytest.raises(ValueError, match="allow_overlap"):
            pa.evaluate_layout_checkpoint(receipt, allow_overlap=invalid)
    assert receipt == original
    assert receipt["overlaps"] and not receipt["ok"]

    # Mutate only copies of the native receipt; no additional browser sampling.
    for key in ("boxes", "final_boxes"):
        for changes in ({"width": 0}, {"height": -1}, {"x": float("nan")},
                        {"y": float("inf")}, {"width": True}):
            altered = {**receipt, key: [{**receipt[key][0], **changes}, *receipt[key][1:]]}
            with pytest.raises(ValueError, match="finite coordinates and positive dimensions"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    for altered in ({**receipt, "final_boxes": receipt["final_boxes"][:-1]},
                    {**receipt, "overlaps": []},
                    {**receipt, "events": [{**receipt["events"][0], "overlaps": []}]}):
        with pytest.raises(ValueError):
            pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    for changes in ({"width": 0}, {"height": float("nan")}, {"selectors": ["#a", "#a"]},
                    {"selectors": ["#a", "#missing"]},
                    {"x": receipt["overlaps"][0]["x"] + 1000},
                    {"width": receipt["overlaps"][0]["width"] + 10}):
        witness = {**receipt["overlaps"][0], **changes}
        reason = "overlap:" + ":".join(witness["selectors"])
        altered = {**receipt, "overlaps": [witness], "failed": [reason],
                   "events": [{**receipt["events"][0], "reason": reason, "overlaps": [witness]}]}
        assert not pa.evaluate_layout_checkpoint(altered, allow_overlap=True)["ok"]
    for boxes in ([], receipt["events"][0]["boxes"][:-1],
                  receipt["events"][0]["boxes"] + receipt["events"][0]["boxes"][:1]):
        altered = {**receipt, "events": [{**receipt["events"][0], "boxes": boxes}]}
        assert not pa.evaluate_layout_checkpoint(altered, allow_overlap=True)["ok"]
    # A valid overlap intersection cannot hide a shift of both elements.
    event = receipt["events"][0]
    moved = [{**box, "y": box["y"] + 2} for box in event["boxes"]]
    overlap = {**receipt["overlaps"][0], "y": receipt["overlaps"][0]["y"] + 2}
    altered = {**receipt, "overlaps": [overlap],
               "events": [{**event, "boxes": moved, "overlaps": [overlap]}]}
    with pytest.raises(ValueError, match="unreported reference shift"):
        pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    assert receipt == original

    page.locator("svg").evaluate("e => e.setAttribute('width', '40')")
    clipped = pa.layout_checkpoint(page, ["#a", "#b"], targets=[], duration_ms=48)
    result = pa.evaluate_layout_checkpoint(clipped, allow_overlap=True)
    assert clipped["complete"] and not result["ok"], clipped
    assert result["accepted"] == ["overlap:#a:#b"]
    assert {"clipped:#a", "clipped:#b"} <= set(result["failed"])


def test_overlap_policy_checks_intersection_against_same_frame_boxes():
    a = {"selector": "#a", "x": 0, "y": 0, "width": 10, "height": 10}
    b = {"selector": "#b", "x": 5, "y": 2, "width": 10, "height": 10}
    witness = {"selectors": ["#a", "#b"], "x": 5, "y": 2, "width": 5, "height": 8}
    event = {"reason": "overlap:#a:#b", "boxes": [a, b], "overlaps": [witness]}
    receipt = {"selectors": ["#a", "#b"], "complete": True, "ok": False, "frames": 2,
               "boxes": [a, b], "final_boxes": [a, b], "failed": [event["reason"]],
               "events": [event], "overlaps": [witness]}
    assert pa.evaluate_layout_checkpoint(receipt, allow_overlap=True)["ok"]
    assert pa.evaluate_layout_checkpoint(receipt, allow_overlap=[("#a", "#b")])["ok"]
    # Positive but incorrect witness geometry previously satisfied allow_overlap.
    for change in ({"x": 500}, {"width": 4}, {"height": 10}, {"y": -1}):
        invalid = {**witness, **change}
        changed = {**receipt, "overlaps": [invalid],
                   "events": [{**event, "overlaps": [invalid]}]}
        for policy in (True, [("#a", "#b")]):
            verdict = pa.evaluate_layout_checkpoint(changed, allow_overlap=policy)
            assert not verdict["ok"] and not verdict["accepted"]
    for boxes in ([], [a], [a, a, b], [a, {**b, "x": 10}],
                  [a, {**b, "x": 9.5}], [a, {**b, "width": 0}]):
        changed = {**receipt, "events": [{**event, "boxes": boxes}]}
        verdict = pa.evaluate_layout_checkpoint(changed, allow_overlap=True)
        assert not verdict["ok"] and not verdict["accepted"]


def test_waived_event_requires_all_declared_boxes_even_outside_the_allowed_pair():
    a = {"selector": "#a", "x": 0, "y": 0, "width": 10, "height": 10}
    b = {**a, "selector": "#b", "x": 5}
    c = {**a, "selector": "#c", "x": 20}
    boxes = [a, b, c]
    witness = {"selectors": ["#a", "#b"], "x": 5, "y": 0, "width": 5, "height": 10}
    event = {"reason": "overlap:#a:#b", "boxes": boxes, "overlaps": [witness]}
    receipt = {"selectors": ["#a", "#b", "#c"], "frames": 2, "complete": True,
               "ok": False, "boxes": boxes, "final_boxes": boxes,
               "events": [event], "failed": [event["reason"]], "overlaps": [witness]}
    for allow in (True, [("#a", "#b")]):
        assert pa.evaluate_layout_checkpoint(receipt, allow_overlap=allow)["ok"]
        for invalid in ([a, b], [a, b, c, c], [a, b, {**c, "width": 0}],
                        [a, b, {**c, "x": float("nan")}], [a, b, {**c, "selector": "#other"}]):
            altered = {**receipt, "events": [{**event, "boxes": invalid}]}
            with pytest.raises(ValueError, match="complete finite positive boxes in every event"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    assert receipt["events"] == [event] and event["boxes"] == boxes


@pytest.mark.parametrize("field", ["occlusions", "shifts", "unmatched"])
def test_auxiliary_failure_cannot_be_attached_to_waived_overlap(field):
    a = {**BOX, "selector": "#a", "x": 0, "y": 0, "width": 10, "height": 10}
    b = {**a, "selector": "#b", "x": 5}
    boxes = [a, b]
    overlap = {"selectors": ["#a", "#b"], "x": 5, "y": 0, "width": 5, "height": 10}
    auxiliary = {"occlusions": [{"selector": "#a", "box": a, "blocked": [{"x": 6, "y": 5}]}],
                 "shifts": [{"expected": a, "actual": {**a, "x": 2}}],
                 "unmatched": [{"selector": "#a", "count": 0}]}
    event = {"reason": "overlap:#a:#b", "boxes": boxes, "overlaps": [overlap],
             field: auxiliary[field]}
    receipt = {"selectors": ["#a", "#b"], "frames": 2, "complete": True,
               "ok": False, "boxes": boxes, "final_boxes": boxes,
               "failed": [event["reason"]], "events": [event], "overlaps": [overlap],
               field: auxiliary[field]}
    for allow in (False, True, [("#a", "#b")]):
        with pytest.raises(ValueError, match=f"inconsistent layout checkpoint {field} event reason"):
            pa.evaluate_layout_checkpoint(receipt, allow_overlap=allow)


@pytest.mark.parametrize(("reason", "field", "witness"), [
    ("occluded:#a", "occlusions", {"selector": "#a", "box": BOX, "blocked": [
        {"x": 90, "y": 40, "blocker": "#b", "blocker_box": BOX}]}),
    ("shift:#a", "shifts", {"expected": BOX, "actual": {**BOX, "x": 82}}),
    ("missing_or_ambiguous:#a", "unmatched", {"selector": "#a", "count": 0}),
])
def test_auxiliary_evidence_cannot_disappear_from_only_one_receipt_view(reason, field, witness):
    event = {"reason": reason, "boxes": [BOX], "overlaps": [], field: [witness]}
    receipt = {"selectors": ["#a"], "frames": 2, "complete": True, "ok": False,
               "boxes": [BOX], "final_boxes": [BOX], "failed": [reason],
               "events": [event], "overlaps": [], field: [witness]}
    assert not pa.evaluate_layout_checkpoint(receipt)["ok"]
    erased = {**receipt, "ok": True, "events": [], "failed": []}
    for altered in (erased, {**receipt, field: []},
                    {**receipt, "events": [{**event, field: []}]}):
        for allow in (False, True):
            with pytest.raises(ValueError, match=f"inconsistent layout checkpoint {field} evidence"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    assert receipt[field] == [witness] and receipt["events"] == [event]


@pytest.mark.parametrize("marker", ["targets", "hit_regions", "elapsed_ms", "sampled_ms",
                                    "first_frame_ms", "max_frame_gap_ms"])
def test_native_layout_markers_require_all_auxiliary_projections(marker):
    from copy import deepcopy

    value = [] if marker == "targets" else {} if marker == "hit_regions" else 1
    receipt = {"selectors": ["#a"], "frames": 2, "boxes": [BOX], "final_boxes": [BOX],
               "complete": True, "ok": True, "failed": [], "events": [], "overlaps": [],
               "occlusions": [], "shifts": [], "unmatched": [], marker: value}
    # hit_regions validation also requires the native targets declaration.
    if marker == "hit_regions":
        receipt["targets"] = []
    original = deepcopy(receipt)
    with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
        pa.evaluate_layout_checkpoint(receipt)
    for field in ("occlusions", "shifts", "unmatched"):
        altered = {key: item for key, item in receipt.items() if key != field}
        with pytest.raises(ValueError, match=f"inconsistent layout checkpoint {field} evidence"):
            pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    assert receipt == original



def test_native_sampling_window_requires_complete_consistent_timing():
    receipt = {"selectors": ["#a"], "targets": [], "frames": 3,
               "boxes": [BOX], "final_boxes": [BOX], "complete": True,
               "ok": True, "failed": [], "events": [], "overlaps": [],
               "occlusions": [], "shifts": [], "unmatched": [],
               "duration_ms": 32, "elapsed_ms": 42, "sampled_ms": 32,
               "first_frame_ms": 8, "max_frame_gap_ms": 16}
    assert pa.evaluate_layout_checkpoint(receipt)["ok"]
    for field in ("duration_ms", "elapsed_ms", "sampled_ms",
                  "first_frame_ms", "max_frame_gap_ms"):
        altered = {key: value for key, value in receipt.items() if key != field}
        with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
            pa.evaluate_layout_checkpoint(altered, allow_overlap=True)
    for change in ({"sampled_ms": 31}, {"frames": 1}, {"elapsed_ms": 31},
                   {"first_frame_ms": 11}, {"max_frame_gap_ms": 0},
                   {"duration_ms": True}, {"sampled_ms": float("nan")},
                   {"elapsed_ms": float("inf")}, {"first_frame_ms": -1},
                   {"max_frame_gap_ms": 1}, {"max_frame_gap_ms": 33},
                   {"max_frame_gap_ms": 43}, {"first_frame_ms": 10**400},
                   {"frames": 10**400}):
        with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
            pa.evaluate_layout_checkpoint({**receipt, **change}, allow_overlap=True)
    assert pa.evaluate_layout_checkpoint(receipt)["ok"]
    for timing in ({"elapsed_ms": 89, "first_frame_ms": 55, "max_frame_gap_ms": 55},
                   {"elapsed_ms": 112, "max_frame_gap_ms": 72},
                   {"frames": 2, "max_frame_gap_ms": 32}):
        assert pa.evaluate_layout_checkpoint({**receipt, **timing})["ok"]
    with pytest.raises(ValueError, match="inconsistent layout checkpoint sampling window"):
        pa.evaluate_layout_checkpoint({**receipt, "frames": 2, "max_frame_gap_ms": 31})


def test_native_layout_targets_use_the_declared_plan_contract():
    from copy import deepcopy

    for selectors in (["#a", "#b"], ["#実行", "#確認"], ['[data-key="a:b"]', "#β"]):
        a, b = selectors
        boxes = [{**BOX, "selector": a},
                 {**BOX, "selector": b, "x": BOX["x"] + BOX["width"] + 1}]
        receipt = {"selectors": selectors, "targets": [a, b], "frames": 3,
                   "boxes": boxes, "final_boxes": boxes, "complete": True,
                   "ok": True, "failed": [], "events": [], "overlaps": [],
                   "occlusions": [], "shifts": [], "unmatched": [],
                   "duration_ms": 32, "elapsed_ms": 42, "sampled_ms": 32,
                   "first_frame_ms": 8, "max_frame_gap_ms": 16}
        original = deepcopy(receipt)
        for targets in ([], [a], [b], [a, b], [b, a]):
            assert pa.evaluate_layout_checkpoint({**receipt, "targets": targets})["ok"]
        missing = {key: value for key, value in receipt.items() if key != "targets"}
        malformed = [missing, *({**receipt, "targets": value} for value in
                     (None, a, {}, True, [1], [""], ["#undeclared"], [a, a],
                      (a,), [a, "#undeclared"]))]
        for altered in malformed:
            for allow in (False, True):
                with pytest.raises(ValueError, match="targets"):
                    pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
        assert receipt == original


def test_native_layout_requires_reported_overlap_in_observed_boxes():
    from copy import deepcopy

    for selectors in (["#a", "#b"], ["#実行", "#確認"], ['[data-key="a:b"]', "#β"]):
        a, b = selectors
        first = {**BOX, "selector": a}
        plan = {"selectors": selectors, "targets": [], "duration_ms": 32}
        for axis, extent in (("x", "width"), ("y", "height")):
            for overlap in (0, .5, .75, 10):
                second = {**BOX, "selector": b, axis: BOX[axis] + BOX[extent] - overlap}
                boxes = [first, second]
                receipt = {**plan, "frames": 3, "boxes": boxes, "final_boxes": boxes,
                           "reference": None, "flutter_semantics": False,
                           "complete": True, "ok": True, "failed": [], "events": [],
                           "overlaps": [], "occlusions": [], "shifts": [], "unmatched": [],
                           "elapsed_ms": 42, "sampled_ms": 32, "first_frame_ms": 8,
                           "max_frame_gap_ms": 16}
                original = deepcopy(receipt)
                for allow in (False, True, [(b, a)]):
                    if overlap <= .5:
                        assert pa.evaluate_layout_checkpoint(receipt, expected_layout=plan,
                                                             allow_overlap=allow)["ok"]
                    else:
                        with pytest.raises(ValueError, match="unreported overlap"):
                            pa.evaluate_layout_checkpoint(receipt, expected_layout=plan,
                                                          allow_overlap=allow)
                assert receipt == original


def test_native_overlap_event_frame_coverage_reuses_known_geometry():
    from copy import deepcopy

    for a, b in (("#a", "#b"), ("#実行", "#確認"), ('[data-key="a:b"]', "#β")):
        first = {**BOX, "selector": a}
        second = {**BOX, "selector": b, "x": BOX["x"] + BOX["width"] - .75}
        boxes = [first, second]
        separate = [first, {**second, "x": second["x"] + .5}]
        witness = {"selectors": [a, b], **pa._box_intersection(first, second)}
        reason = "overlap:" + ":".join((a, b))
        event = {"reason": reason, "frame": 1, "last_frame": 5,
                 "elapsed_ms": 8, "last_elapsed_ms": 72, "affected_frames": 5,
                 "boxes": boxes, "overlaps": [witness], "occlusions": [],
                 "shifts": [], "unmatched": []}
        receipt = {"selectors": [a, b], "targets": [], "duration_ms": 64,
                   "frames": 5, "boxes": boxes, "final_boxes": boxes,
                   "reference": None, "flutter_semantics": False,
                   "complete": True, "ok": False, "failed": [reason],
                   "events": [event], "overlaps": [witness],
                   "occlusions": [], "shifts": [], "unmatched": [],
                   "elapsed_ms": 74, "sampled_ms": 64, "first_frame_ms": 8,
                   "max_frame_gap_ms": 16}
        original = deepcopy(receipt)
        for allow in (True, [(b, a)]):
            # The unobserved middle frames need not have overlapped.
            for count in (2, 3, 4, 5):
                accepted = {**receipt, "events": [{**event, "affected_frames": count}]}
                assert pa.evaluate_layout_checkpoint(accepted, allow_overlap=allow)["ok"]
            # A shortened span cannot hide overlap in the retained final frame.
            for end, count in ((1, 1), (2, 2), (4, 2)):
                altered = {**receipt, "events": [{**event, "last_frame": end,
                            "last_elapsed_ms": 8 + (end - 1) * 16, "affected_frames": count}]}
                with pytest.raises(ValueError, match="overlap frame coverage"):
                    pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
            # The final frame can legitimately recover before sampling ends.
            recovered = {**receipt, "final_boxes": separate,
                         "events": [{**event, "last_frame": 4,
                                     "last_elapsed_ms": 56, "affected_frames": 2}]}
            assert pa.evaluate_layout_checkpoint(recovered, allow_overlap=allow)["ok"]
            # But a last-frame witness cannot claim overlap in known separated geometry.
            with pytest.raises(ValueError, match="overlap frame coverage"):
                pa.evaluate_layout_checkpoint({**receipt, "final_boxes": separate}, allow_overlap=allow)
        # The observer emits one witness per pair in declaration order.
        # Reverse acceptance-policy order is valid, reverse evidence order is not.
        reverse = {**witness, "selectors": [b, a]}
        reversed_event = {**event, "reason": "overlap:" + ":".join((b, a)),
                          "overlaps": [reverse]}
        shortened = {**event, "last_frame": 2, "last_elapsed_ms": 24,
                     "affected_frames": 2}
        for allow in (True, [(b, a)]):
            for events, message in (
                ([reversed_event], "witness order"),
                ([shortened, reversed_event], "witness order"),
                ([{**event, "overlaps": [witness, witness]}], "witness cardinality"),
            ):
                altered = {**receipt, "events": events,
                           "failed": [e["reason"] for e in events],
                           "overlaps": [w for e in events for w in e["overlaps"]]}
                with pytest.raises(ValueError, match=message):
                    pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
            # A genuinely reversed declaration changes both the producer's
            # box order and pair label, so remains a valid independent plan.
            reversed_boxes = boxes[::-1]
            renamed = {**receipt, "selectors": [b, a], "boxes": reversed_boxes,
                       "final_boxes": reversed_boxes,
                       "events": [{**reversed_event, "boxes": reversed_boxes}],
                       "failed": [reversed_event["reason"]], "overlaps": [reverse]}
            plan = {"selectors": [b, a], "targets": [], "duration_ms": 64}
            assert pa.evaluate_layout_checkpoint(renamed, expected_layout=plan,
                                                 allow_overlap=allow)["ok"]
        assert receipt == original


def test_expected_layout_rejects_valid_looking_substitutions():
    from copy import deepcopy

    for selectors in (["#a", "#b"], ["#実行", "#確認"], ['[data-key="a:b"]', "#β"]):
        a, b = selectors
        plan = {"selectors": selectors, "targets": [a, b], "duration_ms": 32,
                "hit_regions": {a: [0, 0, .5, 1]}}
        boxes = [{**BOX, "selector": a}, {**BOX, "selector": b, "x": BOX["x"] + BOX["width"] + 1}]
        receipt = {**plan, "frames": 3, "boxes": boxes, "final_boxes": boxes,
                   "reference": None, "flutter_semantics": False,
                   "complete": True, "ok": True, "failed": [], "events": [],
                   "overlaps": [], "occlusions": [], "shifts": [], "unmatched": [],
                   "elapsed_ms": 42, "sampled_ms": 32, "first_frame_ms": 8,
                   "max_frame_gap_ms": 16}
        original = deepcopy(receipt)
        assert pa.evaluate_layout_checkpoint(receipt, expected_layout=plan)["ok"]
        assert pa.evaluate_layout_checkpoint({**receipt, "targets": [b, a]},
                                             expected_layout=plan)["ok"]
        altered = (
            {**receipt, "targets": [a]},
            {**receipt, "targets": [], "hit_regions": {}},
            {**receipt, "duration_ms": 24},
            {**receipt, "hit_regions": {a: [0, 0, 1, 1]}},
            {**receipt, "hit_regions": {}},
            {**receipt, "selectors": [b, a], "boxes": boxes[::-1], "final_boxes": boxes[::-1]},
        )
        for candidate in altered:
            assert pa.evaluate_layout_checkpoint(candidate)["ok"]
            for allow in (False, True):
                with pytest.raises(ValueError, match="differ from expected_layout"):
                    pa.evaluate_layout_checkpoint(candidate, allow_overlap=allow, expected_layout=plan)
        for extra in ({"reference": boxes}, {"flutter_semantics": True, "hit_regions": {}}):
            with pytest.raises(ValueError, match="differ from expected_layout"):
                pa.evaluate_layout_checkpoint(receipt, expected_layout={**plan, **extra})
        for key in ("reference", "flutter_semantics"):
            missing = {k: v for k, v in receipt.items() if k != key}
            with pytest.raises(ValueError, match="unrecorded reference or Flutter mode"):
                pa.evaluate_layout_checkpoint(missing, expected_layout=plan)
        for extra in ({"reference": []}, {"flutter_semantics": 0},
                      {"flutter_semantics": True}):
            with pytest.raises(ValueError):
                pa.evaluate_layout_checkpoint({**receipt, **extra}, expected_layout=plan)
        assert receipt == original


def test_recorded_reference_and_observed_geometry_must_agree():
    from copy import deepcopy

    for selector in ("#a", "#実行", '[data-key="a:b"]'):
        box = {**BOX, "selector": selector}
        plan = {"selectors": [selector], "targets": [], "duration_ms": 32}
        receipt = {**plan, "frames": 3, "boxes": [box], "final_boxes": [box],
                   "reference": None, "flutter_semantics": False,
                   "complete": True, "ok": True, "failed": [], "events": [],
                   "overlaps": [], "occlusions": [], "shifts": [], "unmatched": [],
                   "elapsed_ms": 42, "sampled_ms": 32, "first_frame_ms": 8,
                   "max_frame_gap_ms": 16}
        original = deepcopy(receipt)
        for key in ("x", "y", "width", "height"):
            for sign in (-1, 1):
                near = {**box, key: box[key] + sign}
                far = {**box, key: box[key] + sign * 1.25}
                # With a reference, endpoints may differ by 2px yet each
                # component remains within 1px of the actual baseline.
                opposite = {**box, key: box[key] - sign}
                for reference, first in ((None, box), ([box], opposite)):
                    expected = {**plan, "reference": reference}
                    candidate = {**receipt, "reference": reference, "boxes": [first]}
                    for allow in (False, True):
                        assert pa.evaluate_layout_checkpoint(
                            {**candidate, "final_boxes": [near]}, expected_layout=expected,
                            allow_overlap=allow)["ok"]
                        with pytest.raises(ValueError, match="unreported reference shift"):
                            pa.evaluate_layout_checkpoint(
                                {**candidate, "final_boxes": [far]}, expected_layout=expected,
                                allow_overlap=allow)
        for extra in ({"reference": []}, {"flutter_semantics": 0}):
            with pytest.raises(ValueError):
                pa.evaluate_layout_checkpoint({**receipt, **extra})
        for key in ("reference", "flutter_semantics"):
            with pytest.raises(ValueError, match="unrecorded reference or Flutter mode"):
                pa.evaluate_layout_checkpoint({k: v for k, v in receipt.items() if k != key})
        assert receipt == original


def test_overlap_policy_never_passes_incomplete_or_inconsistent_receipts():
    sample = {"selectors": ["#a"], "frames": 2, "boxes": [BOX], "final_boxes": [BOX],
              "complete": True, "ok": True, "failed": [], "events": [], "overlaps": []}
    assert pa.evaluate_layout_checkpoint(sample)["ok"]
    for key in ("boxes", "final_boxes"):
        for changes in ({"width": 0}, {"height": -1}, {"x": float("nan")},
                        {"y": float("inf")}, {"height": "48"}, {"x": None}, {"width": True}):
            invalid = {**sample, key: [{**BOX, **changes}]}
            for allow in (False, True):
                with pytest.raises(ValueError, match="finite coordinates and positive dimensions"):
                    pa.evaluate_layout_checkpoint(invalid, allow_overlap=allow)
    # Legitimate failed observations may have a zero-sized element; preserve the failure.
    invisible = {**sample, "ok": False, "failed": ["invisible:#a"],
                 "events": [{"reason": "invisible:#a", "overlaps": []}],
                 "boxes": [{**BOX, "width": 0}], "final_boxes": [{**BOX, "width": 0}]}
    assert not pa.evaluate_layout_checkpoint(invisible, allow_overlap=True)["ok"]
    incomplete = {**sample, "complete": False, "frames": 0, "boxes": [],
                  "ok": False, "failed": ["sampling_timeout"],
                  "events": [{"reason": "sampling_timeout", "overlaps": []}]}
    assert not pa.evaluate_layout_checkpoint(incomplete, allow_overlap=True)["ok"]
    missing = {**sample, "boxes": [], "ok": False, "failed": ["missing_or_ambiguous:#a"],
               "events": [{"reason": "missing_or_ambiguous:#a", "overlaps": []}]}
    assert not pa.evaluate_layout_checkpoint(missing, allow_overlap=True)["ok"]
    unsupported = {**sample, "ok": False, "failed": ["overlap:#a:#b"],
                   "events": [{"reason": "overlap:#a:#b", "overlaps": []}]}
    assert not pa.evaluate_layout_checkpoint(unsupported, allow_overlap=True)["ok"]
    for invalid in ({}, {**incomplete, "ok": True}, {**missing, "events": []},
                    {**sample, "selectors": []}, {**sample, "frames": 0}, {**sample, "boxes": []},
                    {**sample, "final_boxes": []}):
        with pytest.raises(ValueError):
            pa.evaluate_layout_checkpoint(invalid, allow_overlap=True)
    with pytest.raises(ValueError, match="allow_overlap"):
        pa.evaluate_layout_checkpoint(missing, allow_overlap=1)


@pytest.mark.browser
def test_selected_overlap_pairs_do_not_waive_other_pairs_or_blocked_input(checkpoint_page):
    from copy import deepcopy

    page = checkpoint_page
    page.evaluate("""() => {
      document.querySelector('#b').style.left = '166px';
      const c = document.createElement('button');
      c.id = 'c'; c.textContent = 'C'; c.style.left = '252px';
      document.body.append(c);
      window.clicked = [];
      document.addEventListener('click', e => window.clicked.push(e.target.closest('button')?.id));
    }""")
    selectors = ["#a", "#b", "#c"]
    receipt = pa.layout_checkpoint(page, selectors, duration_ms=48)
    assert receipt["complete"] and receipt["failed"] == ["overlap:#a:#b", "overlap:#b:#c"], receipt
    original = deepcopy(receipt)
    selected = pa.evaluate_layout_checkpoint(receipt, allow_overlap=[("#b", "#a")])
    assert selected["accepted"] == ["overlap:#a:#b"]
    assert not selected["ok"] and selected["failed"] == ["overlap:#b:#c"]
    policy = [("#a", "#b"), ("#b", "#c")]
    assert pa.evaluate_layout_checkpoint(receipt, allow_overlap=policy)["ok"]
    # Remove a genuine overlap coherently from every failure projection.
    # The remaining pair is permitted, but retained boxes still expose both.
    for events in ([], receipt["events"][:1], receipt["events"][1:]):
        altered = {**receipt, "events": events, "failed": [e["reason"] for e in events],
                   "overlaps": [w for e in events for w in e["overlaps"]], "ok": not events}
        for allow in (True, policy):
            with pytest.raises(ValueError, match="unreported overlap"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    assert receipt == original
    # Preserve the same measured geometry; corrupt only the event timing.
    # An overlap allowance cannot validate a witness outside the sampled window.
    event = receipt["events"][0]
    changes = (
        {"frame": 0}, {"frame": True}, {"last_frame": receipt["frames"] + 1},
        {"last_frame": 0}, {"affected_frames": 0},
        {"affected_frames": receipt["frames"] + 1}, {"affected_frames": True},
        {"elapsed_ms": -1}, {"elapsed_ms": event["last_elapsed_ms"] + 1},
        {"last_elapsed_ms": receipt["elapsed_ms"] + 1},
        {"last_elapsed_ms": float("nan")}, {"elapsed_ms": 10**400},
        {"last_elapsed_ms": "0"},
        {"frame": event["last_frame"], "affected_frames": 1,
         "elapsed_ms": event["last_elapsed_ms"] - 1},
    )
    altered_events = [{**event, **change} for change in changes]
    altered_events += [{key: value for key, value in event.items() if key != field}
                       for field in ("frame", "last_frame", "affected_frames",
                                     "elapsed_ms", "last_elapsed_ms")]
    for forged in altered_events:
        altered = {**receipt, "events": [forged, *receipt["events"][1:]]}
        for allow in (True, policy):
            with pytest.raises(ValueError, match="inconsistent layout checkpoint event window"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    assert receipt == original
    # Synthetic times require coherent observed geometry within the observer's
    # 1px shift tolerance. Start/end separated, left only at frame 2, both
    # at frame 3; frame 4 is unobserved. Keep the real measured dimensions.
    first, middle, third = receipt["boxes"]
    middle = {**middle, "x": first["x"] + first["width"] + .2}
    third = {**third, "x": middle["x"] + middle["width"] + .2}
    spaced = [first, middle, third]
    left_boxes = [{**first, "x": first["x"] + .8}, middle, third]
    both_boxes = [*left_boxes[:2], {**third, "x": third["x"] - .8}]
    left_witness = {"selectors": ["#a", "#b"], **pa._box_intersection(*left_boxes[:2])}
    right_witness = {"selectors": ["#b", "#c"], **pa._box_intersection(*both_boxes[1:])}
    timed = {**receipt, "frames": 5, "duration_ms": 64, "elapsed_ms": 80,
             "sampled_ms": 64, "first_frame_ms": 8, "max_frame_gap_ms": 16,
             "boxes": spaced, "final_boxes": spaced, "overlaps": [left_witness, right_witness]}
    left = {**receipt["events"][0], "frame": 2, "last_frame": 3,
            "affected_frames": 2, "elapsed_ms": 24, "last_elapsed_ms": 40,
            "boxes": left_boxes, "overlaps": [left_witness]}
    right = {**receipt["events"][1], "frame": 3, "last_frame": 4,
             "affected_frames": 2, "elapsed_ms": 40, "last_elapsed_ms": 56,
             "boxes": both_boxes, "overlaps": [right_witness]}
    for allow in (True, policy):
        assert pa.evaluate_layout_checkpoint({**timed, "events": [left, right]},
                                             allow_overlap=allow)["ok"]
        for events in (
                [{**left, "frame": 1}, right],
                [left, {**right, "last_frame": 5}],
                [left, {**right, "elapsed_ms": 41}],
                [{**left, "last_frame": 2, "affected_frames": 1,
                  "elapsed_ms": 56, "last_elapsed_ms": 56},
                 {**right, "last_frame": 3, "affected_frames": 1,
                  "last_elapsed_ms": 40}]):
            with pytest.raises(ValueError, match="inconsistent layout checkpoint event window"):
                pa.evaluate_layout_checkpoint({**timed, "events": events}, allow_overlap=allow)
    # The same observed geometry also constrains the reported maximum gap.
    # Sparse known frames permit variable interior gaps, but not impossible ones.
    sparse = {**left, "frame": 3, "affected_frames": 1, "elapsed_ms": 40, "boxes": right["boxes"]}
    for allow in (True, policy):
        for events in (
                [{**left, "elapsed_ms": 25}, right],
                [{**left, "elapsed_ms": 23}, right],
                [{**sparse, "elapsed_ms": 41, "last_elapsed_ms": 41},
                 {**right, "elapsed_ms": 41}]):
            with pytest.raises(ValueError, match="inconsistent layout checkpoint event window"):
                pa.evaluate_layout_checkpoint({**timed, "events": events}, allow_overlap=allow)
        with pytest.raises(ValueError, match="inconsistent layout checkpoint event window"):
            pa.evaluate_layout_checkpoint({**timed, "max_frame_gap_ms": 20,
                                           "events": [left, right]}, allow_overlap=allow)
        for events in ([{**left, "elapsed_ms": 28}, right], [sparse, right]):
            assert pa.evaluate_layout_checkpoint({**timed, "max_frame_gap_ms": 20,
                                                  "events": events}, allow_overlap=allow)["ok"]
    assert receipt == original
    # Different recorded frames may have distinct subpixel geometry, but
    # an event and either endpoint (or another event) at the same frame cannot.
    changed_boxes = [{**box, "x": box["x"] + .25} if box["selector"] == "#c" else box
                     for box in left["boxes"]]
    changed_left = {**left, "boxes": changed_boxes}
    for allow in (True, policy):
        assert pa.evaluate_layout_checkpoint({**timed, "events": [changed_left, right]},
                                             allow_overlap=allow)["ok"]
        for event in (
                {**changed_left, "frame": 1, "elapsed_ms": 8},
                {**changed_left, "frame": 3, "elapsed_ms": 40, "affected_frames": 1},
                {**changed_left, "frame": 5, "last_frame": 5, "elapsed_ms": 72,
                 "last_elapsed_ms": 72, "affected_frames": 1}):
            with pytest.raises(ValueError, match="inconsistent layout checkpoint frame geometry"):
                pa.evaluate_layout_checkpoint({**timed, "events": [event, right]},
                                              allow_overlap=allow)
    assert receipt == original
    # The first pair remains geometrically correct, but the third declared
    # selector's same-frame evidence must not disappear behind that waiver.
    event = next(e for e in receipt["events"] if e["reason"] == "overlap:#a:#b")
    third = next(box for box in event["boxes"] if box["selector"] == "#c")
    for boxes in ([box for box in event["boxes"] if box["selector"] != "#c"],
                  [*event["boxes"], third],
                  [{**box, "width": 0} if box["selector"] == "#c" else box
                   for box in event["boxes"]]):
        altered = {**receipt, "events": [
            {**e, "boxes": boxes} if e is event else e for e in receipt["events"]]}
        for allow in (True, policy):
            with pytest.raises(ValueError, match="complete finite positive boxes in every event"):
                pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    assert receipt == original
    for x in (128, 214, 300):
        page.mouse.click(x, 56)
    assert page.evaluate("window.clicked") == ["a", "b", "c"]

    # An allowed pair cannot hide the loss of the underlying control.
    page.locator("#b").evaluate("e => e.style.left = '80px'")
    blocked = pa.layout_checkpoint(page, selectors, duration_ms=48)
    assert blocked["complete"] and "occluded:#a" in blocked["failed"], blocked
    result = pa.evaluate_layout_checkpoint(blocked, allow_overlap=policy)
    assert not result["ok"] and result["accepted"] == ["overlap:#a:#b"]
    assert "occluded:#a" in result["failed"]
    # Keep the native aggregate, but remove the unwaivable event and reason.
    # The remaining overlap has a valid witness; it must not hide the occlusion.
    kept = [event for event in blocked["events"] if event["reason"] in result["accepted"]]
    assert kept and blocked["occlusions"]
    altered = {**blocked, "events": kept, "failed": result["accepted"],
               "overlaps": [w for event in kept for w in event["overlaps"]]}
    for allow in (True, policy):
        with pytest.raises(ValueError, match="inconsistent layout checkpoint occlusions evidence"):
            pa.evaluate_layout_checkpoint(altered, allow_overlap=allow)
    # Remove the entire projection from both views, or move the still-present
    # occlusion witness onto the accepted overlap. Neither may pass.
    original_blocked = deepcopy(blocked)
    erased = {key: value for key, value in altered.items() if key != "occlusions"}
    erased["events"] = [{key: value for key, value in e.items() if key != "occlusions"}
                        for e in kept]
    moved = {**altered, "events": [{**kept[0], "occlusions": blocked["occlusions"]}, *kept[1:]]}
    for allow in (True, policy):
        with pytest.raises(ValueError, match="inconsistent layout checkpoint occlusions evidence"):
            pa.evaluate_layout_checkpoint(erased, allow_overlap=allow)
        with pytest.raises(ValueError, match="inconsistent layout checkpoint occlusions event reason"):
            pa.evaluate_layout_checkpoint(moved, allow_overlap=allow)
    # Losing the duration marker must not downgrade a native receipt to
    # a synthetic partial receipt. Other native timing/target fields survive.
    for fields in (("occlusions",), ("shifts",), ("unmatched",),
                   ("occlusions", "shifts", "unmatched")):
        stripped = {key: value for key, value in altered.items()
                    if key not in (*fields, "duration_ms")}
        stripped["events"] = [{key: value for key, value in e.items() if key not in fields}
                              for e in kept]
        # Isolate the projection removal: retain consistent surviving aggregates.
        for field in ("occlusions", "shifts", "unmatched"):
            if field not in fields:
                stripped[field] = [w for e in stripped["events"] for w in e[field]]
        for allow in (False, True, policy):
            with pytest.raises(ValueError, match=f"inconsistent layout checkpoint {fields[0]} evidence"):
                pa.evaluate_layout_checkpoint(stripped, allow_overlap=allow)
    assert blocked == original_blocked
    page.mouse.click(128, 56)
    assert page.evaluate("window.clicked") == ["a", "b", "c", "b"]


@pytest.mark.browser
def test_required_hit_regions_preserve_overlap_and_detect_wrong_clicks(checkpoint_page):
    page = checkpoint_page
    page.set_content("""<!doctype html><style>
        body{margin:0}button{position:absolute;padding:0;border:0}
        #a,#c{top:20px;width:80px;height:120px}
        #a{left:20px}#c{left:100px}
        #b{left:78px;top:20px;width:44px;height:72px;z-index:1}
        </style><button id=a>A</button><button id=c>C</button><button id=b>B</button>
        <script>window.clicked=[];document.addEventListener('click',e=>clicked.push(e.target.id))</script>""")
    selectors = ["#a", "#b", "#c"]
    pairs = [("#a", "#b"), ("#b", "#c")]
    strict = pa.layout_checkpoint(page, selectors, duration_ms=48)
    assert {"occluded:#a", "occluded:#c"} <= set(strict["failed"]), strict
    regions = {key: [0, .6, 1, .4] for key in ("#a", "#c")}
    receipt = pa.layout_checkpoint(page, selectors, hit_regions=regions, duration_ms=48)
    assert receipt["hit_regions"] == regions and receipt["boxes"] == strict["boxes"]
    verdict = pa.evaluate_layout_checkpoint(receipt, allow_overlap=pairs)
    assert verdict["ok"] and len(verdict["accepted"]) == 2, receipt
    assert not pa.evaluate_layout_checkpoint(receipt)["ok"]
    for x, y in ((60, 116), (100, 56), (140, 116)):
        page.mouse.click(x, y)
    assert page.evaluate("window.clicked") == ["a", "b", "c"]

    # A declared overlap never licenses obstruction in the required region.
    page.locator("#b").evaluate("e => Object.assign(e.style,{left:'20px',width:'80px',height:'120px'})")
    blocked = pa.layout_checkpoint(page, selectors, hit_regions=regions, duration_ms=48)
    assert not pa.evaluate_layout_checkpoint(blocked, allow_overlap=pairs)["ok"], blocked
    event, = [e for e in blocked["events"] if e["reason"] == "occluded:#a"]
    assert len(event["occlusions"][0]["blocked"]) == 6
    assert all(p["blocker"] == "#b" for p in event["occlusions"][0]["blocked"])
    page.mouse.click(60, 116)
    assert page.evaluate("window.clicked") == ["a", "b", "c", "b"]

    # A normalized region without an integer CSS pixel must not silently pass.
    tiny = pa.layout_checkpoint(page, ["#c"], hit_regions={"#c": [.001, .001, .001, .001]},
                                duration_ms=16)
    assert "occluded:#c" in tiny["failed"]
    assert all(p["outside_region"] for p in tiny["occlusions"][0]["blocked"])


@pytest.mark.browser
def test_html_scroll_clipping_still_fails(checkpoint_page):
    page = checkpoint_page
    page.set_content("""<!doctype html><style>body{margin:0}</style>
        <div id="box" style="width:60px;overflow:hidden;white-space:nowrap">
          <span style="display:inline-block;width:180px">Overflow</span>
        </div>""")
    result = pa.layout_checkpoint(page, ["#box"], targets=[], duration_ms=48)
    assert result["complete"] and result["failed"] == ["clipped:#box"], result


@pytest.mark.browser
@pytest.mark.parametrize("overflow", ["hidden", "clip", "auto", "visible"])
@pytest.mark.parametrize("width", [320, 1280])
def test_html_vertical_clipping_is_not_waived_by_overlap_policy(checkpoint_page, overflow, width):
    page = checkpoint_page
    page.set_viewport_size({"width": width, "height": 320})
    page.set_content(f"""<!doctype html><style>body{{margin:0}}</style>
        <div id="box" style="width:180px;height:24px;overflow-y:{overflow}">
          <div style="height:80px">長いラベルABC123</div>
        </div>""")
    dimensions = page.locator("#box").evaluate(
        "e => [e.scrollWidth, e.clientWidth, e.scrollHeight, e.clientHeight]")
    assert dimensions[0] == dimensions[1] and dimensions[2] > dimensions[3], dimensions
    receipt = pa.layout_checkpoint(page, ["#box"], targets=[], duration_ms=48)
    expected = ["clipped:#box"] if overflow in ("hidden", "clip") else []
    assert receipt["complete"] and receipt["failed"] == expected, receipt
    for policy in (False, True):
        result = pa.evaluate_layout_checkpoint(receipt, allow_overlap=policy)
        assert result["ok"] == (not expected) and result["failed"] == expected, result


def test_native_outside_event_frame_coverage_reuses_known_geometry():
    from copy import deepcopy

    for a, b in (("#a", "#b"), ("#実行", "#確認"), ('[data-key="a:b"]', "#β")):
        first = {"selector": a, "x": 250, "y": 20, "width": 90, "height": 30}
        second = {"selector": b, "x": 230.25, "y": 120, "width": 90, "height": 30}
        initial = [first, second]
        outside = [first, {**second, "x": 230.75}]
        viewport = {"x": 0, "y": 0, "width": 320, "height": 400}
        wrapper = {**viewport, "height": 300}
        scroll = {"ok": True, "failed": [], "restored": True, "visible": True,
                  "width": 320, "extent": 900, "height": 300, "vertical_extent": 300,
                  "documentWidth": 320, "viewport": 320, "offset": 0, "moved": True,
                  "overflow": "auto", "overflow_y": "auto", "bounds": {"left": 0, "right": 320},
                  "targets": [{"selector": box["selector"], "count": 1, "visible": True,
                               "initial_box": box, "box": {**box, "x": 100},
                               "wrapper": wrapper, "viewport": viewport,
                               "offset": box["x"] - 100, "failed": []}
                              for box in initial]}
        within = {"canvas": {"x": 0, "y": 0, "width": 900, "height": 400}}
        reasons = ["outside:" + selector for selector in (a, b)]
        left = {"reason": reasons[0], "frame": 1, "last_frame": 5,
                "elapsed_ms": 8, "last_elapsed_ms": 72, "affected_frames": 3,
                "boxes": initial, "overlaps": [], "occlusions": [], "shifts": [], "unmatched": []}
        right = {**left, "reason": reasons[1], "frame": 3, "elapsed_ms": 40,
                 "affected_frames": 2, "boxes": outside}
        receipt = {"selectors": [a, b], "targets": [], "duration_ms": 64,
                   "frames": 5, "boxes": initial, "final_boxes": outside,
                   "reference": None, "flutter_semantics": False,
                   "complete": True, "ok": False, "failed": reasons,
                   "events": [left, right], "overlaps": [], "occlusions": [],
                   "shifts": [], "unmatched": [],
                   "elapsed_ms": 74, "sampled_ms": 64, "first_frame_ms": 8,
                   "max_frame_gap_ms": 16}
        original = deepcopy((receipt, scroll))
        # Frames 1, 3 and 5 are known; frames 2 and 4 remain unknown.
        for count_a in (3, 4, 5):
            for count_b in (2, 3):
                valid = {**receipt, "events": [{**left, "affected_frames": count_a},
                                               {**right, "affected_frames": count_b}]}
                assert pa.evaluate_layout_checkpoint(valid, within=within, local_scroll=scroll)["ok"]
        # A count of two cannot explain the three retained outside observations.
        altered = {**receipt, "events": [{**left, "affected_frames": 2}, right]}
        with pytest.raises(ValueError, match="outside frame coverage"):
            pa.evaluate_layout_checkpoint(altered, within=within, local_scroll=scroll)
        # A half-pixel return inside the viewport at the last frame is legitimate.
        recovered = {**receipt, "final_boxes": initial,
                     "events": [left, {**right, "last_frame": 4, "last_elapsed_ms": 56}]}
        assert pa.evaluate_layout_checkpoint(recovered, within=within, local_scroll=scroll)["ok"]
        # Claiming an outside occurrence at that observed inside frame is not.
        with pytest.raises(ValueError, match="outside frame coverage"):
            pa.evaluate_layout_checkpoint({**receipt, "final_boxes": initial},
                                          within=within, local_scroll=scroll)
        assert (receipt, scroll) == original

        # Keep the endpoints and first outside witness valid. A later retained
        # frame can cross the vertical tolerance even with <= .5px movement;
        # a larger horizontal movement also invalidates stationary scroll proof.
        for edge_y, direction in ((-.25, -1), (370.25, 1)):
            edge_initial = [{**first, "y": edge_y}, second]
            edge_final = [edge_initial[0], outside[1]]
            edge_scroll = {**scroll, "height": 400, "vertical_extent": 400,
                           "targets": [{**row, "initial_box": box,
                                        "box": {**box, "x": 100},
                                        "wrapper": {**wrapper, "height": 400}}
                                       for row, box in zip(scroll["targets"], edge_initial)]}
            edge_within = {"canvas": {"x": 0, "y": -1, "width": 900, "height": 402}}
            for dx, dy, allowed in ((0, 0, True), (0, .25, True), (.5, 0, True),
                                    (0, .5, False), (.75, 0, False), (0, .75, False)):
                middle = [{**edge_initial[0], "x": first["x"] + dx,
                           "y": edge_y + direction * dy}, outside[1]]
                edge_receipt = {**receipt, "boxes": edge_initial, "final_boxes": edge_final,
                                "events": [{**left, "boxes": edge_initial},
                                           {**right, "boxes": middle}]}
                saved = deepcopy((edge_receipt, edge_scroll))
                result = pa.evaluate_layout_checkpoint(edge_receipt, within=edge_within,
                                                       local_scroll=edge_scroll)
                assert result["ok"] is allowed, (edge_y, dx, dy, result)
                if not allowed:
                    assert "local_scroll_unverified" in result["failed"]
                    assert not result["accepted"]
                assert (edge_receipt, edge_scroll) == saved


def test_horizontal_scroll_requires_boolean():
    with pytest.raises(ValueError, match="require_scroll"):
        pa.horizontal_scroll_checkpoint(object(), require_scroll=1)


@pytest.mark.browser
@pytest.mark.parametrize("direction", ["ltr", "rtl"])
def test_intentional_local_scroll_distinguishes_document_overflow(checkpoint_page, direction):
    page = checkpoint_page
    page.set_content(f"""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
        <style>body{{margin:0}}#local{{width:100%;overflow-x:auto;height:600px;direction:{direction}}}
        #wide{{width:800px;height:100px}}#leak{{width:100%;height:1px}}</style>
        <div id="local"><div id="wide">🔋</div></div><div id="leak"></div>""")
    local = page.locator("#local")
    state = pa.horizontal_scroll_checkpoint(local, require_scroll=True)
    assert state["ok"] and state["moved"] and state["restored"], state
    assert local.evaluate("e => e.scrollLeft") == state["offset"]

    local.evaluate("e => e.style.overflowX = 'hidden'")
    hidden = pa.horizontal_scroll_checkpoint(local, require_scroll=True)
    assert not hidden["ok"] and "not_local_scroller" in hidden["failed"], hidden
    local.evaluate("e => e.style.overflowX = 'auto'")
    page.locator("#leak").evaluate("e => e.style.width = '800px'")
    leaked = pa.horizontal_scroll_checkpoint(local, require_scroll=True)
    assert not leaked["ok"] and "horizontal_overflow" in leaked["failed"], leaked
    page.locator("#leak").evaluate("e => e.style.width = '100%'")
    page.locator("#wide").evaluate("e => e.style.width = '100%'")
    fits = pa.horizontal_scroll_checkpoint(local)
    assert fits["ok"] and not fits["moved"], fits
    required = pa.horizontal_scroll_checkpoint(local, require_scroll=True)
    assert required["failed"] == ["missing_scroll_extent"], required
    local.evaluate("e => e.style.opacity = '0'")
    assert "invisible" in pa.horizontal_scroll_checkpoint(local)["failed"]


@pytest.mark.browser
@pytest.mark.parametrize("overflow", ["hidden", "clip", "auto", "visible"])
@pytest.mark.parametrize("width", [320, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_local_scroll_cannot_waive_hidden_vertical_content(checkpoint_page, overflow, width, theme):
    page = checkpoint_page
    page.set_viewport_size({"width": width, "height": 320})
    page.emulate_media(color_scheme=theme)
    page.set_content(f"""<!doctype html><style>
        :root{{color-scheme:light dark}}body{{margin:0}}
        #local{{width:100%;height:100px;overflow-x:auto;overflow-y:{overflow}}}
        #wide{{position:relative;width:1600px;height:160px}}
        #label{{position:absolute;left:1450px;top:0;width:100px;height:20px}}
        </style><div id="local"><div id="wide"><span id="label">長いABC123</span></div></div>""")
    local = page.locator("#local")
    selectors = ["#label"]
    layout = pa.layout_checkpoint(page, selectors, targets=[], duration_ms=32)
    assert layout["complete"] and layout["failed"] == ["outside:#label"], layout
    within = {"canvas": page.locator("#wide").bounding_box()}
    receipt = pa.horizontal_scroll_checkpoint(local, require_scroll=True, selectors=selectors)
    assert receipt["moved"] and receipt["restored"] and receipt["targets"][0]["failed"] == [], receipt
    assert receipt["vertical_extent"] > receipt["height"]
    expected = ["vertical_clipping"] if overflow in ("hidden", "clip") else []
    assert receipt["failed"] == expected and receipt["ok"] == (not expected), receipt
    for policy in (False, True):
        verdict = pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=receipt,
                                                allow_overlap=policy)
        assert verdict["ok"] == (not expected), verdict
        if expected:
            assert "local_scroll_unverified" in verdict["failed"]
    if expected:
        forged = {**receipt, "ok": True, "failed": []}
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    else:
        incomplete = {k: v for k, v in receipt.items() if k != "vertical_extent"}
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=incomplete)


@pytest.mark.browser
@pytest.mark.parametrize("width", [320, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_local_scroll_rejects_border_only_scrollport(checkpoint_page, width, theme):
    page = checkpoint_page
    page.set_viewport_size({"width": width, "height": 320})
    page.emulate_media(color_scheme=theme)
    page.set_content("""<!doctype html><style>body{margin:0}
        #local{width:160px;height:80px;border:4px solid;overflow:auto}
        </style><div id="local"></div>""")
    local = page.locator("#local")
    baseline = pa.horizontal_scroll_checkpoint(local)
    assert baseline["ok"] and (baseline["width"], baseline["height"]) == (160, 80), baseline
    original = local.evaluate("e => e.getAttribute('style')")
    for w, h in ((0, 80), (160, 0), (0, 0)):
        try:
            local.evaluate("(e, size) => {e.style.width = size[0] + 'px'; e.style.height = size[1] + 'px'}",
                           [w, h])
            bounds = local.bounding_box()
            assert bounds and bounds["width"] > 0 and bounds["height"] > 0, bounds
            receipt = pa.horizontal_scroll_checkpoint(local)
            assert (receipt["width"], receipt["height"]) == (w, h), receipt
            assert receipt["visible"] and receipt["restored"], receipt
            assert not receipt["ok"] and receipt["failed"] == ["empty_scrollport"], receipt
        finally:
            local.evaluate("(e, style) => {if (style === null) e.removeAttribute('style'); "
                           "else e.setAttribute('style', style)}", original)
    assert local.evaluate("e => e.getAttribute('style')") == original
    assert pa.horizontal_scroll_checkpoint(local) == baseline


@pytest.mark.parametrize("selectors", [[], "", ["#a", "#a"], [""], [1], {"#a"}])
def test_horizontal_scroll_rejects_invalid_target_selection(selectors):
    with pytest.raises(ValueError, match="distinct, nonempty"):
        pa.horizontal_scroll_checkpoint(object(), selectors=selectors)


@pytest.mark.browser
@pytest.mark.parametrize("direction", ["ltr", "rtl"])
def test_horizontal_scroll_observes_each_declared_descendant(checkpoint_page, direction):
    page = checkpoint_page
    page.set_viewport_size({"width": 320, "height": 400})
    page.set_content(f"""<!doctype html><style>body{{margin:0}}
        #local{{width:100%;height:110px;overflow-x:auto;direction:{direction}}}
        #wide{{display:flex;width:900px;height:80px;align-items:center;justify-content:space-between}}
        #wide span{{display:block;width:90px;flex:none;white-space:nowrap}}
        </style><div id="local"><div id="wide">
        <span id="first">ABC1</span><span id="middle">観測ABC2</span>
        <span id="last">ABC3</span></div></div>""")
    local = page.locator("#local")
    selectors = ["#first", "#middle", "#last"]
    offset = local.evaluate("(e, dir) => { e.scrollLeft = dir === 'rtl' ? -70 : 70; return e.scrollLeft; }",
                            direction)
    receipt = pa.horizontal_scroll_checkpoint(local, require_scroll=True, selectors=selectors)
    assert receipt["ok"] and receipt["restored"], receipt
    assert [row["selector"] for row in receipt["targets"]] == selectors
    assert all(not row["failed"] and pa.contains_box(row["wrapper"], row["box"])
               and pa.contains_box(row["viewport"], row["box"]) for row in receipt["targets"]), receipt
    assert len({row["offset"] for row in receipt["targets"]}) == 3
    assert local.evaluate("e => e.scrollLeft") == offset

    # Compose the same observation with the existing pair/visibility evaluator.
    # A scrolled-out label is allowed only with matching original geometry and
    # actual reachable evidence. Applying policies must not mutate either receipt.
    from copy import deepcopy
    layout = pa.layout_checkpoint(page, selectors, targets=[], duration_ms=32)
    within = {"canvas": page.locator("#wide").bounding_box()}
    original = deepcopy((layout, receipt))
    assert not pa.evaluate_layout_checkpoint(layout)["ok"]
    verdict = pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=receipt)
    assert verdict["ok"] and verdict["accepted"], verdict
    assert all(reason.startswith("outside:") for reason in verdict["accepted"])
    assert (layout, receipt) == original
    # Keep every measured box and the successful scroll observation, but
    # remove one outside event and its summary. The viewport still witnesses
    # the escape, so the missing event cannot turn into an ordinary pass.
    for reason in verdict['accepted']:
        forged_layout = deepcopy(layout)
        forged_layout['events'] = [event for event in forged_layout['events']
                                   if event['reason'] != reason]
        forged_layout['failed'].remove(reason)
        forged_layout['ok'] = not forged_layout['failed']
        with pytest.raises(ValueError, match='unreported outside geometry'):
            pa.evaluate_layout_checkpoint(forged_layout, within=within, local_scroll=receipt)
    assert (layout, receipt) == original
    too_small = {"canvas": local.bounding_box()}
    assert not pa.evaluate_layout_checkpoint(layout, within=too_small, local_scroll=receipt)["ok"]
    stale = deepcopy(receipt)
    stale["targets"][0]["initial_box"]["x"] += 30
    assert "local_scroll_unverified" in pa.evaluate_layout_checkpoint(
        layout, within=within, local_scroll=stale)["failed"]
    forged = deepcopy(receipt)
    forged["targets"][0]["box"]["width"] = 0
    with pytest.raises(ValueError, match="inconsistent successful"):
        pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    # Reaching a smaller or vertically displaced rectangle is not proof
    # that the original stationary target can be reached. Reuse this receipt,
    # preserving both containment tests and the original layout geometry.
    for index in range(len(selectors)):
        for key, delta in (("width", -1), ("height", -1), ("y", -1), ("y", 1)):
            forged = deepcopy(receipt)
            row = forged["targets"][index]
            row["box"][key] += delta
            assert pa.contains_box(row["wrapper"], row["box"])
            assert pa.contains_box(row["viewport"], row["box"])
            for policy in (False, True):
                result = pa.evaluate_layout_checkpoint(layout, within=within,
                                                       local_scroll=forged, allow_overlap=policy)
                assert not result["ok"] and "local_scroll_unverified" in result["failed"]
                assert not result["accepted"]
        # Subpixel size/position drift within the stationary tolerance is legal.
        for key, delta in (("width", -.25), ("height", -.25), ("y", .25)):
            adjusted = deepcopy(receipt)
            row = adjusted["targets"][index]
            row["box"][key] += delta
            assert pa.contains_box(row["wrapper"], row["box"])
            assert pa.contains_box(row["viewport"], row["box"])
            assert pa.evaluate_layout_checkpoint(layout, within=within,
                                                 local_scroll=adjusted)["ok"]
    assert (layout, receipt) == original
    # A successful flag cannot waive missing or contradictory scrollport geometry.
    for bounds in (None, {}, {"left": 10, "right": 11}, {"left": -10, "right": 310},
                   {"left": 0, "right": 330}, {"left": 10, "right": 10},
                   {"left": 0, "right": float("nan")}):
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within,
                                          local_scroll={**receipt, "bounds": bounds})
    # Keep the left edge valid: the client rectangle must also fit the right edge.
    bounds = {**receipt["bounds"], "right": receipt["bounds"]["right"] - 100}
    for policy in (False, True):
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, allow_overlap=policy,
                                          local_scroll={**receipt, "bounds": bounds})
    for key in ("width", "height"):
        forged = deepcopy(receipt)
        forged["targets"][0]["wrapper"][key] += 100
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    # The stationary observer has a single screen-space viewport. Moving its
    # origin or changing one target's viewport can preserve containment while
    # contradicting the observation contract.
    for axis, extent in (("x", "width"), ("y", "height")):
        forged = deepcopy(receipt)
        for row in forged["targets"]:
            row["viewport"][axis] -= 1
            row["viewport"][extent] += 1
            assert pa.contains_box(row["viewport"], row["box"])
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    for index in range(len(selectors)):
        for extent in ("width", "height"):
            forged = deepcopy(receipt)
            row = forged["targets"][index]
            row["viewport"][extent] += 1
            assert pa.contains_box(row["viewport"], row["box"])
            with pytest.raises(ValueError, match="inconsistent successful"):
                pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    # CSSOM client/scroll sizes and innerWidth/innerHeight are integral,
    # unlike DOMRects and scrollLeft. These mutations preserve containment.
    for key, value in (("documentWidth", -1),
                       ("documentWidth", receipt["documentWidth"] - .25),
                       ("extent", receipt["extent"] + .25),
                       ("vertical_extent", receipt["vertical_extent"] + .25),
                       ("viewport", receipt["viewport"] + .25)):
        forged = deepcopy(receipt)
        forged[key] = value
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    for dim in ("width", "height"):
        forged = deepcopy(receipt)
        for row in forged["targets"]:
            row["viewport"][dim] += .25
            assert pa.contains_box(row["viewport"], row["box"])
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    # Mutate only existing observations: unrepresentable numbers must raise the
    # receipt contract's ValueError, not overflow in math.isfinite. A successful
    # target observation must also contain its measured finite scroll offset.
    for key in ("left", "right", "width", "extent", "documentWidth", "viewport",
                "offset", "height", "vertical_extent"):
        for value in (10**400, -10**400):
            forged = deepcopy(receipt)
            (forged["bounds"] if key in ("left", "right") else forged)[key] = value
            with pytest.raises(ValueError, match="inconsistent successful"):
                pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    for value in (None, True, float("inf"), float("nan"), 10**400, -10**400, "0"):
        forged = deepcopy(receipt)
        forged["targets"][1]["offset"] = value
        with pytest.raises(ValueError, match="inconsistent successful"):
            pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    forged = deepcopy(receipt)
    del forged["targets"][1]["offset"]
    with pytest.raises(ValueError, match="inconsistent successful"):
        pa.evaluate_layout_checkpoint(layout, within=within, local_scroll=forged)
    assert (layout, receipt) == original
    with pytest.raises(ValueError, match="same declared selectors"):
        pa.evaluate_layout_checkpoint(layout, within=within,
                                      local_scroll={**receipt, "targets": receipt["targets"][:-1]})
    with pytest.raises(ValueError, match="containing geometry"):
        pa.evaluate_layout_checkpoint(layout, local_scroll=receipt)

    # Force overlap between middle and last while all three remain reachable.
    # Only explicitly declared pairs may be accepted, never by scroll policy.
    page.locator("#last").evaluate("(e, direction) => { e.style.transform = 'translateX(' + "
                                 "(direction === 'rtl' ? 405 : -405) + 'px)'; }", direction)
    overlapped = pa.layout_checkpoint(page, selectors, targets=[], duration_ms=32)
    overlap_scroll = pa.horizontal_scroll_checkpoint(local, require_scroll=True, selectors=selectors)
    assert overlap_scroll["ok"], overlap_scroll
    overlap_within = {"canvas": page.locator("#wide").bounding_box()}
    rejected = pa.evaluate_layout_checkpoint(overlapped, within=overlap_within,
                                             local_scroll=overlap_scroll)
    assert not rejected["ok"] and "overlap:#middle:#last" in rejected["failed"], rejected
    permitted = pa.evaluate_layout_checkpoint(overlapped, within=overlap_within,
                                              local_scroll=overlap_scroll,
                                              allow_overlap=[("#middle", "#last")])
    assert permitted["ok"] and "overlap:#middle:#last" in permitted["accepted"], permitted
    page.locator("#last").evaluate("e => e.style.removeProperty('transform')")

    # Independent DOM faults must not pass just because the outer region scrolls.
    malformed = pa.horizontal_scroll_checkpoint(local, selectors=["#missing", "span", "["])
    assert not malformed["ok"]
    assert {"missing_or_ambiguous:#missing", "missing_or_ambiguous:span",
            "invalid_selector:["} <= set(malformed["failed"])
    middle = page.locator("#middle")
    middle.evaluate("e => e.style.visibility = 'hidden'")
    hidden_target = pa.horizontal_scroll_checkpoint(local, selectors=selectors)
    assert "invisible:#middle" in hidden_target["failed"], hidden_target
    middle.evaluate("e => e.style.removeProperty('visibility')")
    middle.evaluate("e => e.style.width = '450px'")
    clipped = pa.horizontal_scroll_checkpoint(local, selectors=selectors)
    assert "outside_local:#middle" in clipped["failed"], clipped
    middle.evaluate("e => e.style.removeProperty('width')")
    local.evaluate("e => e.style.overflowX = 'hidden'")
    hidden = pa.horizontal_scroll_checkpoint(local, require_scroll=True, selectors=selectors)
    assert not hidden["ok"] and "not_local_scroller" in hidden["failed"], hidden
    local.evaluate("e => e.style.removeProperty('overflow-x')")
    assert pa.horizontal_scroll_checkpoint(local, require_scroll=True, selectors=selectors)["ok"]
    assert local.evaluate("e => e.scrollLeft") == offset

    page.set_viewport_size({"width": 1280, "height": 400})
    wide = pa.horizontal_scroll_checkpoint(local, selectors=selectors)
    assert wide["ok"] and not wide["moved"] and wide["restored"], wide
    assert all(row["offset"] == 0 for row in wide["targets"])
    # A fitted viewport must work with the same declaration as the narrow one.
    # No outside witness is waived without demonstrated scroll movement.
    wide_layout = pa.layout_checkpoint(page, selectors, targets=[], duration_ms=32)
    wide_within = {"canvas": page.locator("#wide").bounding_box()}
    wide_verdict = pa.evaluate_layout_checkpoint(wide_layout, within=wide_within, local_scroll=wide)
    assert wide_verdict["ok"] and wide_verdict["accepted"] == [], wide_verdict
    # A finite offset alone is not evidence of a reachable position. Reuse
    # both measured widths and every target, without another browser run.
    for observed_layout, observed_scroll, observed_within in (
            (layout, receipt, within), (wide_layout, wide, wide_within)):
        original_scroll = deepcopy(observed_scroll)
        limit = observed_scroll["extent"] - observed_scroll["width"] + 1
        for value in (limit + 1, -limit - 1, 1e300, -1e300):
            for index in range(-1, len(observed_scroll["targets"])):
                forged = deepcopy(observed_scroll)
                target = forged if index == -1 else forged["targets"][index]
                target["offset"] = value
                with pytest.raises(ValueError, match="inconsistent successful"):
                    pa.evaluate_layout_checkpoint(observed_layout, within=observed_within,
                                                  local_scroll=forged)
        assert observed_scroll == original_scroll
    with pytest.raises(ValueError, match="inconsistent successful"):
        pa.evaluate_layout_checkpoint(wide_layout, within=wide_within,
                                      local_scroll={**wide, "moved": True})
    with pytest.raises(ValueError, match="inconsistent successful"):
        pa.evaluate_layout_checkpoint(layout, within=within,
                                      local_scroll={**receipt, "moved": False})


@pytest.mark.parametrize("kwargs", [
    {"page_vertical": 1},
    {"page_vertical": True},
])
def test_page_vertical_requires_explicit_targets(kwargs):
    with pytest.raises(ValueError, match="page_vertical"):
        pa.horizontal_scroll_checkpoint(object(), **kwargs)


@pytest.mark.browser
@pytest.mark.parametrize("width", [320, 1280])
def test_horizontal_scroll_can_observe_tall_figure_with_document_movement(checkpoint_page, width):
    page = checkpoint_page
    page.set_viewport_size({"width": width, "height": 400})
    page.set_content("""<!doctype html><style>
        body{margin:0}#before,#after{height:500px}
        #local{width:100%;height:760px;overflow-x:auto}
        #wide{position:relative;width:900px;height:740px}
        #wide span{position:absolute;width:90px;height:24px;white-space:nowrap}
        #first{left:10px;top:10px}#last{left:780px;top:680px}
        </style><div id="before"></div><div id="local"><div id="wide">
        <span id="first">開始ABC</span><span id="last">終了XYZ</span>
        </div></div><div id="after"></div>""")
    local = page.locator("#local")
    selectors = ["#first", "#last"]
    page.evaluate("window.scrollTo(0,100)")
    local.evaluate("e => e.scrollLeft=70")
    offset = local.evaluate("e => e.scrollLeft")
    page_before = page.evaluate("({x:scrollX,y:scrollY})")
    stationary = pa.horizontal_scroll_checkpoint(local, selectors=selectors)
    assert not stationary["ok"] and "outside_viewport:#last" in stationary["failed"]

    receipt = pa.horizontal_scroll_checkpoint(local, selectors=selectors,
                                             require_scroll=width == 320, page_vertical=True)
    assert receipt["ok"] and receipt["restored"] and receipt["page_restored"], receipt
    assert receipt["page_before"] == receipt["page_after"] == page_before
    assert [row["selector"] for row in receipt["targets"]] == selectors
    assert receipt["moved"] == (width == 320)
    assert len({row["page_offset"]["y"] for row in receipt["targets"]}) == 2
    assert all(row["page_offset"]["x"] == page_before["x"] for row in receipt["targets"])
    assert page.evaluate("({x:scrollX,y:scrollY})") == page_before
    assert local.evaluate("e => e.scrollLeft") == offset

    # Successful page traversal is not permission to waive vertical escape
    # from the stationary layout checkpoint.
    layout = pa.layout_checkpoint(page, selectors, duration_ms=32, targets=[])
    with pytest.raises(ValueError, match="stationary horizontal"):
        pa.evaluate_layout_checkpoint(layout, within={"canvas": page.locator("#wide").bounding_box()},
                                      local_scroll=receipt)

    # Page movement must not disguise content outside its declared scroller.
    page.locator("#first").evaluate("e => e.style.top='-50px'")
    clipped = pa.horizontal_scroll_checkpoint(local, selectors=selectors, page_vertical=True)
    assert not clipped["ok"] and "outside_local:#first" in clipped["failed"], clipped
    assert clipped["page_restored"] and clipped["restored"]
    page.locator("#first").evaluate("e => e.style.removeProperty('top')")
    local.evaluate("e => e.style.overflowX='hidden'")
    hidden = pa.horizontal_scroll_checkpoint(local, selectors=selectors, page_vertical=True)
    assert not hidden["ok"] and "not_local_scroller" in hidden["failed"], hidden
    local.evaluate("e => e.style.removeProperty('overflow-x')")
    assert pa.horizontal_scroll_checkpoint(local, selectors=selectors, page_vertical=True)["ok"]
    assert page.evaluate("({x:scrollX,y:scrollY})") == page_before
    assert local.evaluate("e => e.scrollLeft") == offset


@pytest.mark.parametrize("inner,expected", [
    ({"x": 10, "y": 20, "width": 100, "height": 50}, True),
    ({"x": 9.5, "y": 20, "width": 100, "height": 50}, True),
    ({"x": 9, "y": 20, "width": 100, "height": 50}, False),
    ({"x": 10, "y": 19, "width": 100, "height": 50}, False),
    ({"x": 10, "y": 20, "width": 101, "height": 50}, False),
    ({"x": 10, "y": 20, "width": 100, "height": 51}, False),
    ({"x": 10, "y": 20, "width": 0, "height": 50}, False),
    ({"x": float("nan"), "y": 20, "width": 1, "height": 1}, False),
    (None, False),
])
def test_contains_box(inner, expected):
    assert pa.contains_box(dict(x=10, y=20, width=100, height=50), inner) is expected


@pytest.mark.parametrize("coordinate,extent", [("x", "width"), ("y", "height")])
def test_box_checks_reject_unrepresentable_coordinates_and_edges(coordinate, extent):
    baseline = dict(x=0, y=0, width=100, height=50)
    outer = dict(baseline, **{coordinate: 1e308, extent: 9e307})
    inner = dict(baseline, **{coordinate: 1.7e308, extent: 9e307})
    assert not pa.contains_box(outer, inner, tolerance=0)  # inf <= inf is not containment
    for invalid in (outer, inner, dict(baseline, **{coordinate: 10**400}),
                    dict(baseline, **{coordinate: -10**400}),
                    dict(baseline, **{extent: 10**400})):
        assert not pa.contains_box(baseline, invalid)
        assert not pa.contains_box(invalid, baseline)
        assert pa.rectangle_agreement(baseline, invalid)["status"] == "unobserved"
        assert pa.rectangle_agreement(invalid, baseline)["status"] == "unobserved"
    for tolerance in (10**400, True):
        with pytest.raises(ValueError, match="box tolerance"):
            pa.contains_box(baseline, baseline, tolerance=tolerance)
    assert pa.contains_box(baseline, baseline, tolerance=0)


@pytest.mark.parametrize("box,expected", [
    (None, False),
    (dict(x=0, y=0, width=0, height=10), False),
    (dict(x=-.1, y=0, width=10, height=10), False),
    (dict(x=0, y=899, width=10, height=10), False),
    (dict(x=1275, y=0, width=10, height=10), False),
    (dict(x=0, y=0, width=1280, height=900), True),
])
def test_assert_in_view_requires_whole_box(box, expected):
    from types import SimpleNamespace

    calls = []
    locator = SimpleNamespace(scroll_into_view_if_needed=lambda: calls.append("scroll"),
                              bounding_box=lambda: box)
    page = SimpleNamespace(viewport_size={"width": 1280, "height": 900})
    if expected:
        pa.assert_in_view(locator, page)
    else:
        with pytest.raises(AssertionError):
            pa.assert_in_view(locator, page)
    assert calls == ["scroll"]


@pytest.mark.browser
def test_coordinated_dom_names_and_stale_references(checkpoint_page, record_property):
    """Use real geometry and click observations, not textual matching as an oracle."""
    import json
    from btklib.vendor_sources import cli_args

    vendor = ROOT / "tests/vendor/xprobe/xprobe.py"
    xp = cli_args.load_vendored("btk_xprobe", vendor)
    page = checkpoint_page
    source = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{margin:0}
.trigger{position:fixed;left:80px;top:32px;width:96px;height:48px;padding:0;border:0}
</style>
<button id="action" class="trigger" data-probe="action">A</button>
<script>
(() => {
window.clicks = 0;
const target = document.getElementById('action');
window.bindingState = target ? 'ready' : 'missing-id';
if (target) target.addEventListener('click', () => { window.clicks += 1; });
})();
</script>"""
    selector = '[data-probe="action"]'
    # Stable observer identity is a declared contract; only internal names change.
    expected = {"binding": "ready", "clicks": 1,
                "box": {**BOX, "selector": selector}}
    factors = {
        "dom-id": [('id="action"', 'id="probe_action"'),
                   ("getElementById('action')", "getElementById('probe_action')")],
        "css-class": [('class="trigger"', 'class="probe_trigger"'),
                      (".trigger{", ".probe_trigger{")],
    }
    rules = [pair for pairs in factors.values() for pair in pairs]
    assert all(source.count(current) == 1 for current, _ in rules)

    def observe(candidate):
        page.set_content(candidate, timeout=5000)
        result = pa.layout_checkpoint(page, [selector], duration_ms=48)
        # A failed observer, ambiguous element or incomplete frame window is
        # not a detected fault in the target's explicit name binding.
        assert result["complete"] and result["frames"] >= 1, result
        assert result["ok"] and len(result["boxes"]) == 1, result
        binding = page.evaluate("window.bindingState")
        assert binding in ("ready", "missing-id"), binding
        page.locator(selector).click(timeout=2000)
        clicks = page.evaluate("window.clicks")
        assert clicks == (1 if binding == "ready" else 0), clicks
        return {"binding": binding, "clicks": clicks, "box": result["boxes"][0]}

    assert observe(source) == expected
    plan = xp.relocation_factor_cases(
        list(factors), seed=42, max_order=2, combination_count=1)
    assert plan["all_candidates_selected"]
    assert plan["candidate_total"] == plan["selected_count"] == 3
    for case in plan["cases"]:
        candidate = source
        for name in case["factors"]:
            for current, replacement in factors[name]:
                candidate = candidate.replace(current, replacement, 1)
        assert candidate != source
        assert observe(candidate) == expected, case

    # Single-site faults leave one known reference stale. Inspect the actual
    # failure witness independently of xprobe's report before classifying it.
    for current, replacement in rules:
        observed = observe(source.replace(current, replacement, 1))
        if (current, replacement) in factors["dom-id"]:
            assert observed == {**expected, "binding": "missing-id", "clicks": 0}
        else:
            assert observed["binding"] == "ready" and observed["clicks"] == 1
            assert observed["box"] != expected["box"]
    report = xp.probe_reference_mutations(
        source, replacements=rules, check=lambda candidate: observe(candidate) == expected,
        seed=42, count=len(rules))
    # Bind the browser observations to the independent source and full plan.
    context = {"source": source, "replacements": rules, "seed": 42, "count": len(rules)}
    xp.verify_reference_mutation_receipt(report, context=context)
    with pytest.raises(ValueError):
        xp.verify_reference_mutation_receipt(report, context={**context, "count": len(rules) + 1})
    with pytest.raises(ValueError):
        xp.verify_reference_mutation_receipt(
            {**report, "plan_sha256": "0" * 64}, context=context)
    # The real browser receipt must reject substituted, duplicate and missing
    # trial evidence even when the aggregate counts have not been changed.
    trials = report["mutations"]
    for altered in (
        [{**trials[0], "mutant_sha256": "0" * 64}, *trials[1:]],
        [trials[0], trials[0], *trials[2:]],
        trials[:-1],
    ):
        with pytest.raises(ValueError):
            xp.verify_reference_mutation_receipt(
                {**report, "mutations": altered}, context=context)
    xp.verify_reference_mutation_receipt(report, context=context)
    record_property("dom_factor_plan", json.dumps(plan, sort_keys=True))
    record_property("dom_reference_mutations", json.dumps(report, sort_keys=True))
    assert report["candidate_total"] == report["selected_count"] == len(rules), report
    assert report["baseline"]["accepted"] is True, report
    assert report["detected"] == len(rules) and report["errors"] == 0, report
    assert report["passed"], report
    assert observe(source) == expected
