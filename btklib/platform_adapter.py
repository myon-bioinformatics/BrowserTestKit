"""App-owned selectors and postconditions; browser/OS facts stay in platform_facts.js.

JSON adapters are trusted test configuration, not code supplied by the target page.
"""
from __future__ import annotations

import hashlib, json, math, sys
from contextlib import contextmanager
from pathlib import Path; from urllib.parse import urljoin, urlsplit

from btklib.interaction import press_point


@contextmanager
def temporary_style(locator, properties, *, priority=""):
    """Apply CSS faults to one DOM node; priority is empty or ``important``."""
    if priority not in ("", "important"):
        raise ValueError("priority must be empty or important")
    target = locator.element_handle()
    try:
        original, applied = target.evaluate("""(e, [props, priority]) => {
            const original = e.getAttribute('style');
            try {
                for (const [k,v] of Object.entries(props)) e.style.setProperty(k,v,priority);
            } catch (error) {
                if (original === null) e.removeAttribute('style');
                else e.setAttribute('style', original);
                throw error;
            }
            return [original, e.getAttribute('style')];
        }""", [properties, priority])
        try:
            yield
        finally:
            target.evaluate("""(e, [original, applied]) => {
                if (!e.isConnected || e.getAttribute('style') !== applied)
                    throw new Error('stale temporary_style target');
                if (original === null) e.removeAttribute('style');
                else e.setAttribute('style', original);
            }""", [original, applied])
    finally:
        target.dispose()


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _finite_box(box):
    """A screen-space rectangle with representable coordinates and edges."""
    return (isinstance(box, dict)
            and all(_finite_number(box.get(k)) for k in ("x", "y", "width", "height"))
            and all(_finite_number(box[k] + box[extent])
                    for k, extent in (("x", "width"), ("y", "height"))))


def _positive_box(box) -> bool:
    """A usable screen-space rectangle, independent of its selector."""
    return _finite_box(box) and box["width"] > 0 and box["height"] > 0


def _box_intersection(a, b):
    x, y = max(a["x"], b["x"]), max(a["y"], b["y"])
    return {"x": x, "y": y, "width": max(0, min(a["x"] + a["width"], b["x"] + b["width"]) - x),
            "height": max(0, min(a["y"] + a["height"], b["y"] + b["height"]) - y)}


def rectangle_agreement(reference, candidate):
    """Raw CSS-box agreement; absent or zero-area rectangles remain unknown.

    Unrepresentable derived areas or edge deltas raise ValueError.
    """
    if not (_positive_box(reference) and _positive_box(candidate)):
        return {"status": "unobserved", "iou": None, "reference_coverage": None,
                "candidate_coverage": None, "max_edge_delta": None}
    intersection = _box_intersection(reference, candidate)
    area = intersection["width"] * intersection["height"]
    a = reference["width"] * reference["height"]
    b = candidate["width"] * candidate["height"]
    if not all(_finite_number(n) and n > 0 for n in (a, b)) or not _finite_number(area):
        raise ValueError("box areas must be finite and positive")
    try:
        union = a + b - area
    except OverflowError as exc:
        raise ValueError("box areas must be finite and positive") from exc
    if not _finite_number(union) or union <= 0:
        raise ValueError("box areas must be finite and positive")
    edges = lambda r: (r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"])
    delta = max(abs(x - y) for x, y in zip(edges(reference), edges(candidate)))
    if not _finite_number(delta):
        raise ValueError("box edge delta must be finite")
    return {"status": "observed", "iou": area / union,
            "reference_coverage": area / a, "candidate_coverage": area / b,
            "max_edge_delta": delta}


def contains_box(outer: dict, inner: dict, *, tolerance: float = .5) -> bool:
    """Test positive finite screen-space rectangles with an explicit edge tolerance."""
    if not _finite_number(tolerance) or tolerance < 0:
        raise ValueError("box tolerance must be finite and nonnegative")
    if not (_positive_box(outer) and _positive_box(inner)):
        return False
    return (all(inner[k] >= outer[k] - tolerance for k in ("x", "y"))
            and all(inner[k] + inner[extent] <= outer[k] + outer[extent] + tolerance
                    for k, extent in (("x", "width"), ("y", "height"))))


def assert_in_view(locator, page) -> None:
    """Scroll to a target, then require its entire positive box within the viewport."""
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    viewport = page.viewport_size
    assert box and viewport, "target has no visible box"
    assert contains_box({"x": 0, "y": 0, **viewport}, box, tolerance=0), (
        "target outside viewport", box, viewport)


def horizontal_scroll_checkpoint(locator, *, require_scroll=False, selectors=None, page_vertical=False):
    """Observe an intentional local horizontal scroller in a real browser.

    A tall document block need not fit vertically in one viewport. Its horizontal
    bounds must fit, the document must not overflow, and overflow must be reachable
    through auto/scroll rather than hidden/clip. Hidden vertical overflow is also
    a failure even when the declared targets themselves are reachable.
    Exercise both directions to include
    RTL and restore the original local offset. No theme or content assumptions.

    Optional distinct CSS selectors name individual descendants. Observe each
    within the local client rectangle and browser viewport, scrolling only the
    local element. For tall figures, page_vertical=True additionally moves the
    document vertically (not another nested scroller) and restores its offsets.
    This mode is separate from the stationary horizontal layout waiver.
    This is programmatic geometric reachability, not a user-input or arbitrary
    nested-clip/occlusion proof.
    """
    if type(page_vertical) is not bool or (page_vertical and selectors is None):
        raise ValueError("page_vertical must be boolean and needs declared targets")
    if type(require_scroll) is not bool:
        raise ValueError("require_scroll must be boolean")
    if selectors is not None and (
            not isinstance(selectors, (list, tuple)) or not selectors
            or not all(isinstance(s, str) and s.strip() for s in selectors)
            or len(set(selectors)) != len(selectors)):
        raise ValueError("scroll targets need distinct, nonempty CSS selectors")
    receipt = locator.evaluate("""(e, cfg) => {
        const de = document.documentElement, r = e.getBoundingClientRect();
        const style = getComputedStyle(e), width = e.clientWidth, extent = e.scrollWidth;
        const viewport = de.clientWidth, documentWidth = de.scrollWidth;
        const offset = e.scrollLeft, failed = [];
        const pageBefore = {x:window.scrollX,y:window.scrollY};
        const overflow = style.overflowX, overflowY = style.overflowY;
        const height = e.clientHeight, verticalExtent = e.scrollHeight;
        const visible = r.width > 0 && r.height > 0 &&
            e.checkVisibility({opacityProperty:true, visibilityProperty:true});
        if (!visible) failed.push('invisible');
        if (width <= 0 || height <= 0) failed.push('empty_scrollport');
        if (r.left < -.5 || r.right > viewport + .5) failed.push('outside_horizontal');
        if (documentWidth > viewport + .5) failed.push('horizontal_overflow');
        if (!['auto', 'scroll'].includes(overflow)) failed.push('not_local_scroller');
        if (['hidden', 'clip'].includes(overflowY) && verticalExtent > height + .5)
            failed.push('vertical_clipping');
        const needsScroll = extent > width + .5;
        if (cfg.required && !needsScroll) failed.push('missing_scroll_extent');
        const canScroll = needsScroll && ['auto', 'scroll'].includes(overflow);
        const rect = r => ({x:r.x, y:r.y, width:r.width, height:r.height});
        const client = () => {
            const b = e.getBoundingClientRect();
            return {x:b.left + e.clientLeft, y:b.top + e.clientTop,
                width:e.clientWidth, height:e.clientHeight};
        };
        const targets = [];
        // Capture all original boxes before changing the local scroll position.
        // The policy evaluator can then bind a separate layout receipt to this
        // geometry instead of accepting an unrelated successful scroll result.
        const selected = (cfg.selectors ?? []).map(selector => {
            try {
                const nodes = e.querySelectorAll(selector);
                return {selector, count:nodes.length, target:nodes.length === 1 ? nodes[0] : null,
                    initial_box:nodes.length === 1 ? rect(nodes[0].getBoundingClientRect()) : null};
            } catch (_) {
                return {selector, count:null, target:null, initial_box:null};
            }
        });
        let moved = false, restored = true;
        try {
            if (canScroll) {
                e.scrollTo({left: extent, behavior: 'instant'});
                const positive = e.scrollLeft;
                e.scrollTo({left: -extent, behavior: 'instant'});
                const negative = e.scrollLeft;
                moved = Math.abs(positive - negative) > .5;
                e.scrollTo({left: offset, behavior: 'instant'});
            }
            for (const {selector, count, target, initial_box} of selected) {
                if (count !== 1) {
                    targets.push({selector, count});
                    continue;
                }
                const initial = target.getBoundingClientRect(), region = client();
                if (canScroll && (initial.left < region.x - .5 ||
                        initial.right > region.x + region.width + .5)) {
                    // Move only the declared scroller, not its page or ancestors.
                    e.scrollBy({left: initial.left + initial.width / 2 -
                        (region.x + region.width / 2), behavior:'instant'});
                }
                if (cfg.pageVertical) {
                    const b = target.getBoundingClientRect();
                    if (b.top < -.5 || b.bottom > innerHeight + .5) {
                        // Only the top-level document may move vertically;
                        // do not silently scroll a different local ancestor.
                        window.scrollBy({top:b.top + b.height/2 - innerHeight/2,
                            left:0, behavior:'instant'});
                    }
                    if (Math.abs(window.scrollX - pageBefore.x) > .5)
                        failed.push('document_horizontal_scroll:' + selector);
                }
                targets.push({selector, count:1, initial_box, box:rect(target.getBoundingClientRect()),
                    wrapper:client(), viewport:{x:0,y:0,width:innerWidth,height:innerHeight},
                    offset:e.scrollLeft,
                    ...(cfg.pageVertical ? {page_offset:{x:window.scrollX,y:window.scrollY}} : {}),
                    visible:target.checkVisibility({opacityProperty:true, visibilityProperty:true})});
            }
        } finally {
            if (canScroll) e.scrollTo({left: offset, behavior: 'instant'});
            if (cfg.pageVertical) window.scrollTo({left:pageBefore.x,top:pageBefore.y,behavior:'instant'});
            restored = Math.abs(e.scrollLeft - offset) <= .5;
        }
        const pageAfter = {x:window.scrollX,y:window.scrollY};
        const pageRestored = Math.abs(pageAfter.x-pageBefore.x) <= .5 &&
            Math.abs(pageAfter.y-pageBefore.y) <= .5;
        if (cfg.pageVertical && !pageRestored) failed.push('page_scroll_not_restored');
        if (canScroll && !moved) failed.push('unreachable_scroll_extent');
        if (!restored) failed.push('scroll_not_restored');
        return {ok: failed.length === 0, failed, width, extent, offset, overflow,
            height, vertical_extent:verticalExtent, overflow_y:overflowY,
            documentWidth, viewport, visible, moved, restored,
            bounds: {left:r.left, right:r.right},
            ...(cfg.pageVertical ? {page_vertical:true,page_before:pageBefore,
                page_after:pageAfter,page_restored:pageRestored} : {}),
            ...(cfg.selectors === null ? {} : {targets})};
    }""", {"required": require_scroll, "selectors": None if selectors is None else list(selectors),
           "pageVertical": page_vertical})
    if selectors is not None:
        # Reuse the canonical finite-positive rectangle predicate for each raw
        # observation. No timed layout resampling or per-target browser calls.
        if [row["selector"] for row in receipt["targets"]] != list(selectors):
            receipt["failed"].append("incomplete_targets")
        for row in receipt["targets"]:
            failed = _scroll_target_failures(row)
            row["failed"] = failed
            receipt["failed"].extend(f"{reason}:{row['selector']}" for reason in failed)
        receipt["ok"] = not receipt["failed"]
    return receipt

def _scroll_target_failures(row):
    if row.get("count") is None:
        return ["invalid_selector"]
    if type(row["count"]) is not int or row["count"] != 1:
        return ["missing_or_ambiguous"]
    failed = []
    if row.get("visible") is not True:
        failed.append("invisible")
    if not _finite_number(row.get("offset")):
        failed.append("invalid_offset")
    if not _positive_box(row.get("initial_box")):
        failed.append("invalid_initial_box")
    if not contains_box(row.get("wrapper"), row.get("box")):
        failed.append("outside_local")
    if not contains_box(row.get("viewport"), row.get("box")):
        failed.append("outside_viewport")
    return failed


LAYOUT_JS = r"""cfg => {
  const failed = [], boxes = [], overlaps = [], unmatched = [], occlusions = [];
  const rectBox = r => ({x:r.x, y:r.y, width:r.width, height:r.height});
  const elements = new Map();
  const de = document.documentElement;
  if (de.scrollWidth > de.clientWidth + .5) failed.push('horizontal_overflow');
  for (const selector of cfg.elements) {
    let found;
    try { found = document.querySelectorAll(selector); }
    catch (error) {
      failed.push('invalid_selector:' + selector);
      unmatched.push({selector, count: null, error: String(error)});
      continue;
    }
    if (found.length !== 1) {
      failed.push('missing_or_ambiguous:' + selector);
      unmatched.push({selector, count: found.length});
      continue;
    }
    const e = found[0], r = e.getBoundingClientRect(), style = getComputedStyle(e);
    elements.set(selector, e);
    // CSSOM View checkVisibility includes opacity:0 on flat-tree ancestors.
    // Flutter accessibility labels intentionally need not be painted.
    if (r.width <= 0 || r.height <= 0 || style.visibility === 'hidden' || style.display === 'none' ||
        (!cfg.flutter_semantics && !e.checkVisibility({opacityProperty:true, visibilityProperty:true})))
      failed.push('invisible:' + selector);
    if (r.left < -.5 || r.right > innerWidth + .5 || r.top < -.5 || r.bottom > innerHeight + .5)
      failed.push('outside:' + selector);
    // Invisible Flutter accessibility labels do not share painted glyph geometry.
    // SVG graphics have no CSS layout/scroll box of their own: their CSSOM
    // scrollWidth and clientWidth can use incompatible measurements when scaled.
    // Only the outer SVG has a CSS viewport box. Nested SVG bounding boxes
    // describe their graphics, so retain the existing check for those owners.
    if (!cfg.flutter_semantics) {
      let clipped = false;
      const viewport = e.ownerSVGElement;
      if (e instanceof SVGGraphicsElement && viewport && !viewport.ownerSVGElement && !(e instanceof SVGSVGElement)) {
        const v = viewport.getBoundingClientRect(), clip = getComputedStyle(viewport);
        clipped = (clip.overflowX !== 'visible' && (r.left < v.left - .5 || r.right > v.right + .5)) ||
                  (clip.overflowY !== 'visible' && (r.top < v.top - .5 || r.bottom > v.bottom + .5));
      } else {
        clipped = e.scrollWidth > e.clientWidth + .5;
        // Hidden vertical overflow is clipping, not an intentional vertical
        // scrollbar. Do not apply HTML scroll-box metrics to SVG graphics.
        if (!(e instanceof SVGElement) && ['hidden', 'clip'].includes(style.overflowY))
          clipped ||= e.scrollHeight > e.clientHeight + .5;
      }
      if (clipped) failed.push('clipped:' + selector);
    }
    boxes.push({selector, x:r.x, y:r.y, width:r.width, height:r.height});
  }
  for (let i=0;i<boxes.length;i++) for(let j=i+1;j<boxes.length;j++) {
    const a=boxes[i], b=boxes[j];
    const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
    const width = Math.min(a.x+a.width, b.x+b.width) - x;
    const height = Math.min(a.y+a.height, b.y+b.height) - y;
    if (width > .5 && height > .5) {
      failed.push('overlap:' + a.selector + ':' + b.selector);
      overlaps.push({selectors:[a.selector, b.selector], x, y, width, height});
    }
  }
  for (const selector of cfg.targets) {
    const e=elements.get(selector);
    if (!e) continue;
    if (cfg.flutter_semantics) continue;
    const r = e.getBoundingClientRect(), blocked = [];
    // Keep the original platform adapter's centre check. The frame checkpoint uses
    // Portfolio #321's six-point grid; it deliberately samples, not scans, the control.
    const points = cfg.six_points
      ? [.15, .5, .85].flatMap(x => [.25, .75].map(y => [x, y])) : [[.5, .5]];
    const region = cfg.hit_regions && Object.hasOwn(cfg.hit_regions, selector)
      ? cfg.hit_regions[selector] : null;
    const [rx, ry, rw, rh] = region ?? [0, 0, 1, 1];
    const left = r.x + r.width * rx, top = r.y + r.height * ry;
    const right = left + r.width * rw, bottom = top + r.height * rh;
    for (const [fx, fy] of points) {
      // Probe the same integer CSS pixels in every engine (FRACTIONAL_HIT_COORDINATES).
      // Preserve the original grid unless the caller declared a required hit region.
      const x = Math.max(region ? Math.ceil(left) : -Infinity, Math.floor(left + r.width * rw * fx));
      const y = Math.max(region ? Math.ceil(top) : -Infinity, Math.floor(top + r.height * rh * fy));
      const outside = region && (x >= right || y >= bottom);
      const hit = document.elementFromPoint(x, y);
      if (outside || !e.contains(hit)) blocked.push({x, y, blocker: hit && (hit.id ? '#' + hit.id : hit.localName),
        blocker_box: hit ? rectBox(hit.getBoundingClientRect()) : null,
        ...(outside ? {outside_region: true} : {})});
    }
    if (blocked.length) {
      failed.push('occluded:' + selector);
      occlusions.push({selector, box: rectBox(r), blocked});
    }
  }
  return {ok:failed.length===0, failed, boxes, overlaps, unmatched, occlusions};
}"""


# Keep the first geometry for each failure, even when the page recovers before the screenshot.
# A separate wall-clock timer bounds a paused/throttled rAF stream; an incomplete window fails.
FRAME_LAYOUT_JS = """cfg => new Promise((resolve, reject) => {
  const inspect = (""" + LAYOUT_JS + """);
  const witnesses = new Map(), start = performance.now();
  let first, last, frame = 0, firstAt, lastAt, maxGap = 0, pending = 0, finished = false;
  const stop = () => { clearTimeout(timer); cancelAnimationFrame(pending); };
  const finish = complete => {
    if (finished) return;
    finished = true;
    stop();
    const ended = performance.now(), elapsed_ms = ended - start;
    maxGap = Math.max(maxGap, ended - (lastAt ?? start));
    if (!complete) witnesses.set('sampling_timeout', {
      reason: 'sampling_timeout', frame, last_frame: frame, elapsed_ms, last_elapsed_ms: elapsed_ms,
      affected_frames: 0, boxes: [], overlaps: [], occlusions: [], shifts: [], unmatched: []});
    const events = [...witnesses.values()];
    resolve({ok: complete && !events.length, complete, failed: [...witnesses.keys()],
      selectors: cfg.elements, targets: cfg.targets, duration_ms: cfg.duration_ms,
      reference: cfg.reference, flutter_semantics: cfg.flutter_semantics,
      ...(cfg.hit_regions ? {hit_regions: cfg.hit_regions} : {}),
      frames: frame, elapsed_ms, sampled_ms: frame ? lastAt - firstAt : 0,
      first_frame_ms: frame ? firstAt - start : null, max_frame_gap_ms: maxGap,
      events, boxes: first?.boxes ?? [], final_boxes: last?.boxes ?? [],
      overlaps: events.flatMap(e => e.overlaps), unmatched: events.flatMap(e => e.unmatched),
      occlusions: events.flatMap(e => e.occlusions), shifts: events.flatMap(e => e.shifts)});
  };
  // The observation window starts at its first sampled frame, not invocation.
  // Bound startup separately, then allow the requested sample window and the
  // same one-second watchdog slack. Neither a missing nor stalled stream passes.
  let timer;
  const watchUntil = deadline => {
    const check = () => {
      if (finished) return;
      const remaining = deadline - performance.now();
      if (remaining > 0) timer = setTimeout(check, Math.ceil(remaining));
      else finish(false);
    };
    timer = setTimeout(check, Math.max(0, Math.ceil(deadline - performance.now())));
  };
  watchUntil(start + 1000);
  const sampleFrame = () => {
    if (finished) return;
    try {
      const now = performance.now(), elapsed_ms = now - start;
      maxGap = Math.max(maxGap, now - (lastAt ?? start));
      if (firstAt === undefined) {
        firstAt = now;
        clearTimeout(timer);
        watchUntil(firstAt + cfg.duration_ms + 1000);
      }
      lastAt = now;
      frame++;
      const sample = inspect(cfg);
      first ??= sample;
      last = sample;
      const baseline = cfg.reference ?? first.boxes;
      const shifts = [];
      for (const box of sample.boxes) {
        const expected = baseline.find(b => b.selector === box.selector);
        if (expected && ['x', 'y', 'width', 'height'].some(k => Math.abs(box[k] - expected[k]) > 1)) {
          sample.failed.push('shift:' + box.selector);
          shifts.push({expected, actual: box});
        }
      }
      for (const reason of sample.failed) {
        if (!witnesses.has(reason)) witnesses.set(reason, {reason, frame, elapsed_ms, affected_frames: 0,
          boxes: sample.boxes,
          overlaps: sample.overlaps.filter(o => reason === 'overlap:' + o.selectors.join(':')),
          occlusions: sample.occlusions.filter(o => reason === 'occluded:' + o.selector),
          shifts: shifts.filter(s => reason === 'shift:' + s.actual.selector),
          unmatched: sample.unmatched.filter(u => reason === 'missing_or_ambiguous:' + u.selector ||
                                                 reason === 'invalid_selector:' + u.selector)});
        const event = witnesses.get(reason);
        event.last_frame = frame;
        event.last_elapsed_ms = elapsed_ms;
        event.affected_frames++;
      }
      if (now - firstAt >= cfg.duration_ms) finish(true);
      else pending = requestAnimationFrame(sampleFrame);
    } catch (error) { finished = true; stop(); reject(error); }
  };
  pending = requestAnimationFrame(sampleFrame);
})"""


def layout_options(value) -> dict:
    """Validate the short selector list or an explicit evidence-plan checkpoint."""
    value = {"selectors": value} if isinstance(value, (list, tuple)) else value
    if not isinstance(value, dict) or set(value) - {"selectors", "targets", "duration_ms", "reference", "flutter_semantics", "hit_regions"}:
        raise ValueError("layout takes selectors, targets, duration_ms, reference, flutter_semantics and hit_regions")
    selectors = value.get("selectors")
    if (not isinstance(selectors, (list, tuple)) or not selectors
            or not all(isinstance(s, str) and s.strip() for s in selectors) or len(set(selectors)) != len(selectors)):
        raise ValueError("layout needs distinct, nonempty CSS selectors")
    # Failure events are keyed by the existing colon-joined pair label.
    # Distinct pairs must never share a label, even with valid CSS pseudos.
    # Reject an ambiguous plan before any sampling, without changing labels.
    if any(":" in selector for selector in selectors):
        reasons = set()
        for i, left in enumerate(selectors):
            for right in selectors[i + 1:]:
                reason = left + ":" + right
                if reason in reasons:
                    raise ValueError("layout selectors produce ambiguous overlap reason: " + reason)
                reasons.add(reason)
    targets = value.get("targets", selectors)
    if (not isinstance(targets, (list, tuple)) or not all(isinstance(s, str) and s in selectors for s in targets)
            or len(set(targets)) != len(targets)):
        raise ValueError("layout targets must be distinct selectors from selectors")
    duration_ms = value.get("duration_ms", 250)
    if type(duration_ms) is not int or not 0 < duration_ms <= 60000:
        raise ValueError("duration_ms must be an integer from 1 to 60000")
    reference = value.get("reference")
    if reference is not None:
        if not isinstance(reference, list):
            raise ValueError("layout reference must be a list of selector boxes")
        seen = set()
        for box in reference:
            if (not _positive_box(box) or not isinstance(box.get("selector"), str)
                    or not box["selector"].strip() or box["selector"] in seen):
                raise ValueError("layout reference needs unique selector boxes with finite coordinates and positive dimensions")
            seen.add(box["selector"])
        if not set(selectors) <= seen:
            raise ValueError("layout reference must include every selected element")
    flutter_semantics = value.get("flutter_semantics", False)
    if type(flutter_semantics) is not bool:
        raise ValueError("flutter_semantics must be true or false")
    regions = value.get("hit_regions", {})
    if (not isinstance(regions, dict) or (regions and flutter_semantics)
            or not set(regions) <= set(targets)):
        raise ValueError("hit_regions must map declared hit targets in painted DOM")
    for region in regions.values():
        if (not isinstance(region, (list, tuple)) or len(region) != 4
                or not all(type(n) in (int, float) and 0 <= n <= 1 for n in region)
                or region[2] <= 0 or region[3] <= 0
                or region[0] + region[2] > 1 or region[1] + region[3] > 1):
            raise ValueError("hit_regions need positive normalized [x, y, width, height] inside the target")
    return {"selectors": list(selectors), "targets": list(targets), "duration_ms": duration_ms,
            "reference": reference, "flutter_semantics": flutter_semantics,
            **({"hit_regions": {key: list(region) for key, region in regions.items()}} if regions else {})}


def layout_checkpoint(page, selectors, *, duration_ms=250, reference=None, targets=None, flutter_semantics=False,
                      hit_regions=None):
    """Sample animation frames for a bounded window; keep the first witness of every failure.

    Targets default to all selectors; an explicit empty list requests geometry checks only.
    Reference boxes are optional, at the same viewport, and must cover every selector;
    extra boxes allow reuse of a larger earlier checkpoint. This grid does not cover every pixel.
    Optional hit_regions maps target selectors to normalized [x, y, width, height].
    The same six points must hit within each declared region; full-box geometry is unchanged.
    """
    options = layout_options({"selectors": selectors, "duration_ms": duration_ms, "reference": reference,
                              "targets": selectors if targets is None else targets, "flutter_semantics": flutter_semantics,
                              "hit_regions": {} if hit_regions is None else hit_regions})
    return page.evaluate(FRAME_LAYOUT_JS, {**options, "elements": options["selectors"], "six_points": True})


def view_audit_checkpoint(page, view_selector, expected_id, *, ready_attribute=None, scroll_selectors=()):
    """Observe one joined view after the caller's existing route-ready wait.

    The caller declares the view set, the expected ID and optional readiness marker.
    Observations are scoped to the active view, not detached templates or hidden
    siblings. No navigation, new wait or screenshot. Only identity/readiness has an
    automatic verdict; text, images and scroll extents are evidence for app policy.
    No image URLs, text, input values or manuscript contents are returned.
    """
    if not isinstance(view_selector, str) or not view_selector.strip():
        raise ValueError("view_selector must be a nonempty CSS selector")
    if not isinstance(expected_id, str) or not expected_id.strip():
        raise ValueError("expected_id must be nonempty")
    if ready_attribute is not None and (
            not isinstance(ready_attribute, str) or not ready_attribute.strip()
            or any(c.isspace() for c in ready_attribute)):
        raise ValueError("ready_attribute must be an attribute name")
    if (not isinstance(scroll_selectors, (list, tuple))
            or not all(isinstance(s, str) and s.strip() for s in scroll_selectors)
            or len(set(scroll_selectors)) != len(scroll_selectors)):
        raise ValueError("scroll_selectors must be distinct nonempty selectors")
    return page.evaluate(r"""cfg => {
        const all = [...document.querySelectorAll(cfg.view_selector)];
        const matches = all.filter(e => e.id === cfg.expected_id);
        const visible = e => {
            const r = e.getBoundingClientRect();
            return r.width > 0 && r.height > 0 &&
                (e.checkVisibility ? e.checkVisibility({opacityProperty:true, visibilityProperty:true}) :
                    !e.closest('[hidden]') && getComputedStyle(e).visibility === 'visible');
        };
        const active = all.filter(visible);
        const root = matches.length === 1 ? matches[0] : null;
        const ready = root && cfg.ready_attribute ? root.hasAttribute(cfg.ready_attribute) : null;
        const viewport = {width:document.documentElement.clientWidth,
            scroll_width:document.documentElement.scrollWidth, height:document.documentElement.clientHeight};
        const result = {schema:'btk-view-audit/1', expected_id:cfg.expected_id,
            matched:matches.length, active_ids:active.map(e => e.id), ready,
            ok:!!root && active.length === 1 && active[0] === root &&
                !root.closest('[inert]') && (cfg.ready_attribute === null || ready === true),
            viewport, horizontal_overflow:viewport.scroll_width > viewport.width + .5,
            observed:false, images:null, headings:null, markup:null, scrollboxes:[]};
        if (!root || !active.includes(root)) return result;
        result.observed = true;
        const images = {loaded:0, pending:0, broken:0, empty:0, hidden:0};
        for (const im of root.querySelectorAll('img')) {
            if (!visible(im)) { images.hidden++; continue; }
            const source = im.currentSrc || (im.getAttribute('src') || '').trim() ||
                (im.getAttribute('srcset') || '').trim();
            if (!source) images.empty++;
            else if (!im.complete) images.pending++;
            else if (im.naturalWidth === 0) images.broken++;
            else images.loaded++;
        }
        result.images = images;
        const heads = [...root.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(visible);
        const counts = new Map();
        for (const h of heads) {
            const label = h.innerText.trim().replace(/\s+/g, ' ');
            if (label) counts.set(label, (counts.get(label) || 0) + 1);
        }
        result.headings = {count:heads.length, h1:heads.filter(e=>e.tagName==='H1').length,
            duplicate_titles:[...counts.values()].filter(n=>n>1).length};
        const markup = {math_candidates:0, backtick_candidates:0};
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let t; (t=walker.nextNode());) {
            const parent=t.parentElement, content=t.nodeValue || '';
            if (!content.trim() || !parent ||
                parent.closest('pre,code,kbd,samp,script,style,textarea,input,math,[contenteditable]') ||
                !visible(parent)) continue;
            if (/\\(?:\(|\[|frac\{)|\$\$/.test(content)) markup.math_candidates++;
            if (/`[^\n`]+`/.test(content)) markup.backtick_candidates++;
        }
        result.markup=markup;
        for (const selector of cfg.scroll_selectors) {
            const nodes=[...root.querySelectorAll(selector)];
            const boxes=nodes.filter(visible).map(e=>{
                const overflow=getComputedStyle(e).overflowX;
                const client=e.clientWidth, extent=e.scrollWidth;
                const kind=extent<=client+.5?'fits':
                    ['auto','scroll'].includes(overflow)?'local_scroll':
                    ['hidden','clip'].includes(overflow)?'clipped':'uncontained';
                return {id:e.id,client_width:client,scroll_width:extent,overflow,kind};
            });
            result.scrollboxes.push({selector,matched:nodes.length,hidden:nodes.length-boxes.length,boxes});
        }
        return result;
    }""", {"view_selector": view_selector, "expected_id": expected_id,
           "ready_attribute": ready_attribute, "scroll_selectors": list(scroll_selectors)})


def _overlap_matches_event(witness, event):
    """Bind a permitted pair to its observed intersection in the same frame."""
    boxes = event.get("boxes")
    if not isinstance(boxes, list) or not all(isinstance(box, dict) for box in boxes):
        return False
    pair = []
    for selector in witness["selectors"]:
        matches = [box for box in boxes if box.get("selector") == selector]
        if len(matches) != 1 or not _positive_box(matches[0]):
            return False
        pair.append(matches[0])
    intersection = _box_intersection(*pair)
    return (intersection["width"] > .5 and intersection["height"] > .5
            and all(math.isclose(witness[key], value, rel_tol=0, abs_tol=1e-6)
                    for key, value in intersection.items()))


def evaluate_layout_checkpoint(receipt, *, allow_overlap=False, within=None, local_scroll=None,
                               expected_layout=None) -> dict:
    """Apply an overlap acceptance policy to an existing layout checkpoint.

    False rejects overlap, True allows every witnessed pair (e.g. graph labels),
    or pass a sequence of pairs of declared selectors to allow only those pairs.
    The receipt is never mutated; accepted overlaps retain their original
    witnesses. Incomplete sampling, missing elements and all other failures
    still fail, including occlusion when hit testing is requested.

    expected_layout optionally binds the receipt's declared selectors, hit
    targets, duration, hit regions, reference and Flutter mode to an independent
    layout_options plan. Reference order is immaterial. It checks declarations,
    not authenticity. Older receipts without reference and mode cannot be bound.

    within maps names to observed stationary screen-space container boxes:
    require every selected box at both endpoints and each recorded event to fit.
    local_scroll can accept only horizontal viewport displacement with a successful
    horizontal_scroll_checkpoint of the same selectors and original geometry.
    Reached targets must retain their original vertical position and dimensions
    within .5 CSS pixels. Both observations must be from the same unchanged
    page and scroll position;
    this composes geometric evidence, not continuous ancestor clipping or input.
    """
    if type(allow_overlap) is not bool and not isinstance(allow_overlap, (list, tuple)):
        raise ValueError("allow_overlap must be a boolean or a sequence of selector pairs")
    if (not isinstance(receipt, dict)
            or type(receipt.get("complete")) is not bool
            or type(receipt.get("ok")) is not bool
            or not isinstance(receipt.get("failed"), list)
            or not all(isinstance(reason, str) and reason for reason in receipt["failed"])
            or not isinstance(receipt.get("events"), list)
            or not all(isinstance(event, dict) for event in receipt["events"])
            or not isinstance(receipt.get("overlaps"), list)
            or not all(isinstance(event.get("overlaps"), list) for event in receipt["events"])
            or not isinstance(receipt.get("final_boxes"), list)
            or not all(isinstance(box, dict) and isinstance(box.get("selector"), str)
                       for box in receipt["final_boxes"])
            or not isinstance(receipt.get("selectors"), list)
            or not receipt["selectors"]
            or not all(isinstance(selector, str) and selector.strip() for selector in receipt["selectors"])
            or len(set(receipt["selectors"])) != len(receipt["selectors"])
            or type(receipt.get("frames")) is not int or receipt["frames"] < 0
            or not isinstance(receipt.get("boxes"), list)
            or not all(isinstance(box, dict) and isinstance(box.get("selector"), str)
                       for box in receipt["boxes"])):
        raise ValueError("expected a layout checkpoint receipt")
    failed = receipt["failed"]
    if (len(failed) != len(set(failed))
            or [event.get("reason") for event in receipt["events"]] != failed
            or receipt["overlaps"] != [w for event in receipt["events"] for w in event["overlaps"]]
            or receipt["ok"] != (receipt["complete"] and not failed)
            or (receipt["complete"] and receipt["frames"] == 0)):
        raise ValueError("inconsistent layout checkpoint receipt")
    # Native receipts retain auxiliary evidence both globally and per event.
    # A removed failure cannot be hidden by editing only failed/events/ok.
    native = any(key in receipt for key in (
        "targets", "hit_regions", "duration_ms", "elapsed_ms", "sampled_ms",
        "first_frame_ms", "max_frame_gap_ms", "reference", "flutter_semantics",
    ))
    for field in ("occlusions", "shifts", "unmatched"):
        if (native or field in receipt
                or any(field in event for event in receipt["events"])):
            if (not isinstance(receipt.get(field), list)
                    or not all(isinstance(event.get(field), list) for event in receipt["events"])
                    or receipt[field] != [w for event in receipt["events"] for w in event[field]]):
                raise ValueError(f"inconsistent layout checkpoint {field} evidence")
            # Native overlap/outside events carry only their own failure witness.
            # Moving an auxiliary failure into a waivable event must not hide it.
            if any(event[field] and event["reason"].startswith(("overlap:", "outside:"))
                   for event in receipt["events"]):
                raise ValueError(f"inconsistent layout checkpoint {field} event reason")
    if native and receipt["complete"]:
        # The producer completes only after the requested rAF sampling window.
        # A complete flag cannot replace missing or contradictory timing evidence.
        duration = receipt.get("duration_ms")
        elapsed = receipt.get("elapsed_ms")
        sampled = receipt.get("sampled_ms")
        first = receipt.get("first_frame_ms")
        gap = receipt.get("max_frame_gap_ms")
        if (type(duration) is not int or not 0 < duration <= 60000
                or not all(type(value) in (int, float) and 0 <= value <= sys.float_info.max
                           for value in (elapsed, sampled, first, gap))
                or not 2 <= receipt["frames"] <= 2**53 - 1
                or sampled < duration or sampled > elapsed
                or first + sampled > elapsed + 1e-6 or gap <= 0):
            raise ValueError("inconsistent layout checkpoint sampling window")
        # The producer includes time before the first and after the last frame.
        # Interior gaps sum to sampled; their maximum is at least their mean.
        trailing = elapsed - (first + sampled)
        lower = max(first, trailing, sampled / (receipt["frames"] - 1))
        upper = max(first, trailing, sampled)
        if not lower - 1e-6 <= gap <= upper + 1e-6:
            raise ValueError("inconsistent layout checkpoint sampling window")
        # A waivable failure must still belong to the sampled frame window.
        # Every event shares the same producer clock and frame numbering.
        frame_times = {1: first, receipt["frames"]: first + sampled}
        for event in receipt["events"]:
            start, end, count = (event.get(key) for key in ("frame", "last_frame", "affected_frames"))
            at, last_at = event.get("elapsed_ms"), event.get("last_elapsed_ms")
            if (not all(type(value) is int for value in (start, end, count))
                    or not 1 <= start <= end <= receipt["frames"]
                    or not (1 if start == end else 2) <= count <= end - start + 1
                    or not all(_finite_number(value) for value in (at, last_at))
                    or not first <= at <= last_at <= first + sampled + 1e-6
                    or (start == end and at != last_at)):
                raise ValueError("inconsistent layout checkpoint event window")
            for index, timestamp in ((start, at), (end, last_at)):
                if not math.isclose(frame_times.setdefault(index, timestamp), timestamp,
                                    rel_tol=0, abs_tol=1e-6):
                    raise ValueError("inconsistent layout checkpoint event window")
        ordered = sorted(frame_times.items())
        # Between two known frames, the elapsed span is split among exactly
        # their index difference in gaps. No fixed frame rate is assumed.
        max_span = max(first, trailing)
        for (i, at), (j, later) in zip(ordered, ordered[1:]):
            span = later - at
            if span < -1e-6 or span / (j - i) > gap + 1e-6:
                raise ValueError("inconsistent layout checkpoint event window")
            max_span = max(max_span, span)
        if gap > max_span + 1e-6:
            raise ValueError("inconsistent layout checkpoint event window")
    if (native and receipt["complete"]) or "hit_regions" in receipt or expected_layout is not None:
        # Native receipts always declare the actual hit-test targets, even
        # when no custom regions were requested. Reuse the plan validator.
        if not isinstance(receipt.get("targets"), list):
            raise ValueError("layout checkpoint targets must be a list")
        if (expected_layout is not None or "reference" in receipt or "flutter_semantics" in receipt
                ) and not {"reference", "flutter_semantics"} <= receipt.keys():
            raise ValueError("layout checkpoint has an unrecorded reference or Flutter mode")
        actual = layout_options({key: receipt[key] for key in
                                 ("selectors", "targets", "duration_ms", "reference",
                                  "flutter_semantics", "hit_regions") if key in receipt})
    if expected_layout is not None:
        expected = layout_options(expected_layout)
        # Reference order is not used by the observer: each selector is unique.
        if (actual["selectors"] != expected["selectors"]
                or set(actual["targets"]) != set(expected["targets"])
                or type(receipt.get("duration_ms")) is not int
                or actual["duration_ms"] != expected["duration_ms"]
                or actual.get("hit_regions", {}) != expected.get("hit_regions", {})
                or actual["flutter_semantics"] != expected["flutter_semantics"]
                or {box["selector"]: box for box in actual["reference"] or []}
                   != {box["selector"]: box for box in expected["reference"] or []}):
            raise ValueError("layout checkpoint declarations differ from expected_layout")
    pairs = set()
    allow_all = allow_overlap is True
    if type(allow_overlap) is not bool:
        for pair in allow_overlap:
            if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                    or not all(isinstance(s, str) and s in receipt["selectors"] for s in pair)
                    or pair[0] == pair[1]):
                raise ValueError("allow_overlap pairs must contain two distinct declared selectors")
            key = tuple(sorted(pair))
            if key in pairs:
                raise ValueError("allow_overlap pairs must be unique")
            pairs.add(key)
        allow_overlap = [list(pair) for pair in sorted(pairs)]
    if within is not None and (
            not isinstance(within, dict) or not within
            or not all(isinstance(name, str) and name.strip() and _positive_box(box)
                       for name, box in within.items())):
        raise ValueError("within needs named finite positive container boxes")
    if local_scroll is not None and within is None:
        raise ValueError("local_scroll needs explicit containing geometry via within")
    observations = [receipt["boxes"], receipt["final_boxes"],
                    *(event.get("boxes", []) for event in receipt["events"])]
    scroll_rows = {}
    scroll_valid = False
    scroll_moved = False
    if local_scroll is not None:
        if not isinstance(local_scroll, dict) or type(local_scroll.get("ok")) is not bool:
            raise ValueError("expected a local scroll checkpoint receipt")
        if local_scroll.get("page_vertical") is not None:
            raise ValueError("local_scroll policy needs stationary horizontal evidence, not page_vertical")
        rows = local_scroll.get("targets")
        if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
                or [row.get("selector") for row in rows] != receipt["selectors"]):
            raise ValueError("local_scroll must cover the same declared selectors")
        if local_scroll["ok"]:
            # Recheck the actual witness rather than trusting an ok flag.
            bounds = local_scroll.get("bounds")
            if (not isinstance(bounds, dict)
                    or not all(_finite_number(bounds.get(key)) for key in ("left", "right"))
                    or bounds["right"] <= bounds["left"]
                    or local_scroll.get("failed") != [] or local_scroll.get("restored") is not True
                    or local_scroll.get("visible") is not True
                    or local_scroll.get("overflow") not in ("auto", "scroll")
                    or local_scroll.get("overflow_y") not in ("auto", "scroll", "visible", "hidden", "clip")
                    or type(local_scroll.get("moved")) is not bool
                    or not all(_finite_number(local_scroll.get(key))
                               for key in ("width", "extent", "documentWidth", "viewport", "offset",
                                           "height", "vertical_extent"))
                    # CSSOM client/scroll dimensions are nonnegative integers;
                    # DOMRect coordinates and scroll offsets may be fractional.
                    or any(local_scroll[key] < 0 or local_scroll[key] % 1
                           for key in ("width", "extent", "documentWidth", "viewport",
                                       "height", "vertical_extent"))
                    or local_scroll["height"] <= 0
                    or local_scroll["vertical_extent"] < local_scroll["height"]
                    or (local_scroll["overflow_y"] in ("hidden", "clip")
                        and local_scroll["vertical_extent"] > local_scroll["height"] + .5)
                    or local_scroll["width"] <= 0
                    or local_scroll["extent"] < local_scroll["width"]
                    or local_scroll["moved"] != (local_scroll["extent"] > local_scroll["width"] + .5)
                    or local_scroll["viewport"] <= 0
                    or local_scroll["documentWidth"] > local_scroll["viewport"] + .5
                    or bounds["left"] < -.5 or bounds["right"] > local_scroll["viewport"] + .5
                    or any(row.get("failed") != [] or _scroll_target_failures(row)
                           or row["wrapper"]["x"] < bounds["left"] - .5
                           or row["wrapper"]["x"] + row["wrapper"]["width"] > bounds["right"] + .5
                           or row["wrapper"]["width"] != local_scroll["width"]
                           or row["wrapper"]["height"] != local_scroll["height"]
                           # The stationary observer records one viewport at (0, 0).
                           # Per-target substitutions must not widen or shift that viewport.
                           or row["viewport"]["x"] != 0 or row["viewport"]["y"] != 0
                           or row["viewport"]["width"] % 1 or row["viewport"]["height"] % 1
                           or row["viewport"] != rows[0]["viewport"] for row in rows)):
                raise ValueError("inconsistent successful local scroll receipt")
            # scrollWidth/clientWidth are rounded CSS pixels. Allow one pixel
            # for rounding, and either sign for LTR/RTL scroll coordinates.
            max_offset = local_scroll["extent"] - local_scroll["width"] + 1
            if (abs(local_scroll["offset"]) > max_offset
                    or any(abs(row["offset"]) > max_offset for row in rows)):
                raise ValueError("inconsistent successful local scroll receipt")
            scroll_moved = local_scroll["moved"]
            scroll_rows = {row["selector"]: row for row in rows}
            viewport = rows[0]["viewport"]
            # The stationary proof must bind every retained frame, not only
            # endpoints or the first witness of a waivable outside event.
            # A successful reach observation can describe a reflowed target.
            # It proves stationary horizontal reach only if its vertical
            # position and dimensions still match the original rectangle.
            # Do not constrain x translation: RTL, sticky and transformed
            # elements need not translate by exactly the scroll offset.
            scroll_valid = all(
                all(abs(row["box"][k] - row["initial_box"][k]) <= .5
                    for k in ("y", "width", "height"))
                for row in rows
            ) and all(
                isinstance(boxes, list) and all(_positive_box(box) for box in boxes)
                and [box.get("selector") for box in boxes] == receipt["selectors"]
                and all(all(abs(box[k] - scroll_rows[box["selector"]]["initial_box"][k]) <= .5
                            for k in ("x", "y", "width", "height"))
                        and box["y"] >= viewport["y"] - .5
                        and box["y"] + box["height"] <= viewport["y"] + viewport["height"] + .5
                        for box in boxes)
                for boxes in observations)
    accepted = []
    remaining = []
    for event in receipt["events"]:
        reason = event["reason"]
        witnesses = event.get("overlaps", [])
        # Only a reason with an actual pairwise witness can be waived.
        if ((allow_all or pairs) and reason.startswith("overlap:")
                and isinstance(witnesses, list) and witnesses
                and all(isinstance(w, dict)
                        and isinstance(w.get("selectors"), list)
                        and len(w["selectors"]) == 2
                        and all(isinstance(s, str) and s in receipt["selectors"] for s in w["selectors"])
                        and w["selectors"][0] != w["selectors"][1]
                        and _positive_box(w)
                        and _overlap_matches_event(w, event)
                        and reason == "overlap:" + ":".join(w["selectors"])
                        and (allow_all or tuple(sorted(w["selectors"])) in pairs)
                        for w in witnesses)):
            accepted.append(reason)
        elif scroll_valid and scroll_moved and reason.startswith("outside:"):
            selector = reason[len("outside:"):]
            row = scroll_rows.get(selector)
            boxes = event.get("boxes", [])
            matches = [box for box in boxes if box.get("selector") == selector]
            if row and len(matches) == 1 and _positive_box(matches[0]):
                box, viewport = matches[0], row["viewport"]
                # Vertical containment and stationarity were checked for
                # all retained frames above; the first witness must be horizontal.
                if ((box["x"] < viewport["x"] - .5 or
                     box["x"] + box["width"] > viewport["x"] + viewport["width"] + .5)
                        and all(contains_box(container, box) for container in within.values())):
                    accepted.append(reason)
                    continue
            remaining.append(reason)
        else:
            remaining.append(reason)
    if local_scroll is not None and not scroll_valid:
        remaining.append("local_scroll_unverified")
    if within is not None:
        # Include the first witness of transient failures as well as both
        # endpoints. Do not repeat browser observation to apply containment.
        for boxes in observations:
            for box in boxes:
                for name, container in within.items():
                    reason = f"outside_container:{name}:{box['selector']}"
                    if not contains_box(container, box) and reason not in remaining:
                        remaining.append(reason)
    if receipt["complete"] and not remaining:
        for key in ("boxes", "final_boxes"):
            if [box["selector"] for box in receipt[key]] != receipt["selectors"]:
                raise ValueError("passing layout needs a box for every declared selector at both endpoints")
            if not all(_positive_box(box) for box in receipt[key]):
                raise ValueError("passing layout needs finite coordinates and positive dimensions at both endpoints")
        # Waiving one failure cannot hide a missing or malformed observation
        # of a different declared element in that same recorded frame.
        for event in receipt["events"]:
            boxes = event.get("boxes")
            if (not isinstance(boxes, list)
                    or not all(_positive_box(box) for box in boxes)
                    or [box.get("selector") for box in boxes] != receipt["selectors"]):
                raise ValueError("passing layout needs complete finite positive boxes in every event")
        if "reference" in receipt:
            # Mirror the observer's component-wise 1px shift threshold, not
            # the edge-delta or containment policy. A supplied baseline may
            # permit endpoints on opposite sides of the reference.
            baseline = {box["selector"]: box for box in
                        (actual["reference"] or receipt["boxes"])}
            for boxes in (receipt["boxes"], receipt["final_boxes"],
                          *(event["boxes"] for event in receipt["events"])):
                if any(abs(box[key] - baseline[box["selector"]][key]) > 1
                       for box in boxes for key in ("x", "y", "width", "height")):
                    raise ValueError("passing layout has unreported reference shift")
        if native:
            # One producer frame has one geometry, even when multiple failure
            # events retain that frame. Compare only the observed coordinates.
            frames = {}
            observations = ((1, receipt["boxes"]),
                            (receipt["frames"], receipt["final_boxes"]),
                            *((event["frame"], event["boxes"]) for event in receipt["events"]))
            for index, boxes in observations:
                geometry = tuple(tuple(box[key] for key in ("x", "y", "width", "height"))
                                 for box in boxes)
                if frames.setdefault(index, geometry) != geometry:
                    raise ValueError("inconsistent layout checkpoint frame geometry")
            # Count each retained frame once, even if several events share it.
            # Unknown interior frames can still contain unobserved overlaps.
            positions = {selector: i for i, selector in enumerate(receipt["selectors"])}
            reported = {}
            for event in receipt["events"]:
                if not event["reason"].startswith("overlap:"):
                    continue
                # The producer emits exactly one witness per ordered pair.
                # Reversing a pair must not overwrite its original frame window.
                if len(event["overlaps"]) != 1:
                    raise ValueError("inconsistent layout checkpoint overlap witness cardinality")
                a, b = event["overlaps"][0]["selectors"]
                if positions[a] >= positions[b]:
                    raise ValueError("inconsistent layout checkpoint overlap witness order")
                reported[frozenset((a, b))] = event
            positive = {pair: set() for pair in reported}
            outside = {event["reason"]: event for event in receipt["events"]
                       if scroll_valid and event["reason"].startswith("outside:")}
            outside_positive = {reason: set() for reason in outside}
            for index, boxes in dict(observations).items():
                for i, a in enumerate(boxes):
                    # The stationary scroll policy already binds both observations
                    # to the same unchanged page. Missing outside events cannot
                    # silently turn horizontal or vertical escape into a pass.
                    if scroll_valid and not contains_box(scroll_rows[a['selector']]['viewport'], a):
                        reason = "outside:" + a["selector"]
                        event = outside.get(reason)
                        if event is None or not event["frame"] <= index <= event["last_frame"]:
                            raise ValueError("passing layout has unreported outside geometry")
                        outside_positive[reason].add(index)
                    for b in boxes[i + 1:]:
                        intersection = _box_intersection(a, b)
                        if intersection["width"] > .5 and intersection["height"] > .5:
                            pair = frozenset((a["selector"], b["selector"]))
                            if pair not in reported:
                                raise ValueError("passing layout has unreported overlap")
                            positive[pair].add(index)
            for kind, events, observed in (("overlap", reported, positive),
                                           ("outside", outside, outside_positive)):
                for key, event in events.items():
                    start, end, count = (event[field] for field in ("frame", "last_frame", "affected_frames"))
                    witnessed = observed[key]
                    absent = frames.keys() - witnessed
                    # First is witnessed; last must also violate if observed.
                    # Reserve one occurrence for an unobserved last frame.
                    lower = len(witnessed) + (end not in frames)
                    upper = end - start + 1 - sum(start <= i <= end for i in absent)
                    if (any(not start <= i <= end for i in witnessed)
                            or end in absent or not lower <= count <= upper):
                        raise ValueError(f"inconsistent layout checkpoint {kind} frame coverage")
    return {"ok": receipt["complete"] and not remaining,
            "complete": receipt["complete"], "allow_overlap": allow_overlap,
            "failed": remaining, "accepted": accepted}


def load_adapters(path: str | Path) -> dict[str, dict]:
    """Every adapter in one JSON file, by id: a single ``btk-platform-adapter/1`` object, or a set.

    A set (``btk-platform-adapters/1``) keeps pages that differ only by URL in one file: ``shared`` holds the common
    fields and ``adapters`` maps each id to what differs. Each resolved adapter is the same object a file of its own
    would hold, so its target identity does not depend on which form it is written in."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(data, dict) and data.get('schema') == 'btk-platform-adapters/1':
        shared, entries = data.get('shared', {}), data.get('adapters')
        if (not isinstance(shared, dict) or not isinstance(entries, dict) or not entries
                or not all(isinstance(name, str) and isinstance(entry, dict) for name, entry in entries.items())):
            raise ValueError('adapter set needs a shared object and a nonempty adapters object')
        return {name: _validated({**shared, **entry, 'schema': 'btk-platform-adapter/1', 'id': name}) for name, entry in entries.items()}
    config = _validated(data)
    return {config['id']: config}


def load_adapter(path: str | Path) -> dict:
    """One adapter: a single-adapter file, or ``FILE#ID`` for one adapter of a set."""
    source, _, wanted = str(path).partition('#')
    found = load_adapters(source)
    if wanted:
        if wanted not in found:
            raise ValueError(f'no adapter {wanted!r} in {source}')
        return found[wanted]
    if len(found) != 1:
        raise ValueError(f'{source} holds {len(found)} adapters; name one as {source}#ID')
    return next(iter(found.values()))


def _validated(config) -> dict:
    if not isinstance(config, dict):
        raise ValueError('adapter must be a JSON object')
    if config.get('schema') != 'btk-platform-adapter/1':
        raise ValueError('adapter needs schema btk-platform-adapter/1')
    if not isinstance(config.get('id'), str) or not config['id'].replace('-', '').isalnum():
        raise ValueError('adapter id must be alphanumeric with optional hyphens')
    layout_options({'selectors': config.get('elements'), 'targets': []})
    click = config.get('click', {})
    if not isinstance(click, dict) or not all(isinstance(click.get(k), str) and click[k] for k in ('target', 'observe', 'attribute')):
        raise ValueError('click needs target, observe and attribute strings')
    if any(k not in click or (click[k] is not None and not isinstance(click[k], str)) for k in ('before', 'after')):
        raise ValueError('click before/after must be strings or null (absent attribute)')
    if click['before'] == click['after']:
        raise ValueError('click must have distinct before and after states')
    bindings = config.get('bindings', {})
    if not isinstance(bindings, dict) or any(not isinstance(name, str) or not name.isalnum() or
        not isinstance(binding, dict) or not all(isinstance(binding.get(k), str) for k in ('selector', 'text'))
        for name, binding in bindings.items()):
        raise ValueError('bindings need alphanumeric names, CSS selectors and exact text')
    if click['target'] not in config['elements']:
        raise ValueError('click target must be a layout element')
    validate_url(config.get('url', ''))
    provenance = config.get('provenance')
    if provenance is not None:
        source, field = (provenance.get('path'), provenance.get('field')) if isinstance(provenance, dict) else (None, None)
        if (not isinstance(source, str) or not source or source.startswith('/') or '..' in source.split('/')
                or urlsplit(source).scheme or urlsplit(source).netloc):
            raise ValueError('provenance path must be a relative same-site path')
        if not isinstance(field, list) or not field or not all(isinstance(k, str) and k for k in field):
            raise ValueError('provenance field must be a nonempty list of keys')
    return config


def validate_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('target URL must be HTTP(S), without credentials')
    return url


def target_identity(config: dict, url: str) -> dict:
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    return {'adapter': config['id'], 'url': url, 'config_sha256': digest,
            'key': config['id'] + '-' + hashlib.sha256((digest + url).encode()).hexdigest()[:12]}


def read_provenance(page, config: dict, url: str) -> dict | None:
    """Which build the page came from, read from a same-site JSON file the app publishes.

    Reported, never gating: a missing file or field is ``value: None`` with the reason,
    so a deployment without metadata still yields its layout and click observations.
    """
    spec = config.get('provenance')
    if not spec:
        return None
    target = urljoin(url.split('#', 1)[0], spec['path'])
    out = {'url': target, 'field': spec['field'], 'status': None, 'value': None, 'error': None}
    try:
        response = page.request.get(target, timeout=15000)
        out['status'] = response.status
        if not response.ok:
            out['error'] = 'http_status'
            return out
        value = json.loads(response.body())
        for key in spec['field']:
            value = value.get(key) if isinstance(value, dict) else None
        out['value'] = value if isinstance(value, (str, int, float, bool)) else None
        if out['value'] is None:
            out['error'] = 'field_missing'
    except Exception as exc:  # network, JSON or Playwright errors are part of the observation
        out['error'] = type(exc).__name__
    return out


def prepare(page, config: dict):
    if config.get('flutter_semantics'):
        page.wait_for_selector('flt-glass-pane', state='attached', timeout=60000)
        # Android Flutter uses a full-screen activation placeholder and accepts
        # only an input event at its centre. HTMLElement.click() has offset 0,0;
        # repeatedly polling with it eventually exhausts Flutter's attempt budget.
        page.wait_for_function("""() => !!document.querySelector('flt-semantics') ||
          !!document.querySelector('flt-semantics-placeholder[aria-label="Enable accessibility"]')""", timeout=60000)
        if not page.locator('flt-semantics').count():
            placeholder = page.locator('flt-semantics-placeholder[aria-label="Enable accessibility"]')
            box = placeholder.bounding_box()
            if box and box['width'] > 1 and box['height'] > 1:
                x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
                touch = page.evaluate('navigator.maxTouchPoints > 0')
                (page.touchscreen.tap if touch else page.mouse.click)(x, y)
            else:
                # Desktop Flutter puts a 1px accessibility placeholder off-screen.
                placeholder.evaluate('(e) => e.click()')
        page.wait_for_selector('flt-semantics', state='attached', timeout=60000)
    bind_elements(page, config)
    for selector in config['elements']:
        page.locator(selector).wait_for(state='visible')
    settle(page)


def bind_elements(page, config):
    # Declarative exact text binding for Flutter semantics which lacks stable ids.
    for name, binding in config.get('bindings', {}).items():
        page.wait_for_function("""b => [...document.querySelectorAll(b.selector)]
          .filter(e => e.textContent.trim() === b.text).length === 1""", arg=binding)
        page.evaluate("""b => {
          document.querySelectorAll('[data-btk-probe="' + b.name + '"]').forEach(e => e.removeAttribute('data-btk-probe'));
          [...document.querySelectorAll(b.selector)].filter(e => e.textContent.trim() === b.text)[0]
            .setAttribute('data-btk-probe', b.name);
        }""", {**binding, 'name': name})


def settle(page):
    # Flutter resizes asynchronously; wait for frames as well as its semantics rebuild.
    page.evaluate('() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
    page.wait_for_timeout(80)


def layout(page, config: dict) -> dict:
    bind_elements(page, config)
    return page.evaluate(LAYOUT_JS, {**config, 'targets': [config['click']['target']]})


def click_check(page, config: dict, touch: bool) -> dict:
    click = config['click']
    target, observed = page.locator(click['target']), page.locator(click['observe'])
    before = observed.text_content() if click['attribute'] == 'textContent' else observed.get_attribute(click['attribute'])
    box = target.bounding_box()
    viewport = page.viewport_size or page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    try:
        # Do not scroll: this is the same placement that layout() observed.
        point = press_point(box, viewport)
    except ValueError:
        return {'ok': False, 'count': 0, 'input': 'touch' if touch else 'mouse', 'point': [], 'before': before}
    x, y = point['x'], point['y']
    (page.touchscreen.tap if touch else page.mouse.click)(x, y)
    from playwright.sync_api import TimeoutError
    try:
        page.wait_for_function("c => {const e=document.querySelector(c.observe); return e && (c.attribute==='textContent' ? e.textContent : e.getAttribute(c.attribute)) === c.after;}",
                               arg=click, timeout=3000)
    except TimeoutError:
        pass
    after = observed.text_content() if click['attribute'] == 'textContent' else observed.get_attribute(click['attribute'])
    return {'ok': before == click['before'] and after == click['after'], 'count': int(after == click['after']),
            'before': before, 'after': after, 'input': 'touch' if touch else 'mouse', 'point': [x, y]}


def preview_agreement(reference, candidate, selectors, *, site_roots=None, width=1280, height=720,
                      budget_ms=200, timeout_s=30, executable=None, no_sandbox=False, output_dir=None,
                      pixels=False):
    """Compare named final-HTML regions, with separate CSS selectors per document.

    Geometry is observational, not a clickability or content-equivalence verdict.
    Optional screenshot evidence and pixel comparison reuse existing BTK providers.
    """
    import btk
    if (not isinstance(selectors, dict) or not selectors or
            any(not isinstance(k, str) or not k.strip() or not isinstance(v, (list, tuple))
                or len(v) != 2 or not all(isinstance(x, str) and x.strip() for x in v)
                for k, v in selectors.items())):
        raise ValueError("selectors must map semantic names to [reference CSS, candidate CSS]")
    if pixels and output_dir is None:
        raise ValueError("pixel comparison requires an evidence directory")
    expressions = []
    for i in range(2):
        css = list(dict.fromkeys(v[i] for v in selectors.values()))
        cfg = {"elements": css, "targets": []}
        expressions.append(f"({LAYOUT_JS})({json.dumps(cfg)})")
    before, after = btk.chrome_preview_batch(
        [reference, candidate], site_roots=site_roots, width=width, height=height,
        budget_ms=budget_ms, timeout_s=timeout_s, executable=executable, no_sandbox=no_sandbox,
        output_dir=output_dir if pixels else None, expressions=expressions)
    def observed_box(receipt, selector):
        result = receipt["observation"]
        if f"invisible:{selector}" in result["failed"]:
            return None
        boxes = [box for box in result["boxes"] if box["selector"] == selector]
        return boxes[0] if len(boxes) == 1 else None
    rows = []
    for name, (a, b) in selectors.items():
        first, second = observed_box(before, a), observed_box(after, b)
        rows.append({"name": name, "reference": first, "candidate": second,
                     **rectangle_agreement(first, second)})
    result = {"coordinate_space": "viewport CSS pixels", "viewport": {"width": width, "height": height},
              "reference": before, "candidate": after, "regions": rows}
    if output_dir is not None:
        from btklib.element_overlay import check_mark, mark_svg
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        marks = []
        for field, color in (("reference", "#2563eb"), ("candidate", "#dc2626")):
            for row in rows:
                if _positive_box(row[field]):
                    marks.append({"box": row[field], **check_mark({"color": color, "width": 4 if field == "reference" else 2, "pad": 0})})
        overlay = out / "geometry-overlay.svg"
        overlay.write_text(mark_svg(marks, (width, height)), encoding="utf-8")
        result["geometry_overlay"] = str(overlay)
    if pixels:
        from btklib.image_diff import compare, load, overlay_svg
        first, second = load(before["screenshot"]["path"]), load(after["screenshot"]["path"])
        result["pixels"] = compare(first, second)
        if result["pixels"]["same_size"]:
            overlay = Path(output_dir) / "pixel-overlay.svg"
            overlay.write_text(overlay_svg(first, second), encoding="utf-8")
            result["pixel_overlay"] = str(overlay)
    return result


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('adapter', nargs='?', help='validate a btk-platform-adapter/1 JSON file')
    parser.add_argument('--preview', nargs=2, metavar=('BEFORE', 'AFTER'), help='compare built HTML')
    parser.add_argument('--selectors', type=Path, help='JSON mapping names to pairs of CSS selectors')
    parser.add_argument('--site-roots', nargs=2, type=Path, metavar=('BEFORE_ROOT', 'AFTER_ROOT'))
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    parser.add_argument('--pixels', action='store_true')
    parser.add_argument('--executable', type=Path)
    parser.add_argument('--no-sandbox', action='store_true')
    args = parser.parse_args(argv)
    if args.preview:
        if not args.selectors or args.adapter:
            parser.error('--preview requires --selectors and no adapter')
        result = preview_agreement(*args.preview, json.loads(args.selectors.read_text(encoding='utf-8')),
                                   site_roots=args.site_roots, width=args.width, height=args.height,
                                   output_dir=args.output_dir, pixels=args.pixels, executable=args.executable,
                                   no_sandbox=args.no_sandbox)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.adapter:
        config = load_adapter(args.adapter)
        print(config['id'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
