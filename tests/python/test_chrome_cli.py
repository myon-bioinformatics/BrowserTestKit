from __future__ import annotations

import contextlib, json, socket, struct, subprocess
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
    page = tmp_path / "page.html"
    page.write_text("<p>hi</p>", encoding="utf-8")

    calls = []
    lifecycles = []

    class FakeCdp:
        def __init__(self):
            self.events = [
                {"method": "Runtime.consoleAPICalled", "params": {"type": "log", "args": [{"value": "ok"}]}},
                {"method": "Runtime.exceptionThrown", "params": {"exceptionDetails": {"text": "Uncaught ReferenceError"}}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append(method)
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Runtime.evaluate" and params["expression"] == "throw":
                return {"exceptionDetails": {"text": "failure"}}
            if method == "Runtime.evaluate":
                return {"result": {"value": 43}}
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 500.0, "height": 900.0}, "cssLayoutViewport": {"clientWidth": 390.0}}
            if method == "Performance.getMetrics":
                return {"metrics": [{"name": "Nodes", "value": 12}, {"name": "JSHeapUsedSize", "value": 1024}]}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float, predicate=None) -> dict | None:
            params = {"frameId": "main", "loaderId": "loader", "name": "load"}
            assert predicate is None or predicate(params)
            return {"method": event_name, "params": params}

        def drain_events(self, wait_s: float) -> None:
            return None

    @contextlib.contextmanager
    def fake_open(**kwargs):
        lifecycles.append("open")
        try:
            yield {"source": "system", "path": "/fake/chrome"}, FakeCdp()
        finally:
            lifecycles.append("close")

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)

    assert btk.main(["chrome", "eval", str(page), "42 + 1"]) == 0
    assert json.loads(capsys.readouterr().out) == 43

    assert btk.main(["chrome", "console", str(page), "--fail-on-error", "--json"]) == 1
    con = json.loads(capsys.readouterr().out)
    assert con["error_count"] == 1 and len(con["messages"]) == 2

    assert btk.main(["chrome", "layout", str(page), "--width", "390", "--height", "844", "--json"]) == 0
    lay = json.loads(capsys.readouterr().out)
    assert lay["horizontal_overflow"] is True and lay["nodes"] == 12 and lay["js_heap_used_bytes"] == 1024

    calls.clear()
    lifecycles.clear()
    assert btk.main(["chrome", "inspect", str(page), "--checks", "eval", "layout", "console",
                     "--width", "390", "--height", "844", "--expression", "42 + 1",
                     "--fail-on-error"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert list(result) == ["console", "layout", "eval"]
    assert result["console"] == con and result["layout"] == lay and result["eval"]["value"] == 43
    assert lifecycles == ["open", "close"]
    assert calls.count("Runtime.enable") == calls.count("Page.navigate") == 1
    assert calls.index("Emulation.setDeviceMetricsOverride") < calls.index("Page.navigate")
    assert calls[-1] == "Runtime.evaluate"
    with pytest.raises(RuntimeError, match="JS exception"):
        btk.chrome_inspect(str(page), checks=("console", "eval"), expression="throw")
    assert lifecycles == ["open", "close", "open", "close"]

    # Reject incompatible selections before opening any browser.
    for options in ({"checks": ()}, {"checks": ("console", "console")}, {"checks": ("unknown",)},
                    {"checks": ("eval",)}, {"checks": ("layout",), "expression": "1"},
                    {"width": 0}, {"limit": 0}, {"timeout_s": 0}, {"timeout_s": float("nan")},
                    {"budget_ms": -1}):
        with pytest.raises(ValueError):
            btk.chrome_inspect(str(page), **options)
    assert lifecycles == ["open", "close", "open", "close"]


def test_chrome_cdp_slices_a11y_and_net(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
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
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Accessibility.getFullAXTree":
                return {"nodes": [
                    {"ignored": False, "role": {"value": "button"}, "name": {"value": "Go"}},
                    {"ignored": True, "role": {"value": "button"}, "name": {"value": "Hidden"}},
                    {"ignored": False, "role": {"value": "link"}, "name": {"value": "Home"}},
                ]}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float, predicate=None) -> dict | None:
            params = {"frameId": "main", "loaderId": "loader", "name": "load"}
            assert predicate is None or predicate(params)
            return {"method": event_name, "params": params}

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
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Network.getCookies":
                return {"cookies": [{"name": "sid", "domain": "example.com", "path": "/", "httpOnly": True, "secure": True, "sameSite": "Lax", "value": "secret"}]}
            if method == "Runtime.evaluate":
                return {"result": {"value": {"localStorage": ["k1"], "sessionStorage": ["k2"]}}}
            return {}

        def wait_for_event(self, event_name: str, *, timeout_s: float, predicate=None) -> dict | None:
            params = {"frameId": "main", "loaderId": "loader", "name": "load"}
            assert predicate is None or predicate(params)
            return {"method": event_name, "params": params}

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


def test_chrome_patch_and_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import base64
    page = tmp_path / "page.html"
    page.write_text("<div id='box'>old</div>", encoding="utf-8")
    fake_png = base64.b64encode(b"\x89PNG\r\n\x1a\npatched").decode("ascii")

    class FakeCdp:
        def __init__(self):
            self.events = []

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                return {"frameId": "main"}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if expr == "document.title":
                    return {"result": {"value": "Snippet"}}
                return {"result": {"value": {"matched": 1, "html": "<html><body><section id='box' data-x='1'>new</section></body></html>"}}}
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 390.0, "height": 844.0}, "cssLayoutViewport": {"clientWidth": 390.0}}
            if method == "Page.captureScreenshot":
                return {"data": fake_png}
            return {}

        def drain_events(self, wait_s: float) -> None:
            return None

    @contextlib.contextmanager
    def fake_open(**kwargs):
        yield {"source": "system", "path": "/fake/chrome"}, FakeCdp()

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)

    shot = tmp_path / "patched.png"
    assert btk.main(["chrome", "patch", str(page), "#box", "--tag", "section", "--attr", "data-x=1", "--shot", str(shot), "--json"]) == 0
    patched = json.loads(capsys.readouterr().out)
    assert patched["matched"] == 1 and "<section" in patched["html"] and shot.read_bytes().startswith(b"\x89PNG")

    prev_png = tmp_path / "prev.png"
    info = btk.chrome_preview("-", out=prev_png, width=390, height=844, stdin_html="<h1>Hi</h1>")
    assert info["title"] == "Snippet" and info["horizontal_overflow"] is False and prev_png.read_bytes().startswith(b"\x89PNG")
def _server_frame(payload: bytes, opcode=1, fin=True):
    head = bytes([(0x80 if fin else 0) | opcode])
    length = len(payload)
    if length < 126:
        return head + bytes([length]) + payload
    if length < 65536:
        return head + bytes([126]) + struct.pack("!H", length) + payload
    return head + bytes([127]) + struct.pack("!Q", length) + payload


@pytest.mark.parametrize("size,split", [(10, 1), (10, 4), (128, 3), (66000, 7), (66000, 20)])
def test_cdp_drain_resumes_partial_frame(size, split):
    # Construct only transport state; a connected socket replaces the HTTP handshake.
    left, right = socket.socketpair()
    with left, right:
        left.settimeout(1)
        client = btk._CdpLiteClient.__new__(btk._CdpLiteClient)
        client._sock, client._buf, client._message_chunks = left, bytearray(), []
        client._next_id, client.events = 0, []
        event = {"method": "Example.event", "params": {"text": "x" * size}}
        frame = _server_frame(json.dumps(event).encode())
        right.sendall(frame[:split])
        client.drain_events(0.01)
        assert client.events == []
        right.sendall(frame[split:] + _server_frame(b'{"id":1,"result":{"ok":true}}'))
        assert client.call("Example.command") == {"ok": True}
        assert client.events == [event]
        assert left.gettimeout() == 1


def test_cdp_drain_resumes_fragmented_message():
    left, right = socket.socketpair()
    with left, right:
        left.settimeout(1)
        client = btk._CdpLiteClient.__new__(btk._CdpLiteClient)
        client._sock, client._buf, client._message_chunks = left, bytearray(), []
        client._next_id, client.events = 0, []
        right.sendall(_server_frame(b'{"method":"Example.', fin=False))
        client.drain_events(0.01)
        assert client.events == []
        # Control frames can arrive between fragments.
        right.sendall(_server_frame(b"ping", opcode=9) + _server_frame(b'event"}', opcode=0)
                      + _server_frame(b'{"id":1,"result":{"ok":true}}'))
        assert client.call("Example.command") == {"ok": True}
        assert client.events == [{"method": "Example.event"}]


@pytest.mark.parametrize(
    "navigation,events,error",
    [
        ({"frameId": "main", "loaderId": "next"}, ["old", "child", "dom", "next"], None),
        ({"frameId": "main", "loaderId": "next"}, ["old", "child", "dom"], "timed out"),
        ({"frameId": "main", "errorText": "net::ERR_FAILED"}, [], "net::ERR_FAILED"),
        ({"frameId": "main", "isDownload": True}, [], "download"),
        ({}, [], "no frame ID"),
        ({"frameId": "main"}, [], None),
    ],
)
def test_cdp_navigation_matches_loader_and_releases_on_failure(monkeypatch, navigation, events, error):
    calls = []
    lifecycles = []

    class FakeCdp:
        def call(self, method, params=None):
            calls.append(method)
            if method == "Page.navigate":
                return navigation
            if method == "Runtime.evaluate":
                return {"result": {"value": "ready"}}
            return {}

        def wait_for_event(self, event_name, *, timeout_s, predicate):
            assert event_name == "Page.lifecycleEvent"
            expected = {
                "old": {"frameId": "main", "loaderId": "old", "name": "load"},
                "child": {"frameId": "child", "loaderId": "next", "name": "load"},
                "dom": {"frameId": "main", "loaderId": "next", "name": "DOMContentLoaded"},
                "next": {"frameId": "main", "loaderId": "next", "name": "load"},
            }
            for name in events:
                if predicate(expected[name]):
                    assert name == "next"
                    return {"method": event_name, "params": expected[name]}
            return None

        def drain_events(self, wait_s):
            calls.append("drain")

    @contextlib.contextmanager
    def fake_open(**kwargs):
        lifecycles.append("open")
        try:
            yield {}, FakeCdp()
        finally:
            lifecycles.append("close")

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)
    if error:
        with pytest.raises(RuntimeError, match=error):
            btk.chrome_eval("about:blank", "1", budget_ms=10)
        assert "Runtime.evaluate" not in calls and "drain" not in calls
    else:
        assert btk.chrome_eval("about:blank", "1", budget_ms=10)["value"] == "ready"
        assert calls[-2:] == ["drain", "Runtime.evaluate"]
    assert calls.index("Page.setLifecycleEventsEnabled") < calls.index("Page.navigate")
    assert lifecycles == ["open", "close"]


def test_cdp_frames_are_opt_in_and_read_before_eval(monkeypatch, capsys):
    calls = []
    frame_tree = {
        "frame": {"id": "random1", "url": "https://user:password@example.test/final?secret=token", "urlFragment": "#part", "loaderId": "random2"},
        "childFrames": [{"frame": {"id": "random3", "url": "about:srcdoc", "name": "preview",
                                  "mimeType": "text/html", "securityOrigin": "https://example.test"}}],
    }

    class FakeCdp:
        def call(self, method, params=None):
            calls.append(method)
            if method == "Page.navigate":
                return {"frameId": "main"}
            if method == "Page.getFrameTree":
                return {"frameTree": frame_tree}
            if method == "Runtime.evaluate":
                return {"result": {"value": "ok"}}
            return {}

        def drain_events(self, wait_s):
            pass

    @contextlib.contextmanager
    def fake_open(**kwargs):
        yield {"source": "fake"}, FakeCdp()

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)
    assert btk.main(["chrome", "inspect", "https://example.test/start", "--checks", "eval", "frames",
                     "--expression", "'ok'"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert list(result) == ["frames", "eval"]
    frames = result["frames"]
    assert frames["target"] == "https://example.test/start"
    assert frames["document_url"] == "https://example.test/final"
    assert frames["child_frames"] == 1 and frames["truncated"] is False
    assert frames["items"] == [{
        "name": "preview", "url": "about:srcdoc", "origin": "https://example.test",
        "address": "frame:1>", "contents": "not_entered",
    }]
    assert "random" not in json.dumps(frames)
    assert calls.count("Page.navigate") == 1
    assert calls[-2:] == ["Page.getFrameTree", "Runtime.evaluate"]
    assert "frames" not in btk._CHROME_DEFAULT_CHECKS


@pytest.mark.browser
def test_chrome_cdp_slices_with_real_chromium(tmp_path: Path, capsys) -> None:
    """Compare the same fixture, viewport and budget in isolated measured commands."""
    import sys

    page = tmp_path / "cdp.html"
    page.write_text(
        """<!doctype html>
<meta charset="utf-8">
<style>html, body { margin: 0 } #wide { width: 900px; height: 40px }</style>
<div id="wide">ready</div><button>Go</button>
<img src="missing.png" alt="missing">
<script>console.log("ready-log"); console.error("expected-error")</script>
""",
        encoding="utf-8",
    )
    # Both modes use the same observation functions and explicitly identical parameters.
    # The arbitrary eval changes the page after all passive observations.
    script = """
import json, sys
from unittest.mock import patch
import btk
checks = ("console", "net", "layout", "a11y", "eval")
expression = '(() => { const el = document.querySelector("#wide"); const value = el.textContent; el.remove(); console.error("eval-only"); return value })()'
def observe(selected):
    return btk.chrome_inspect(sys.argv[1], checks=selected, width=390, height=844,
                              budget_ms=300, role="button",
                              expression=expression if "eval" in selected else None)
with patch("btk._open_cdp_page", wraps=btk._open_cdp_page) as launch:
    if sys.argv[2] == "independent":
        result = {}
        for check in checks:
            result.update(observe((check,)))
    else:
        result = observe(checks)
    print(json.dumps({"launches": launch.call_count, "result": result}))
"""
    evidence = {}
    for mode in ("independent", "shared"):
        report = tmp_path / f"{mode}.json"
        completed = subprocess.run(
            [sys.executable, "-m", "btklib.nano_resources", str(report), "--",
             sys.executable, "-c", script, str(page), mode],
            check=True, capture_output=True, text=True, timeout=180,
        )
        data = json.loads(completed.stdout)
        evidence[mode] = {**json.loads(report.read_text(encoding="utf-8")), **data}
    independent, shared = (evidence[name]["result"] for name in ("independent", "shared"))
    assert evidence["independent"]["launches"] == 5
    assert evidence["shared"]["launches"] == 1
    for result in (independent, shared):
        assert result["eval"]["value"] == "ready"
        assert any(msg["text"] == "ready-log" for msg in result["console"]["messages"])
        assert any("expected-error" in msg["text"] for msg in result["console"]["errors"])
        assert not any("eval-only" in msg["text"] for msg in result["console"]["messages"])
        assert result["layout"]["horizontal_overflow"] is True
        assert result["layout"]["content_size"]["width"] >= 900
        assert result["layout"]["nodes"] > 0
        assert result["layout"]["js_heap_used_bytes"] > 0
        assert result["a11y"]["nodes"] == [{"role": "button", "name": "Go"}]
        assert any(r["url"].endswith("missing.png") and r["failed"] for r in result["net"]["requests"])
    for key in ("viewport", "content_size", "horizontal_overflow"):
        assert independent["layout"][key] == shared["layout"][key]
    assert independent["eval"]["value"] == shared["eval"]["value"]
    assert independent["a11y"]["nodes"] == shared["a11y"]["nodes"]
    for key in ("messages", "errors"):
        assert sorted(json.dumps(x, sort_keys=True) for x in independent["console"][key]) == sorted(
            json.dumps(x, sort_keys=True) for x in shared["console"][key])
    for key in ("requests", "errors"):
        assert sorted(json.dumps(x, sort_keys=True) for x in independent["net"][key]) == sorted(
            json.dumps(x, sort_keys=True) for x in shared["net"][key])

    # Existing nano_resources uses the locked yourself provider. CPU and RSS
    # retain its measurement scope; timing and heap are observed, not equality gates.
    receipt = {mode: {key: row[key] for key in ("launches", "wall_seconds", "cpu_seconds",
                                               "peak_process_rss_bytes", "scope")}
               for mode, row in evidence.items()}
    with capsys.disabled():
        print("CDP_COMPARISON " + json.dumps(receipt, sort_keys=True))

@pytest.mark.browser
def test_cdp_frames_storage_isolation_and_failure_cleanup(tmp_path, monkeypatch):
    page = tmp_path / "page.html"
    page.write_text("""<!doctype html><title>parent</title>
<iframe name="preview" src="child.html"></iframe>
<script>localStorage.setItem("initial", "value"); document.cookie = "sid=secret-fixture";</script>
""", encoding="utf-8")
    (tmp_path / "child.html").write_text("<!doctype html><title>child</title>", encoding="utf-8")
    profiles, processes, clients = [], [], []
    mkdtemp, popen, client_type = btk.tempfile.mkdtemp, btk.subprocess.Popen, btk._CdpLiteClient

    def track_profile(*args, **kwargs):
        profile = mkdtemp(*args, **kwargs)
        if kwargs.get("prefix") == "btk-cdp-":
            profiles.append(Path(profile))
        return profile

    def track_process(*args, **kwargs):
        proc = popen(*args, **kwargs)
        processes.append(proc)
        return proc

    def track_client(*args, **kwargs):
        client = client_type(*args, **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(btk.tempfile, "mkdtemp", track_profile)
    monkeypatch.setattr(btk.subprocess, "Popen", track_process)
    monkeypatch.setattr(btk, "_CdpLiteClient", track_client)

    with btk.serve_static(tmp_path) as base:
        url = base + "/page.html"
        checks = ("eval", "frames", "storage")
        result = btk.chrome_inspect(url, checks=checks, expression="""
(() => { localStorage.setItem("eval-only", "1"); document.cookie = "eval-only=1";
         document.querySelector("iframe").remove(); return document.title; })()
""")
        assert list(result) == ["storage", "frames", "eval"]
        assert result["eval"]["value"] == "parent"
        assert result["frames"]["document_url"] == url
        assert result["frames"]["child_frames"] == 1
        child = result["frames"]["items"][0]
        assert child["url"] == base + "/child.html"
        assert child["name"] == "preview"
        assert result["storage"]["local_storage_keys"] == ["initial"]
        assert [c["name"] for c in result["storage"]["cookies"]] == ["sid"]
        assert "secret-fixture" not in json.dumps(result["storage"])
        fresh = btk.chrome_inspect(url, checks=("frames", "storage"))
        assert fresh["storage"] == result["storage"]
        assert fresh["frames"] == result["frames"]
        patched = btk.chrome_patch(url, "iframe", tag="section", attrs=["data-state=patched"],
                                   shot=tmp_path / "patch.png", width=390, height=844)
        assert patched["matched"] == 1 and 'data-state="patched"' in patched["html"]
        assert (tmp_path / "patch.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        preview = btk.chrome_preview("-", stdin_html="<title>preview</title><script>console.error('preview-error')</script>",
                                     out=tmp_path / "preview.png", width=390, height=844)
        assert preview["title"] == "preview" and preview["error_count"] == 1
        assert (tmp_path / "preview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        with pytest.raises(RuntimeError, match="JS exception"):
            btk.chrome_inspect(url, checks=("frames", "eval"), expression="throw new Error('failure')")
        with pytest.raises(RuntimeError, match="navigation failed"):
            btk.chrome_inspect((tmp_path / "does-not-exist.html").as_uri(), checks=("frames",))

    assert len(profiles) == len(clients) == 6
    assert len(set(profiles)) == 6
    assert all(not profile.exists() for profile in profiles)
    assert all(proc.poll() is not None for proc in processes)
    assert all(client._sock.fileno() == -1 for client in clients)
