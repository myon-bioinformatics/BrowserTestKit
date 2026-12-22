"""Inscribed ellipse side contacts and browser probes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import btk
from btklib.ellipse_sides import SCHEMA, ellipse_value, inscribed, probe_points

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "ellipse_sides.html"


def _have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def test_inscribed_circle_and_ellipse_touch_four_sides_not_corners():
    circle = inscribed({"x": 10, "y": 20, "width": 80, "height": 80})
    assert circle["kind"] == "circle" and circle["sides_touch"] and circle["corners_outside"]
    assert circle["contacts"]["left"] == {"x": 10, "y": 60}
    assert circle["contacts"]["top"] == {"x": 50, "y": 20}
    ellipse = inscribed({"x": 0, "y": 0, "width": 200, "height": 80})
    assert ellipse["kind"] == "ellipse" and ellipse["rx"] == 100 and ellipse["ry"] == 40
    assert ellipse["sides_touch"] and ellipse["corners_outside"]
    corner = ellipse_value(100, 40, 100, 40, 0, 0)
    assert corner > 1
    missing = inscribed({"x": 0, "y": 0, "width": 0, "height": 10})
    assert missing["status"] == "unobserved" and missing["contacts"] is None


def test_probe_points_inset_toward_the_centre():
    geometry = inscribed({"x": 40, "y": 40, "width": 160, "height": 100})
    points = probe_points(geometry, inset=1)
    assert points["left"] == {"x": 41, "y": 90}
    assert points["right"] == {"x": 199, "y": 90}
    assert points["top"] == {"x": 120, "y": 41}
    assert points["bottom"] == {"x": 120, "y": 139}
    with pytest.raises(ValueError):
        probe_points(inscribed({"x": 0, "y": 0, "width": 2, "height": 2}), inset=1)


def test_cli_geom_and_help():
    env = {"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    help_run = subprocess.run([sys.executable, "-S", "-m", "btklib.ellipse_sides", "--help"],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert help_run.returncode == 0 and "usage" in help_run.stdout.lower()
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.ellipse_sides", "geom", "--box", "0,0,100,40"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["schema"] == SCHEMA and payload["geometry"]["kind"] == "ellipse"


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="needs Chromium")
def test_open_target_passes_and_covered_right_side_fails():
    from btklib.ellipse_sides import check_page
    opened = check_page(str(FIXTURE), "#open", width=800, height=600)
    assert opened["pass"] and opened["geometry"]["kind"] == "ellipse"
    assert opened["geometry"]["sides_touch"]
    wide = check_page(str(FIXTURE), "#wide", width=800, height=600)
    assert wide["pass"]
    blocked = check_page(str(FIXTURE), "#blocked", width=800, height=600)
    assert not blocked["pass"]
    assert "right" in blocked["failing"]
    assert blocked["hits"]["right"]["blocker"] == "#cover"
    missing = check_page(str(FIXTURE), "#missing", width=800, height=600)
    assert missing["status"] == "unobserved" and missing["pass"] is False
