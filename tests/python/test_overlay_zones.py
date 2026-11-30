"""🧭 evidence_gif's capture overlay keeps off the 🔲 labels (their boxes are exclusion zones) and, like the labels, off the viewport's edges."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("evidence_gif_zones", ROOT / "tools" / "evidence_gif.py")
eg = importlib.util.module_from_spec(_spec)
assert _spec.loader
_spec.loader.exec_module(eg)
eo = eg.overlay
M = eo.EDGE_MARGIN
VIEWPORTS = ((390, 844), (1440, 900))


def _labels(svg: str) -> list[tuple[float, float, float, float]]:
    """The pills' rectangles (rx 8) in a mark SVG."""
    return [tuple(float(v) for v in m) for m in re.findall(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="8"', svg)]


def test_labels_keep_the_edge_margin():
    """A label never touches the viewport's edges: the places beside a box need M px of room, and the fallback is clamped M px in."""
    assert M == 12
    box = lambda x, y, w=40, h=20: {"box": {"x": x, "y": y, "width": w, "height": h}, **eo.check_mark({"label": "保存する"})}
    lw = eo._text_width("保存する") + 16
    for (vw, vh), (x, y) in ((v, p) for v in VIEWPORTS for p in ((v[0] - 60, 2), (2, v[1] - 30), (v[0] - 48, v[1] - 24), (-10, -10))):
        (lx, ly, w, h), = _labels(eo.mark_svg([box(x, y)], (vw, vh)))
        assert (w, h) == (lw, 32) and M <= lx <= vw - w - M and M <= ly <= vh - h - M, (vw, x, y, lx, ly)
    (lx, ly, _, _), = _labels(eo.mark_svg([box(100, 100)], (390, 844)))           # room on the right: the usual place, unchanged
    assert (lx, ly) == (100 - 8 + 40 + 16 + 8, 100 - 8 + 18 - 16)
    edge = 390 - lw - M - 56                                                       # the right place ends exactly M px from the edge
    assert _labels(eo.mark_svg([box(edge, 400)], (390, 844)))[0][:2] == (edge + 56, 400 - 8 + 18 - 16)
    assert _labels(eo.mark_svg([box(edge + 1, 400)], (390, 844)))[0][:2] == (edge + 1 - 8, 400 - 8 + 36 + 8)   # 1px more: below
    assert _labels(eo.mark_svg([box(-52, 400)], (390, 844)))[0][:2] == (M, 400 - 8 + 36 + 8)      # right of it is 4px in: too close, clamped
    assert _labels(eo.mark_svg([box(100, 10)], (390, 844)))[0][:2] == (100 - 8, 10 - 8 + 36 + 8)     # beside it is 4px down: below instead
    high = {"box": {"x": 0, "y": -40, "width": 390, "height": 20}, **eo.check_mark({"label": "上", "pad": 0})}
    assert _labels(eo.mark_svg([high], (390, 844)))[0][:2] == (M, M)                               # above the screen: clamped M px down
    for (vw, vh), (x, y), want in (((390, 844), (380, 840), (390 - 14 - M, 844 - 14 - M)), ((1440, 900), (-5, -5), (14 + M, 14 + M))):
        badge = {"box": {"x": x, "y": y, "width": 4, "height": 4}, **eo.check_mark({"number": 1})}
        assert re.search(r'<circle cx="([\d.]+)" cy="([\d.]+)" r="14"', eo.mark_svg([badge], (vw, vh))).groups() == tuple(map(str, want))   # a badge too
    wide = {"box": {"x": 0, "y": 0, "width": 390, "height": 844}, **eo.check_mark({"label": "あ" * 23, "pad": 0})}
    (lx, ly, w, _), = _labels(eo.mark_svg([wide], (390, 844)))                     # no place at all: clamped to the margin
    assert (lx, ly) == (M, 844 - 32 - M) and w > 390 - 2 * M


class _Frame:
    def __init__(self, hits):
        self.calls, self.hits = [], hits

    def evaluate(self, script, args):
        self.calls.append((script, args))
        return {"place": "top left", "hits": self.hits.pop(0), "box": [12, 12, 380, 170]}


class _Page:
    def __init__(self):
        self.calls = []

    def evaluate(self, script, name):
        self.calls.append((script, name))
        return [[1, 2, 3, 4]]


def test_place_feeds_the_label_zones_and_counts_clashes():
    """place(): nothing for a hidden overlay; else the page's label zones and the margin go to the overlay, and a placement that
    could not avoid them all is counted."""
    show = eg.CaptureOverlay(None, 2, None)
    page = _Page()
    show.place(page)
    assert page.calls == [] and (show.placed, show.clashes) == (None, 0)
    show.frame, show.shown = _Frame([0, 2, 0]), True
    for want in (0, 1, 1):
        show.place(page)
        assert show.clashes == want
    assert page.calls == [(eg.CaptureOverlay.ZONES, "btk-capture")] * 3
    assert show.frame.calls == [(eg.CaptureOverlay.PLACE, [[[1, 2, 3, 4]], M])] * 3 and show.placed["place"] == "top left"
    for side in ("top", "bottom", "left", "right"):
        assert f":root[data-btk-place~={side}] .ui-capture{{" in eg.CaptureOverlay.CLEAR
    assert f"{{top:{M}px;bottom:auto}}" in eg.CaptureOverlay.CLEAR and f"{{left:{M}px;right:{M}px}}" in eg.CaptureOverlay.CLEAR
    assert eg.CaptureOverlay.CLEAR.endswith("</style></head>")


SEEN = """([name, k]) => { const f = document.querySelector(`iframe[name="${name}"]`), o = f.getBoundingClientRect(), s = o.width / f.clientWidth;
    return {labels: [...document.querySelectorAll('svg[data-btk-frame] rect[rx="8"], svg[data-btk-frame] circle')].map(r => { const b = r.getBoundingClientRect(); return [b.x, b.y, b.width, b.height] }),
            marks: [...document.querySelectorAll(['rect', 'ellipse', 'polygon', 'line', 'circle'].map(t => `svg[data-btk-frame] ${t}`).join())].map(e => {
                const b = e.getBoundingClientRect(), x = Math.max(b.left, 0), y = Math.max(b.top, 0);       // every shape, cut to the screen
                return [x, y, Math.min(b.right, innerWidth) - x, Math.min(b.bottom, innerHeight) - y] }).filter(([, , w, h]) => w > 0 && h > 0),
            frame: [o.x, o.y, s], view: [innerWidth, innerHeight]} }"""
BOX = """() => { const b = document.querySelector('[data-ui-capture]').getBoundingClientRect();
    return {box: [b.x, b.y, b.width, b.height], place: document.documentElement.dataset.btkPlace || null, size: [innerWidth, innerHeight]} }"""


def _check(page):
    """The overlay's box against the marks and labels and the edges, measured here (page px), not taken from place()."""
    seen = page.evaluate(SEEN, ["btk-capture", 0])
    inner = page.frame(name="btk-capture").evaluate(BOX)
    ox, oy, s = seen["frame"]
    x, y, w, h = inner["box"]
    box = (ox + x * s, oy + y * s, w * s, h * s)
    for lx, ly, lw, lh in seen["labels"] + seen["marks"]:
        assert not (box[0] < lx + lw and lx < box[0] + box[2] and box[1] < ly + lh and ly < box[1] + box[3]), (box, seen["labels"])
    iw, ih = inner["size"]                                                              # the overlay's own viewport: the screen
    assert M - 0.5 <= x and x + w <= iw - M + 0.5 and M - 0.5 <= y and y + h <= ih - M + 0.5, (inner, M)
    vw, vh = seen["view"]
    for lx, ly, lw, lh in seen["labels"]:
        assert M - 0.5 <= lx and lx + lw <= vw - M + 0.5 and M - 0.5 <= ly and ly + lh <= vh - M + 0.5, (seen, M)
    return inner["place"], box


PAGE = ("<!doctype html><meta charset=utf-8>{meta}<style>body{{margin:0;font:16px sans-serif}}button{{position:fixed}}"
        "#tr{{top:30px;right:30px}}#tl{{top:30px;left:30px}}#br{{bottom:40px;right:30px}}#bl{{bottom:40px;left:30px}}</style>"
        "<button id=tr>tr</button><button id=tl>tl</button><button id=br>br</button><button id=bl>bl</button>")
META = '<meta name=viewport content="width=device-width,initial-scale=1">'


def _frame(*selectors):
    return eg.check_step({"frame": [{"selector": s, "label": f"ここ {s}"} for s in selectors]})["frame"]


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_overlay_takes_the_first_corner_clear_of_the_labels(tmp_path, browser_name):
    """🧭 At 390x844 (is_mobile) and 1440x900: no label, the usual place M px off the edges; a label where the overlay sits, the next
    corner (PC) or the other end (phone); labels in every place it could go, the one over the fewest, counted. Nothing moves."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    (tmp_path / "index.html").write_text(PAGE.format(meta=META), encoding="utf-8")
    (tmp_path / "bare.html").write_text(PAGE.format(meta=""), encoding="utf-8")           # no viewport meta: a phone zooms it out
    with eg.serve(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in VIEWPORTS:
                phone = w < 600
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone and browser_name != "firefox")
                page = context.new_page()
                for name in ("index", "bare"):
                    page.goto(f"{origin}/{name}.html")
                    show = eg.CaptureOverlay(page, 3, None)
                    show.apply(eg.check_overlay({"label": "Demo"}, {}))
                    show.place(page)
                    assert _check(page)[0] == ("bottom wide" if phone else "top right") and show.clashes == 0
                    plans = ((("#bl",), "top wide"), (("#br",), "top wide"), (("#tl", "#tr"), "bottom wide")) if phone else \
                            ((("#tr",), "top left"), (("#tr", "#tl"), "bottom right"), (("#tr", "#tl", "#br"), "bottom left"))
                    for selectors, want in plans:
                        eg.clear_frame(page, kept=True)
                        eg.draw_frame(page, _frame(*selectors))
                        show.place(page)
                        assert _check(page)[0] == want == show.placed["place"] and show.placed["hits"] == 0, (name, selectors)
                        seen, zones = page.evaluate(SEEN, ["btk-capture", 0]), page.evaluate(eg.CaptureOverlay.ZONES, "btk-capture")
                        k = seen["frame"][2]                                           # the zones are in the overlay's own px
                        assert seen["marks"] and all(any(all(abs(z - m / k) < 0.5 for z, m in zip(zone, mark)) for zone in zones)
                                                     for mark in seen["marks"]), (zones, seen, k)      # every shape is a zone, in the overlay's px
                    eg.clear_frame(page, kept=True)                                    # a number badge is a zone too
                    eg.draw_frame(page, eg.check_step({"frame": {"selector": "#bl" if phone else "#tr", "number": 1}})["frame"])
                    show.place(page)
                    assert show.placed["place"] == ("top wide" if phone else "top left") and show.placed["hits"] == 0
                    eg.clear_frame(page, kept=True)
                    eg.draw_frame(page, _frame("#tr", "#tl", "#br", "#bl"))           # everywhere: the fewest, and it says so
                    show.place(page)
                    assert show.placed["hits"] >= 1 and show.clashes == 1
                    eg.clear_frame(page, kept=True)
                    show.place(page)                                                   # the labels gone: back to the usual place
                    assert _check(page)[0] == ("bottom wide" if phone else "top right")
                    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
                    assert page.frame(name="btk-capture").evaluate("document.getAnimations().length") == 0
                context.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_a_recording_keeps_the_overlay_off_the_labels(tmp_path):
    """🧭 In a plan: the 🔲 step's overlay is clear of its label at both sizes, the receipt says where and that nothing clashed,
    and the 📸 stills are the ones of a run without the overlay."""
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text(PAGE.format(meta=META), encoding="utf-8")
    steps = [{"overlay": {"label": "Demo"}}, {"frame": {"selector": "#tr", "label": "右上"}}, {"frame": {"selector": "#bl", "label": "左下", "keep": True}}, {"wait": 0}]
    shots = [{"label": v, "url": "/index.html", "viewport": v, "steps": steps} for v in ("390x844", "1440x900")]
    plain = [{**s, "steps": [x for x in steps if "overlay" not in x]} for s in shots]
    out, bare = tmp_path / "z.gif", tmp_path / "b.gif"
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(shots), encoding="utf-8")
    assert eg.main([str(out), "--serve", str(tmp_path), "--stills", str(tmp_path / "a"), "--plan", str(plan)]) == 0
    plan.write_text(json.dumps(plain), encoding="utf-8")
    assert eg.main([str(bare), "--serve", str(tmp_path), "--stills", str(tmp_path / "b"), "--plan", str(plan)]) == 0
    receipt, without = (json.loads(p.with_suffix(".json").read_text(encoding="utf-8")) for p in (out, bare))
    assert [(s["overlay"]["place"], s["overlay"]["clashes"]) for s in receipt["shots"]] == [("top wide", 0), ("top right", 0)]   # the kept label: the sheet at the top
    files = [f["file"] for f in receipt["stills"]["files"]]
    assert files == [f["file"] for f in without["stills"]["files"]]
    assert all((tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes() for f in files)


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_placement_rules_with_zones_next_to_the_box(tmp_path, browser_name):
    """🧭 PLACE on its own, with zones laid next to the usual box: one closer than M px on any side moves it (the gap), a tie keeps the
    first place in order, and the root says the place it returned."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    (tmp_path / "index.html").write_text(PAGE.format(meta=META), encoding="utf-8")
    with eg.serve(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in VIEWPORTS:
                phone = w < 600
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone and browser_name != "firefox")
                page = context.new_page()
                page.goto(origin + "/index.html")
                show = eg.CaptureOverlay(page, 1, None)
                show.apply(eg.check_overlay({"label": "Demo"}, {}))
                frame = page.frame(name="btk-capture")
                place = lambda zones: (frame.evaluate(eg.CaptureOverlay.PLACE, [zones, M]), frame.evaluate(BOX)["place"])
                usual = "bottom wide" if phone else "top right"
                (got, root) = place([])
                assert got["place"] == root == usual and got["hits"] == 0
                x, y, bw, bh = got["box"]
                for zone in ([x + bw + M - 2, y + 4, 4, 4], [x - M - 2, y + 4, 4, 4], [x + 4, y + bh + M - 2, 4, 4], [x + 4, y - M - 2, 4, 4]):
                    got, root = place([zone])                                          # 10px off one side: inside the gap
                    assert got["place"] == root != usual and got["hits"] == 0, zone
                    far = [zone[0] + (zone[0] > x + bw) * 4 - (zone[0] < x) * 4, zone[1] + (zone[1] > y + bh) * 4 - (zone[1] < y) * 4, 4, 4]
                    assert place([far])[0]["place"] == usual, far                      # 14px off: clear of it
                tie = [[0, 0, w, h]]                                                   # one zone over everything: every place hits it once
                got, root = place(tie)
                assert (got["place"], got["hits"], root) == (usual, 1, usual)
                got, root = place([[0, 0, w, h / 2], [0, h / 2, w, h / 2]] if phone else [[0, 0, w / 2, h], [w / 2, 0, w / 2, h]])
                assert got["hits"] == 1 and root == got["place"] == usual
                context.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_every_kind_of_step_places_the_overlay_in_a_recording(tmp_path):
    """🧭 A 🔍 step places it again (its label gone: back to the usual place), a 🎬 step places it at once (off a kept label), and a
    step whose labels cover every place is counted in the receipt's clashes. At 390x844 and 1440x900."""
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text(PAGE.format(meta=META), encoding="utf-8")
    shots = []
    for v in ("390x844", "1440x900"):
        own = "#bl" if v == "390x844" else "#tr"                                       # a label where the overlay usually sits
        shots += [{"label": f"zoom {v}", "url": "/index.html", "viewport": v, "steps": [
                       {"overlay": {}}, {"frame": {"selector": own, "label": "ここ"}}, {"zoom": {"selector": "#tl", "steps": 2, "ms": 100, "hold": 100}}]},
                  {"label": f"show {v}", "url": "/index.html", "viewport": v, "steps": [
                       {"frame": {"selector": own, "label": "ここ", "keep": True}}, {"overlay": {}}]},
                  {"label": f"all {v}", "url": "/index.html", "viewport": v, "steps": [
                       {"overlay": {}}, {"frame": [{"selector": s, "label": "ここ"} for s in ("#tr", "#tl", "#br", "#bl")]}]}]
    out = tmp_path / "k.gif"
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(shots), encoding="utf-8")
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan)]) == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert [(s["overlay"]["place"], s["overlay"]["clashes"]) for s in receipt["shots"]] == [
        ("bottom wide", 0), ("top wide", 0), ("bottom wide", 1), ("top right", 0), ("top left", 0), ("top right", 1)]


def _inside(page):
    """The zones, every one inside the overlay's screen with an area."""
    fw, fh = page.frame(name="btk-capture").evaluate("[innerWidth, innerHeight]")
    zones = page.evaluate(eg.CaptureOverlay.ZONES, "btk-capture")
    assert all(x >= 0 and y >= 0 and zw > 0 and zh > 0 and x + zw <= fw + 0.5 and y + zh <= fh + 0.5 for x, y, zw, zh in zones), zones
    return zones


REN = ("<!doctype html><meta charset=utf-8>{meta}<style>body{{margin:0}}button{{position:fixed;width:56px;height:51px;margin:0}}"
       "#tr{{right:4px;top:4px}}#tl{{left:4px;top:4px}}#br{{right:4px;bottom:4px}}#bl{{left:4px;bottom:4px}}</style>"
       "<button id=tr>⚙</button><button id=tl>≡</button><button id=br>OK</button><button id=bl>←</button>"
       "<p id=far style=position:absolute;top:3000px;left:40px>far below</p><p id=side style=position:fixed;top:300px;left:2000px;margin:0>far right</p>")


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_unlabelled_marks_in_the_corners_are_zones_too(tmp_path, browser_name):
    """🧭 Ren's review: a bare {"frame": sel} has no label, yet the overlay must not cover the marked element. Corner buttons 4px off the
    edges, marked without labels (each shape: rect, ellipse, triangle, arrow), at 390x844 (is_mobile) and 1440x900: the overlay
    moves off the mark (cut to the screen); marks everywhere it could go are counted as a clash. Then Ren's two plans as recordings."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    (tmp_path / "index.html").write_text(REN.format(meta=META), encoding="utf-8")
    with eg.serve(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in VIEWPORTS:
                phone = w < 600
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone and browser_name != "firefox")
                page = context.new_page()
                page.goto(origin + "/index.html")
                show = eg.CaptureOverlay(page, 3, None)
                show.apply(eg.check_overlay({"label": "Demo"}, {}))
                usual, own, other = ("bottom wide", ("#br", "#bl"), "top wide") if phone else ("top right", ("#tr",), "top left")
                for shape in ("rect", "ellipse", "triangle", "arrow"):
                    for target in own:
                        eg.clear_frame(page, kept=True)
                        eg.draw_frame(page, eg.check_step({"frame": {"selector": target, "shape": shape}})["frame"])
                        show.place(page)
                        assert (_check(page)[0], show.placed["hits"]) == (other, 0), (shape, target)
                        assert _inside(page), (shape, target)                           # a triangle's base runs off the screen: cut
                eg.clear_frame(page, kept=True)                                        # a corner the overlay does not use: it stays,
                eg.draw_frame(page, eg.check_step({"frame": {"selector": "#tr" if phone else "#br", "spotlight": True}})["frame"])
                show.place(page)                                                       # and the spotlight's dimming is no zone
                assert _check(page)[0] == usual and show.clashes == 0
                eg.clear_frame(page, kept=True)                                        # a mark off the screen: no zone of its own
                eg.draw_frame(page, eg.check_step({"frame": [{"selector": "#tl", "shape": "triangle"}, {"selector": "#far"}, {"selector": "#side"}]})["frame"])
                shapes = page.evaluate("document.querySelectorAll('svg[data-btk-frame] > :not(path)').length")
                assert 0 < len(_inside(page)) < shapes - 1                             # below and to the right of the screen: no zones
                eg.clear_frame(page, kept=True)
                eg.draw_frame(page, eg.check_step({"frame": ["#tr", "#tl", "#br", "#bl"]})["frame"])   # every corner (numbered: badges too)
                show.place(page)
                assert show.placed["hits"] >= 1 and show.clashes == 1
                context.close()
        finally:
            browser.close()
    shots = [{"label": "pc", "url": "/index.html", "viewport": "1440x900", "steps": [{"overlay": {}}, {"frame": "#tr"}]},
             {"label": "phone", "url": "/index.html", "viewport": "390x844", "steps": [{"overlay": {}}, {"frame": "#br"}]},
             {"label": "pc all", "url": "/index.html", "viewport": "1440x900", "steps": [{"overlay": {}}, {"frame": ["#tr", "#tl", "#br", "#bl"]}]},
             {"label": "phone all", "url": "/index.html", "viewport": "390x844", "steps": [{"overlay": {}}, {"frame": ["#tr", "#br"]}]}]
    plan, out = tmp_path / "plan.json", tmp_path / "ren.gif"
    plan.write_text(json.dumps(shots), encoding="utf-8")
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan), "--browser", browser_name]) == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert [(s["overlay"]["place"], s["overlay"]["clashes"]) for s in receipt["shots"]] == [
        ("top left", 0), ("top wide", 0), ("top right", 1), ("bottom wide", 1)]
