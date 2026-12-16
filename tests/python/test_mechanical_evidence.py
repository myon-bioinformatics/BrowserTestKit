"""Playwright-free mechanical evidence: Chromium CLI → gif.js → receipt."""
from __future__ import annotations

import importlib.util
import json
import shutil
import struct
import sys
import zlib
from pathlib import Path

import pytest

import btk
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


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    body = kind + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def _minimal_png(width: int = 1, height: int = 1) -> bytes:
    """One opaque white pixel PNG that passes ``btk.png_dimensions``."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\xff\xff\xff" * width
    return btk.PNG_SIGNATURE + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw)) + _png_chunk(b"IEND", b"")


def _minimal_pdf() -> bytes:
    """Tiny finished PDF with a terminal %%EOF (no pypdf dependency)."""
    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Count 1 /Kids [3 0 R] >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n",
    ]
    body = bytearray(header)
    offsets = []
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_at = len(body)
    size = len(objects) + 1
    body.extend(f"xref\n0 {size}\n".encode())
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode())
    body.extend(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode())
    return bytes(body)


class _FakeProc:
    """Stand-in for Chromium: never exits unless ``exit`` is set."""

    def __init__(self):
        self.pid = 2**30  # unused; killpg should fail and fall through to terminate
        self.returncode = None
        self.stopped = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15
        self.stopped = True

    def kill(self):
        self.returncode = -9
        self.stopped = True

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = -15
            self.stopped = True
        return self.returncode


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


@pytest.mark.browser
def test_mechanical_browser_lane_has_required_runtime():
    """The CI browser lane must not silently skip the real mechanical path."""
    assert _have_chrome(), "Chromium/Chrome is required by the mechanical browser lane"
    assert _have_pswb(), "PySaiyanWeBoo is required by the mechanical browser lane"
    assert _have_node(), "Node is required by the mechanical browser lane"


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


def test_artifact_complete_rejects_header_only_png_and_pdf():
    assert chromium_cli.artifact_complete("png", chromium_cli.PNG_MAGIC) is False
    assert chromium_cli.artifact_complete("pdf", chromium_cli.PDF_MAGIC) is False
    with pytest.raises(ValueError, match="header"):
        chromium_cli.check_pdf(chromium_cli.PDF_MAGIC)


def test_artifact_complete_accepts_finished_png_and_pdf():
    png = _minimal_png()
    pdf = _minimal_pdf()
    assert chromium_cli.artifact_complete("png", png) is True
    assert btk.png_dimensions(png) == (1, 1)
    assert chromium_cli.artifact_complete("pdf", pdf) is True
    chromium_cli.check_pdf(pdf)


def test_check_pdf_rejects_eof_not_at_end():
    with pytest.raises(ValueError, match="not at the end"):
        chromium_cli.check_pdf(b"%PDF-1.4\n%%EOF\ntrailer-junk")


def test_wait_artifact_header_only_does_not_stop_writer(tmp_path, monkeypatch):
    path = tmp_path / "partial.png"
    path.write_bytes(chromium_cli.PNG_MAGIC)
    proc = _FakeProc()
    stops: list = []
    monkeypatch.setattr(chromium_cli, "_stop", lambda p: stops.append(p) or setattr(p, "returncode", -15))
    monkeypatch.setattr(chromium_cli.time, "sleep", lambda _: None)
    # Force a single deadline miss after a few polls by freezing monotonic after N calls.
    ticks = {"n": 0}

    def mono():
        ticks["n"] += 1
        return 0.0 if ticks["n"] < 4 else 100.0

    monkeypatch.setattr(chromium_cli.time, "monotonic", mono)
    with pytest.raises(TimeoutError, match="complete"):
        chromium_cli._wait_artifact(path, "png", timeout=1, proc=proc)
    assert stops, "timeout path must stop the hung writer"
    assert path.read_bytes() == chromium_cli.PNG_MAGIC


def test_wait_artifact_progresses_from_partial_to_complete(tmp_path, monkeypatch):
    path = tmp_path / "growing.png"
    path.write_bytes(chromium_cli.PNG_MAGIC)
    complete = _minimal_png()
    proc = _FakeProc()
    stops: list = []
    monkeypatch.setattr(chromium_cli, "_stop", lambda p: stops.append(p) or setattr(p, "returncode", -15))
    monkeypatch.setattr(chromium_cli.time, "sleep", lambda _: None)
    polls = {"n": 0}
    real_read = Path.read_bytes

    def growing(self):
        polls["n"] += 1
        if polls["n"] >= 3:
            self.write_bytes(complete)
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", growing)
    monkeypatch.setattr(chromium_cli.time, "monotonic", lambda: 0.0)
    chromium_cli._wait_artifact(path, "png", timeout=5, proc=proc)
    assert stops, "complete artifact must stop the writer"
    assert chromium_cli.artifact_complete("png", path.read_bytes())


def test_wait_artifact_corrupt_after_exit_raises(tmp_path, monkeypatch):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"%PDF-1.4\nnot finished")
    proc = _FakeProc()
    proc.returncode = 0  # already exited
    monkeypatch.setattr(chromium_cli, "_stop", lambda p: None)
    monkeypatch.setattr(chromium_cli.time, "sleep", lambda _: None)
    monkeypatch.setattr(chromium_cli.time, "monotonic", lambda: 0.0)
    with pytest.raises(RuntimeError, match="incomplete"):
        chromium_cli._wait_artifact(path, "pdf", timeout=5, proc=proc)


def test_default_flags_omit_no_sandbox():
    assert "--no-sandbox" not in chromium_cli.DEFAULT_FLAGS


@needs_chrome
@pytest.mark.browser
def test_chromium_cli_screenshot_and_pdf(tmp_path):
    page = tmp_path / "t.html"
    page.write_text("<!doctype html><html><body style='margin:0;background:#fff'><h1 id='hi'>hello</h1></body></html>", encoding="utf-8")
    url = page.resolve().as_uri()
    png = tmp_path / "out.png"
    meta = chromium_cli.screenshot(url, png, width=640, height=480)
    assert png.is_file() and meta["width"] == 640 and meta["height"] == 480
    assert meta["sha256"] == __import__("hashlib").sha256(png.read_bytes()).hexdigest()
    assert "--no-sandbox" not in meta["argv"]
    pdf = tmp_path / "out.pdf"
    pdf_meta = chromium_cli.print_pdf(url, pdf)
    assert pdf.is_file()
    chromium_cli.check_pdf(pdf.read_bytes())
    assert pdf_meta["bytes"] > 0


@needs_chrome
@pytest.mark.browser
def test_chromium_cli_no_sandbox_opt_in(tmp_path):
    page = tmp_path / "t.html"
    page.write_text("<!doctype html><html><body>s</body></html>", encoding="utf-8")
    meta = chromium_cli.screenshot(
        page.resolve().as_uri(), tmp_path / "s.png", width=200, height=100, no_sandbox=True
    )
    assert "--no-sandbox" in meta["argv"]


@needs_encode
@pytest.mark.browser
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
@pytest.mark.browser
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
@pytest.mark.browser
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
