from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import btk


def test_chromium_target_accepts_urls_and_existing_files(tmp_path: Path) -> None:
    page = tmp_path / "index.html"
    page.write_text("<h1>ok</h1>", encoding="utf-8")
    assert btk._chromium_target("https://example.com/a") == "https://example.com/a"
    assert btk._chromium_target("file:///tmp/x.html") == "file:///tmp/x.html"
    assert btk._chromium_target(str(page)) == page.resolve().as_uri()
    with pytest.raises(FileNotFoundError):
        btk._chromium_target(str(tmp_path / "missing.html"))


def test_chrome_cli_which_dom_shot_pdf_with_fake_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fake = tmp_path / "fake-chrome"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    page = tmp_path / "page.html"
    page.write_text("<h1>hello</h1>", encoding="utf-8")

    def fake_run(cmd, *, capture_output, text, errors="replace", timeout):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "Chromium 158.0.0.0\n", "")
        if "--dump-dom" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "<html><body><h1>hello</h1></body></html>", "")
        for arg in cmd:
            if arg.startswith("--screenshot="):
                out = Path(arg.split("=", 1)[1])
                out.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            elif arg.startswith("--print-to-pdf="):
                out = Path(arg.split("=", 1)[1])
                out.write_bytes(b"%PDF-1.4\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(btk.subprocess, "run", fake_run)

    assert btk.main(["chrome", "which", "--executable", str(fake), "--json"]) == 0
    which_out = json.loads(capsys.readouterr().out)
    assert which_out["source"] == "explicit"
    assert which_out["version"] == "Chromium 158.0.0.0"

    assert btk.main(["chrome", "dom", str(page), "--executable", str(fake)]) == 0
    assert "<h1>hello</h1>" in capsys.readouterr().out

    shot = tmp_path / "shot.png"
    assert btk.main(["chrome", "shot", str(page), "--out", str(shot), "--width", "640", "--height", "480", "--executable", str(fake), "--json"]) == 0
    shot_out = json.loads(capsys.readouterr().out)
    assert shot_out["width"] == 640 and shot_out["height"] == 480 and shot.read_bytes().startswith(b"\x89PNG")

    pdf = tmp_path / "out.pdf"
    assert btk.main(["chrome", "pdf", str(page), "--out", str(pdf), "--executable", str(fake), "--json"]) == 0
    pdf_out = json.loads(capsys.readouterr().out)
    assert pdf_out["bytes"] > 0 and pdf.read_bytes().startswith(b"%PDF")


def test_chrome_cli_missing_executable_and_invalid_dimensions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>", encoding="utf-8")
    monkeypatch.setattr(btk, "find_browser", lambda *a, **k: {"source": "missing", "path": None})
    monkeypatch.setattr(btk, "browser_roots", lambda: [])
    assert btk.main(["chrome", "which"]) == 1
    assert "no Chromium" in capsys.readouterr().err

    fake = tmp_path / "fake-chrome"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    assert btk.main(["chrome", "shot", str(page), "--out", str(tmp_path / "x.png"), "--width", "0", "--executable", str(fake)]) == 1
    assert "positive" in capsys.readouterr().err


def test_chrome_cdp_slices_eval_console_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import contextlib
    page = tmp_path / "page.html"
    page.write_text("<p>hi</p>", encoding="utf-8")

    class FakeCdp:
        def __init__(self):
            self.events = [
                {"method": "Runtime.consoleAPICalled", "params": {"type": "log", "args": [{"value": "ok"}]}},
                {"method": "Runtime.exceptionThrown", "params": {"exceptionDetails": {"text": "Uncaught ReferenceError"}}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Runtime.evaluate":
                return {"result": {"value": 43}}
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 500.0, "height": 900.0}, "cssLayoutViewport": {"clientWidth": 390.0}}
            if method == "Performance.getMetrics":
                return {"metrics": [{"name": "Nodes", "value": 12}, {"name": "JSHeapUsedSize", "value": 1024}]}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float) -> dict | None:
            return {"method": event_name}

        def drain_events(self, wait_s: float) -> None:
            return None

    @contextlib.contextmanager
    def fake_open(**kwargs):
        yield {"source": "system", "path": "/fake/chrome"}, FakeCdp()

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)

    assert btk.main(["chrome", "eval", str(page), "42 + 1"]) == 0
    assert json.loads(capsys.readouterr().out) == 43

    assert btk.main(["chrome", "console", str(page), "--fail-on-error", "--json"]) == 1
    con = json.loads(capsys.readouterr().out)
    assert con["error_count"] == 1 and len(con["messages"]) == 2

    assert btk.main(["chrome", "layout", str(page), "--width", "390", "--height", "844", "--json"]) == 0
    lay = json.loads(capsys.readouterr().out)
    assert lay["horizontal_overflow"] is True and lay["nodes"] == 12 and lay["js_heap_used_bytes"] == 1024


def test_chrome_cdp_slices_a11y_and_net(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import contextlib
    page = tmp_path / "page.html"
    page.write_text("<button>Go</button>", encoding="utf-8")

    class FakeCdp:
        def __init__(self):
            self.events = [
                {"method": "Network.requestWillBeSent", "params": {"requestId": "1", "type": "Document", "request": {"url": "file:///p.html", "method": "GET"}}},
                {"method": "Network.responseReceived", "params": {"requestId": "1", "response": {"status": 200, "mimeType": "text/html"}}},
                {"method": "Network.requestWillBeSent", "params": {"requestId": "2", "type": "Image", "request": {"url": "file:///x.png", "method": "GET"}}},
                {"method": "Network.loadingFailed", "params": {"requestId": "2", "errorText": "net::ERR_FILE_NOT_FOUND"}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Accessibility.getFullAXTree":
                return {"nodes": [
                    {"ignored": False, "role": {"value": "button"}, "name": {"value": "Go"}},
                    {"ignored": True, "role": {"value": "button"}, "name": {"value": "Hidden"}},
                    {"ignored": False, "role": {"value": "link"}, "name": {"value": "Home"}},
                ]}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float) -> dict | None:
            return {"method": event_name}

        def drain_events(self, wait_s: float) -> None:
            return None

    @contextlib.contextmanager
    def fake_open(**kwargs):
        yield {"source": "system", "path": "/fake/chrome"}, FakeCdp()

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)

    assert btk.main(["chrome", "a11y", str(page), "--role", "button", "--json"]) == 0
    a11y = json.loads(capsys.readouterr().out)
    assert a11y["count"] == 1 and a11y["nodes"] == [{"role": "button", "name": "Go"}]

    assert btk.main(["chrome", "net", str(page), "--fail-on-error", "--json"]) == 1
    net = json.loads(capsys.readouterr().out)
    assert net["request_count"] == 2 and net["error_count"] == 1 and net["errors"][0]["error"] == "net::ERR_FILE_NOT_FOUND"


def test_chrome_security_storage_and_ext(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import contextlib
    page = tmp_path / "page.html"
    page.write_text("<p>s</p>", encoding="utf-8")

    class FakeCdp:
        def __init__(self):
            self.events = [
                {"method": "Security.securityStateChanged", "params": {"securityState": "secure"}},
                {"method": "Network.responseReceived", "params": {"response": {"securityDetails": {
                    "protocol": "TLS 1.3", "cipher": "AES_128_GCM", "subjectName": "example.com", "issuer": "CA"}}}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Network.getCookies":
                return {"cookies": [{"name": "sid", "domain": "example.com", "path": "/", "httpOnly": True, "secure": True, "sameSite": "Lax", "value": "secret"}]}
            if method == "Runtime.evaluate":
                return {"result": {"value": {"localStorage": ["k1"], "sessionStorage": ["k2"]}}}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float) -> dict | None:
            return {"method": event_name}

        def drain_events(self, wait_s: float) -> None:
            return None

    @contextlib.contextmanager
    def fake_open(**kwargs):
        yield {"source": "system", "path": "/fake/chrome"}, FakeCdp()

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)

    assert btk.main(["chrome", "security", str(page), "--json"]) == 0
    sec = json.loads(capsys.readouterr().out)
    assert sec["security_state"] == "secure" and sec["certificate"]["protocol"] == "TLS 1.3"

    assert btk.main(["chrome", "storage", str(page), "--json"]) == 0
    raw_stg = capsys.readouterr().out
    assert "secret" not in raw_stg
    stg = json.loads(raw_stg)
    assert stg["cookie_count"] == 1 and stg["local_storage_keys"] == ["k1"] and stg["session_storage_keys"] == ["k2"]

    ext_dir = tmp_path / "ext"
    ext_dir.mkdir()
    (ext_dir / "manifest.json").write_text(json.dumps({"manifest_version": 3, "name": "Ext", "version": "1.0", "background": {"service_worker": "missing.js"}}), encoding="utf-8")
    assert btk.main(["chrome", "ext", str(ext_dir), "--json"]) == 1
    ext_fail = json.loads(capsys.readouterr().out)
    assert ext_fail["valid"] is False and ext_fail["missing_files"] == ["missing.js"]

    (ext_dir / "missing.js").write_text("// ok", encoding="utf-8")
    assert btk.main(["chrome", "ext", str(ext_dir), "--json"]) == 0
    ext_ok = json.loads(capsys.readouterr().out)
    assert ext_ok["valid"] is True and ext_ok["missing_files"] == []


@pytest.mark.browser
def test_chrome_cdp_slices_with_real_chromium(tmp_path: Path) -> None:
    """Exercise the stdlib WebSocket/CDP path, not the FakeCdp unit seam."""
    page = tmp_path / "cdp.html"
    page.write_text(
        """<!doctype html>
<meta charset="utf-8">
<style>html, body { margin: 0 } #wide { width: 900px; height: 40px }</style>
<div id="wide">ready</div>
<script>console.log("ready-log"); console.error("expected-error")</script>
""",
        encoding="utf-8",
    )

    evaluated = btk.chrome_eval(str(page), "document.querySelector('#wide').textContent")
    assert evaluated["value"] == "ready"

    console = btk.chrome_console(str(page), budget_ms=300)
    assert any(msg["text"] == "ready-log" for msg in console["messages"])
    assert any("expected-error" in msg["text"] for msg in console["errors"])

    layout = btk.chrome_layout(str(page), width=390, height=844)
    assert layout["horizontal_overflow"] is True
    assert layout["content_size"]["width"] >= 900
    assert layout["nodes"] > 0
    assert layout["js_heap_used_bytes"] > 0
