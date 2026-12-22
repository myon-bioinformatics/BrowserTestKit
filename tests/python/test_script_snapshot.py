"""Rendered script snapshot compared with BlueProbe source facts."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

import btk
from btklib.script_snapshot import compare_scripts, page_snapshot, rendered_scripts

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "script_snapshot.html"


def _blueprobe_file() -> Path:
    explicit = os.environ.get("BTK_BLUEPROBE_FILE")
    if explicit:
        return Path(explicit)
    root = os.environ.get("BTK_BLUEPROBE_ROOT")
    if root:
        return Path(root) / "blueprobe.py"
    return Path("/agent/repos/BlueProbe/blueprobe.py")


BLUEPROBE = _blueprobe_file()


def _have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def test_compare_scripts_reports_added_count_without_a_verdict():
    changed = compare_scripts(
        {"observation": {"scripts": 4, "duplicate_src_extra": 1, "inline_bytes": 10}},
        {"scripts": 5},
    )
    assert changed["added_after_script"] == 1
    assert changed["source_duplicate_src_extra"] == 1
    assert "unused" not in changed


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome(), reason="Chromium is required")
def test_rendered_page_includes_script_inserted_by_javascript():
    rendered = rendered_scripts(str(FIXTURE))
    srcs = [row["src"] for row in rendered["records"]]
    assert rendered["scripts"] >= 5
    assert any(src and src.endswith("late.js") for src in srcs)
    assert any(row["inline"] and row["inline_bytes"] > 0 for row in rendered["records"])


def _have_script_observe() -> bool:
    if not BLUEPROBE.is_file():
        return False
    import importlib.util
    spec = importlib.util.spec_from_file_location("_btk_probe_scripts", BLUEPROBE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return callable(getattr(getattr(module, "scripts", None), "observe", None))


@pytest.mark.browser
@pytest.mark.skipif(not _have_chrome() or not _have_script_observe(), reason="Chromium and BlueProbe scripts.observe are required")
def test_source_compare_uses_blueprobe_duplicate_src():
    report = page_snapshot(str(FIXTURE), BLUEPROBE)
    assert report["source"]["observation"]["duplicate_src_extra"] == 1
    assert report["changed"]["rendered_scripts"] > report["changed"]["source_scripts"]
