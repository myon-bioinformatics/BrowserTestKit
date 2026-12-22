"""Ruler, set square, compass, protractor and color-region readings for btklib.measure_tools."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import btk
from btklib.image_backend import load_backend
from btklib.measure_tools import (
    SCHEMA,
    compare_region,
    compass_reading,
    flood_region,
    protractor_reading,
    overlay_source,
    render_lab_html,
    ruler_reading,
    square_reading,
    tool_reading,
    write_lab,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "measure_regions.html"


def _have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def _png(tmp_path: Path) -> Path:
    Image = load_backend().Image
    image = Image.new("RGBA", (16, 12), (255, 255, 255, 255))
    for y in range(3, 7):
        for x in range(4, 9):
            image.putpixel((x, y), (229, 57, 53, 255))
    image.putpixel((12, 2), (229, 57, 53, 255))
    path = tmp_path / "regions.png"
    image.save(path)
    return path


def test_ruler_345_and_rejects_nonpositive_length():
    reading = ruler_reading(x=0, y=0, length=5, angle=36.86989764584402)
    assert reading["length"] == 5
    assert reading["dx"] == pytest.approx(4)
    assert reading["dy"] == pytest.approx(3)
    with pytest.raises(ValueError):
        ruler_reading(x=0, y=0, length=0)


def test_set_square_legs_and_compass_radius():
    square = square_reading(x=10, y=20, leg=10, variant="45")
    assert square["other_leg"] == 10
    assert square["hypotenuse"] == pytest.approx(10 * 2 ** 0.5)
    thirty = square_reading(x=0, y=0, leg=10, variant="30")
    assert thirty["other_leg"] == pytest.approx(10 * 3 ** 0.5)
    assert thirty["hypotenuse"] == 20
    compass = compass_reading(cx=5, cy=6, radius=8)
    assert compass["diameter"] == 16
    assert compass["circumference"] == pytest.approx(16 * 3.141592653589793)
    with pytest.raises(ValueError):
        square_reading(x=0, y=0, leg=4, variant="60")
    with pytest.raises(ValueError):
        compass_reading(cx=0, cy=0, radius=-1)


def test_protractor_opens_upward_and_rejects_sweep_outside_the_semicircle():
    reading = protractor_reading(x=0, y=0, radius=10, angle=0, sweep=90)
    assert reading["baseline"]["x"] == pytest.approx(10)
    assert reading["baseline"]["y"] == pytest.approx(0)
    assert reading["ray"]["x"] == pytest.approx(0)
    assert reading["ray"]["y"] == pytest.approx(-10)
    edge = protractor_reading(x=4, y=6, radius=8, angle=0, sweep=180)
    assert edge["ray"]["x"] == pytest.approx(-4)
    assert edge["ray"]["y"] == pytest.approx(6)
    with pytest.raises(ValueError):
        protractor_reading(x=0, y=0, radius=10, sweep=0)
    with pytest.raises(ValueError):
        protractor_reading(x=0, y=0, radius=10, sweep=180.1)
    with pytest.raises(ValueError):
        protractor_reading(x=0, y=0, radius=0, sweep=45)
    placed = tool_reading({"kind": "protractor", "x": 0, "y": 0, "radius": 10, "angle": 0, "sweep": 90})
    assert placed["ray"]["y"] == pytest.approx(-10)
    for angle in (1e20, -1e20, 180, -180):
        rotated = protractor_reading(x=0, y=0, radius=10, angle=angle, sweep=90)
        assert -180 <= rotated["angle"] <= 180
        a, b = rotated["baseline"], rotated["ray"]
        assert a["x"] * b["x"] + a["y"] * b["y"] == pytest.approx(0, abs=1e-10)


def test_flood_region_stays_connected_and_reports_bbox(tmp_path):
    image = load_backend().Image.open(_png(tmp_path)).convert("RGBA")
    trace = flood_region(image, 5, 4, tolerance=0)
    assert trace["schema"] == SCHEMA
    assert trace["area"] == 20
    assert trace["box"] == {"x": 4.0, "y": 3.0, "width": 5.0, "height": 4.0}
    isolated = flood_region(image, 12, 2)
    assert isolated["area"] == 1
    with pytest.raises(ValueError):
        flood_region(image, 99, 0)
    with pytest.raises(ValueError):
        flood_region(image, 5, 4, tolerance=300)


def test_agreement_leaves_iou_unset_for_missing_or_zero_area_boxes(tmp_path):
    image = load_backend().Image.open(_png(tmp_path)).convert("RGBA")
    trace = flood_region(image, 5, 4)
    missing = compare_region(trace, None)["agreement"]
    assert missing["status"] == "unobserved" and missing["iou"] is None
    zero = compare_region(trace, {"x": 4, "y": 3, "width": 0, "height": 4})["agreement"]
    assert zero["iou"] is None
    same = compare_region(trace, trace["box"])["agreement"]
    assert same["status"] == "observed" and same["iou"] == pytest.approx(1)
    touch = compare_region(trace, {"x": 9, "y": 3, "width": 4, "height": 4})["agreement"]
    assert touch["iou"] == 0


def test_lab_html_embeds_overlay_and_escapes_page_url(tmp_path):
    html = render_lab_html(page_url='fixtures/measure_regions.html?q="x"', width=800, height=600)
    assert "data-btk-measure-host" in overlay_source()
    assert "📏 定規" in html and "🧭 コンパス" in html and "分度器" in html
    assert "iframe" in html
    assert "&quot;x&quot;" in html
    out = tmp_path / "lab.html"
    info = write_lab(str(FIXTURE), out, width=640, height=480)
    assert info["schema"] == SCHEMA
    text = out.read_text(encoding="utf-8")
    assert "measure_regions.html" in text
    assert "__btkMeasure" in text


def test_cli_reading_trace_and_help(tmp_path):
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    help_run = subprocess.run([sys.executable, "-S", "-m", "btklib.measure_tools", "--help"],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    assert help_run.returncode == 0 and "usage" in help_run.stdout.lower()
    reading = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.measure_tools", "reading", "--kind", "compass",
         "--cx", "1", "--cy", "2", "--radius", "10"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert reading.returncode == 0, reading.stderr
    payload = json.loads(reading.stdout)
    assert payload["reading"]["diameter"] == 20
    sweep = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.measure_tools", "reading", "--kind", "protractor",
         "--x", "0", "--y", "0", "--radius", "10", "--angle", "0", "--sweep", "90"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert sweep.returncode == 0, sweep.stderr
    assert json.loads(sweep.stdout)["reading"]["ray"]["y"] == pytest.approx(-10)
    png = _png(tmp_path)
    traced = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.measure_tools", "trace", str(png), "--at", "5,4",
         "--target-box", "4,3,5,4"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert traced.returncode == 0, traced.stderr
    trace = json.loads(traced.stdout)
    assert trace["area"] == 20
    assert trace["agreement"]["iou"] == pytest.approx(1)
    bad = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.measure_tools", "reading", "--kind", "ruler", "--length", "-3"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert bad.returncode == 2


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_open_injects_instruments_on_the_live_fixture():
    from btklib.measure_tools import open_session
    snapshot = open_session(
        str(FIXTURE), width=800, height=600, headed=False, timeout_s=30,
        places=[
            {"kind": "ruler", "x": 40, "y": 60, "length": 120, "angle": 0},
            {"kind": "square", "variant": "45", "x": 40, "y": 60, "leg": 40, "angle": 0},
            {"kind": "compass", "cx": 340, "cy": 120, "radius": 20},
            {"kind": "protractor", "x": 200, "y": 280, "radius": 36, "angle": 0, "sweep": 90},
            {"kind": "protractor", "x": 400, "y": 280, "radius": 36, "angle": 1e20, "sweep": 90},
        ],
        dump=True, hold=False)
    assert snapshot["schema"] == SCHEMA
    assert snapshot["viewport"] == {"width": 800, "height": 600}
    kinds = [tool["kind"] for tool in snapshot["tools"]]
    assert kinds == ["ruler", "square", "compass", "protractor", "protractor"]
    assert snapshot["tools"][0]["reading"]["length"] == 120
    assert snapshot["tools"][2]["reading"]["radius"] == 20
    assert snapshot["tools"][3]["reading"]["sweep"] == 90
    assert snapshot["tools"][3]["reading"]["ray"]["y"] == pytest.approx(280 - 36)
    huge = snapshot["tools"][4]["reading"]
    expected = protractor_reading(x=400, y=280, radius=36, angle=1e20, sweep=90)
    assert huge["angle"] == expected["angle"] and huge["ray"] == pytest.approx(expected["ray"])
    js = tool_reading({"kind": "ruler", "x": 40, "y": 60, "length": 120, "angle": 0})
    assert snapshot["tools"][0]["reading"]["to"]["x"] == pytest.approx(js["to"]["x"])


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_open_color_trace_reads_the_red_chip(tmp_path):
    from btklib.measure_tools import open_session
    snapshot = open_session(str(FIXTURE), width=800, height=600, dump=True, hold=False, timeout_s=30,
                            traces=[{"x": 100, "y": 80, "tolerance": 8}])
    assert snapshot["traces"] and snapshot["traces"][0]["area"] > 1000
    shot = tmp_path / "page.png"
    btk.chrome_screenshot(str(FIXTURE), out=shot, width=800, height=600, budget_ms=100)
    traced = subprocess.run(
        [sys.executable, "-S", "-m", "btklib.measure_tools", "trace", str(shot), "--at", "100,80",
         "--tolerance", "8", "--target-box", "40,60,120,40"],
        cwd=ROOT, env={"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, timeout=30)
    assert traced.returncode == 0, traced.stderr
    trace = json.loads(traced.stdout)
    assert trace["area"] > 1000
    assert trace["agreement"]["reference_coverage"] > 0.8
    assert snapshot["schema"] == SCHEMA
