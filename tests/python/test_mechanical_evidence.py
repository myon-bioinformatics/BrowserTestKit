"""Playwright-free mechanical evidence: Chromium CLI → gif.js → receipt."""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from btklib.vendor_sources import cli_args

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    path = ROOT / "btklib" / f"{name}.png" if False else ROOT / "btklib" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, ROOT / "btklib" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


chromium_cli = _load("chromium_cli")
mechanical = _load("mechanical_evidence")


def _have_chrome() -> bool:
    try:
        chromium_cli.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


def _have_pswb() -> bool:
    return importlib.util.find_spec("pysaiyanweboo") is not None


def _have_node() -> bool:
    return shutil.which("node") is not None


needs_chrome = pytest.mark.skipif(not _have_chrome(), reason="Chromium/Chrome not installed")
needs_encode = pytest.mark.skipif(
    not (_have_chrome() and _have_pswb() and _have_node()),
    reason="needs Chromium + PySaiyanWeBoo + Node for mechanical GIF",
)


def test_split_paged_html_on_btk_markers():
    html = "<p>one</p><!-- btk:page --><p>two</p><!-- btk:page --><p>three</p>"
    pages = mechanical.split_paged_html(html)
    assert len(pages) == 3
    assert "one" in pages[0] and "two" in pages[1] and "three" in pages[2]
    assert all("<html" in p.lower() for p in pages)


def test_split_paged_html_single_document():
    html = "<!doctype html><html><body><h1>only</h1></body></html>"
    assert mechanical.split_paged_html(html) == [html]


def test_check_plan_rejects_interactive_steps():
    with pytest.raises(ValueError, match="interactive"):
        mechanical.check_plan([{"url": "/x", "viewport": "100x100", "steps": [{"click": "#a"}]}])


def test_shots_from_trail_uses_route_trail():
    registry = (ROOT / "fixtures/route_trail_registry.json").read_text(encoding="utf-8")
    shots = mechanical.shots_from_trail(
        "🏠 → 🗺", registry, base="http://127.0.0.1:9/", hash_routing=True, viewport="400x300"
    )
    assert [s["url"] for s in shots] == ["http://127.0.0.1:9/#/", "http://127.0.0.1:9/#/hub"]
    assert shots[0]["viewport"] == "400x300"


@needs_chrome
def test_chromium_cli_screenshot_and_pdf(tmp_path):
    page = tmp_path / "t.html"
    page.write_text("<!doctype html><html><body style='margin:0;background:#fff'><h1 id='hi'>hello</h1></body></html>", encoding="utf-8")
    url = page.resolve().as_uri()
    png = tmp_path / "out.png"
    meta = chromium_cli.screenshot(url, png, width=640, height=480)
    assert png.is_file() and meta["width"] == 640 and meta["height"] == 480
    assert meta["sha256"] == __import__("hashlib").sha256(png.read_bytes()).hexdigest()
    pdf = tmp_path / "out.pdf"
    pdf_meta = chromium_cli.print_pdf(url, pdf)
    assert pdf.is_file() and pdf.read_bytes()[:4] == b"%PDF" and pdf_meta["bytes"] > 0


@needs_encode
def test_mechanical_record_plan_stills_and_gif(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "a.html").write_text("<!doctype html><html><body style='background:#e3f2fd'><h1>A</h1></body></html>", encoding="utf-8")
    (site / "b.html").write_text("<!doctype html><html><body style='background:#fff3e0'><h1>B</h1></body></html>", encoding="utf-8")
    out = tmp_path / "demo.gif"
    stills = tmp_path / "stills"
    receipt = mechanical.record(
        out,
        [
            {"label": "A", "url": "/a.html", "viewport": "400x300"},
            {"label": "B", "url": "/b.html", "viewport": "400x300"},
        ],
        serve_dir=site,
        stills=stills,
        force=True,
        hold_ms=200,
        last_hold_ms=400,
    )
    assert out.is_file() and out.read_bytes()[:6] == b"GIF89a"
    assert receipt["schema"] == mechanical.SCHEMA
    assert receipt["driver"] == "chromium-cli"
    assert receipt["summary"] == {"pass": 2, "fail": 0}
    assert receipt["frames"] >= 1
    assert (out.with_suffix(".json")).is_file()
    assert list(stills.glob("*.png"))


@needs_encode
def test_mechanical_paged_html_and_pdf(tmp_path):
    html = tmp_path / "pages.html"
    html.write_text(
        "<!doctype html><html><head><style>@media print{.break{break-after:page}}</style></head>"
        "<body><div>page1</div><!-- btk:page --><div>page2</div></body></html>",
        encoding="utf-8",
    )
    out = tmp_path / "pages.gif"
    pdf = tmp_path / "pages.pdf"
    code = mechanical.main([
        str(out),
        "--paged-html", str(html),
        "--pdf", str(pdf),
        "--viewport", "480x360",
        "--force",
        "--hold", "150",
        "--last-hold", "300",
    ])
    assert code == 0
    assert out.is_file() and pdf.is_file() and pdf.read_bytes()[:4] == b"%PDF"
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert receipt["summary"]["pass"] == 2 and receipt["pdf"] == pdf.name


@needs_encode
def test_mechanical_emoji_trail(tmp_path):
    # Serve the route_trail fixture; hash routes map to the same fixture file via query-less hash.
    site = tmp_path / "site"
    shutil.copytree(ROOT / "fixtures", site)
    # Minimal pages at hash destinations: the fixture is a SPA; for mechanical capture use
    # distinct static files named by route.
    (site / "index.html").write_text("<!doctype html><html><body><h1>home</h1></body></html>", encoding="utf-8")
    (site / "hub.html").write_text("<!doctype html><html><body><h1>hub</h1></body></html>", encoding="utf-8")
    registry = {"/": "🏠", "/hub.html": "🗺"}
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(registry), encoding="utf-8")
    out = tmp_path / "trail.gif"
    code = mechanical.main([
        str(out),
        "--serve", str(site),
        "--trail", "🏠 → 🗺",
        "--registry", str(reg),
        "--path-routing",
        "--viewport", "360x240",
        "--force",
        "--hold", "120",
        "--last-hold", "240",
    ])
    assert code == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert receipt["summary"]["pass"] == 2
    assert [s["label"] for s in receipt["shots"]] == ["🏠", "🗺"]


def test_help_runs():
    result = cli_args.run_command(
        cli_args.Command((sys.executable, "-m", "btklib.mechanical_evidence", "--help")),
        cwd=ROOT,
        timeout=30,
        env=cli_args.build_env({"PYTHONPATH": str(ROOT)}),
    )
    assert result.returncode == 0
    assert "Playwright-free" in result.stdout or "chromium-cli" in result.stdout.lower()
