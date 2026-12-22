"""Parallel real-pointer hover judgments: each target gets its own page and cursor."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from btklib import kagebunshin as cursor_probe

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "cursor_probe.html"


def test_worker_budget_and_page_url_reject_bad_input(tmp_path):
    assert cursor_probe.worker_budget(2) == 2
    with pytest.raises(cursor_probe.ProbeError):
        cursor_probe.worker_budget(0)
    with pytest.raises(cursor_probe.ProbeError):
        cursor_probe.worker_budget(33)
    with pytest.raises(cursor_probe.ProbeError):
        cursor_probe.page_url(str(tmp_path / "missing.html"))
    with pytest.raises(cursor_probe.ProbeError):
        cursor_probe.page_url("ftp://example.test/page")
    assert cursor_probe.page_url(str(FIXTURE)).startswith("file:")
    assert cursor_probe.worker_budget() >= 1


def test_module_help_runs_without_site_packages():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run([sys.executable, "-S", "-m", "btklib.kagebunshin", "--help"],
                          cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert "usage" in done.stdout.lower()


def _skip_unless(browser_name):
    playwright = pytest.importorskip("playwright.sync_api")
    try:
        with playwright.sync_playwright() as runtime:
            browser = getattr(runtime, browser_name).launch()
            browser.close()
    except Exception as exc:
        pytest.skip(f"{browser_name} is not available: {exc}".splitlines()[0])


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_parallel_hover_keeps_each_cursor_judgment(browser_name, tmp_path):
    _skip_unless(browser_name)
    out = tmp_path / "probe.json"
    code = cursor_probe.main([
        str(FIXTURE), "--browser", browser_name, "--workers", "2", "--json", "--out", str(out),
        "--target", "id:save", "--target", "id:name", "--target", "id:menu", "--target", "id:covered",
    ])
    document = json.loads(out.read_text(encoding="utf-8"))
    records = document["records"]
    assert document["schema"] == "cursor-probe-run/1"
    assert document["workers"] == 2
    assert [record["target"] for record in records] == ["id:save", "id:name", "id:menu", "id:covered"]
    by_target = {record["target"]: record for record in records}
    assert by_target["id:save"]["status"] == "pass" and by_target["id:save"]["cursor"] == "pointer"
    assert by_target["id:name"]["status"] == "pass" and by_target["id:name"]["cursor"] == "text"
    assert by_target["id:menu"]["status"] == "pass" and "tip" in by_target["id:menu"]["revealed"]
    assert by_target["id:covered"]["status"] == "fail" and by_target["id:covered"]["reason"] == "covered"
    assert by_target["id:covered"]["hit"]["self"] is False
    assert code == 1


@pytest.mark.browser
def test_one_worker_and_two_workers_agree():
    _skip_unless("chromium")
    targets = ["id:save", "id:menu", "id:covered"]
    serial = cursor_probe.probe(str(FIXTURE), targets, workers=1)
    parallel = cursor_probe.probe(str(FIXTURE), targets, workers=2)
    keys = ("target", "status", "reason", "hovered", "cursor", "revealed")
    assert [{key: record[key] for key in keys} for record in serial["records"]] == [
        {key: record[key] for key in keys} for record in parallel["records"]]
    assert serial["workers"] == 1 and parallel["workers"] == 2
