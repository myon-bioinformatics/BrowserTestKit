from __future__ import annotations

import base64
import contextlib
import socket
import json
import os
import struct
import zlib
import subprocess
from pathlib import Path

import pytest

import btk

ROOT = Path(__file__).resolve().parents[2]


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    body = kind + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def _minimal_png(width: int = 1, height: int = 1) -> bytes:
    """Opaque white PNG that passes ``btk.png_dimensions``."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = (b"\x00" + b"\xff\xff\xff" * width) * height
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


class FakeCdpPage:
    """Scripted CDP page for btk's chrome commands: subclasses answer call(); every load wait succeeds at once."""

    def __init__(self):
        self.events = []

    def wait_for_event(self, event_name: str, *, timeout_s: float, predicate=None) -> dict | None:
        params = {"frameId": "main", "loaderId": "loader", "name": "load"}
        assert predicate is None or predicate(params)
        return {"method": event_name, "params": params}

    def drain_events(self, wait_s: float) -> None:
        return None


def use_fake_cdp(monkeypatch: pytest.MonkeyPatch, make, lifecycles: list | None = None) -> None:
    """Route btk's CDP page opener to make() on a system Chrome; lifecycles, when given, records open/close."""
    @contextlib.contextmanager
    def fake_open(**kwargs):
        if lifecycles is not None:
            lifecycles.append("open")
        try:
            yield {"source": "system", "path": "/fake/chrome"}, make()
        finally:
            if lifecycles is not None:
                lifecycles.append("close")

    monkeypatch.setattr(btk, "_open_cdp_page", fake_open)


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


def test_chromium_target_accepts_urls_and_existing_files(tmp_path: Path) -> None:
    page = tmp_path / "index.html"
    page.write_text("<h1>ok</h1>", encoding="utf-8")
    assert btk._chromium_target("https://example.com/a") == "https://example.com/a"
    assert btk._chromium_target("file:///tmp/x.html") == "file:///tmp/x.html"
    assert btk._chromium_target(str(page)) == page.resolve().as_uri()
    with pytest.raises(FileNotFoundError):
        btk._chromium_target(str(tmp_path / "missing.html"))


def test_chrome_cli_which_dom_shot_pdf_with_fake_binary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("BTK_CHROMIUM_NO_SANDBOX", raising=False)
    fake = tmp_path / "fake-chrome"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    page = tmp_path / "page.html"
    page.write_text("<h1>hello</h1>", encoding="utf-8")

    def fake_run(cmd, *, capture_output, text, errors="replace", timeout):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "Chromium 158.0.0.0\n", "")
        if "--dump-dom" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "<html><body><h1>hello</h1></body></html>", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    commands = []
    def fake_popen(cmd, **kwargs):
        commands.append(cmd)
        for arg in cmd:
            if arg.startswith("--screenshot="):
                Path(arg.split("=", 1)[1]).write_bytes(_minimal_png(640, 480))
            elif arg.startswith("--print-to-pdf="):
                Path(arg.split("=", 1)[1]).write_bytes(_minimal_pdf())
        proc = _FakeProc()
        proc.returncode = 0
        return proc

    monkeypatch.setattr(btk.subprocess, "Popen", fake_popen)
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
    assert shot_out["width"] == 640 and shot_out["height"] == 480 and btk.png_dimensions(shot.read_bytes()) == (640, 480)
    assert shot_out["path"] == str(shot.resolve()) and shot_out["sha256"] == btk.hashlib.sha256(shot.read_bytes()).hexdigest()

    pdf = tmp_path / "out.pdf"
    assert btk.main(["chrome", "pdf", str(page), "--out", str(pdf), "--executable", str(fake), "--json"]) == 0
    pdf_out = json.loads(capsys.readouterr().out)
    assert pdf_out["bytes"] > 0 and pdf_out["path"] == str(pdf.resolve())
    btk.check_pdf(pdf.read_bytes())
    assert "--no-sandbox" not in commands[0]
    meta = btk.chrome_screenshot(str(page), out=shot, width=640, height=480, no_sandbox=True, budget_ms=100, executable=fake)
    assert "--no-sandbox" in meta["argv"] and "--virtual-time-budget=100" in meta["argv"]
    profiles = [next(arg.split("=", 1)[1] for arg in cmd if arg.startswith("--user-data-dir=")) for cmd in commands]
    assert len(set(profiles)) == len(profiles) and not any(Path(path).exists() for path in profiles)

    # A previous complete file must not satisfy a failed new capture.
    stopped = []
    def incomplete(cmd, **kwargs):
        assert not shot.exists()
        shot.write_bytes(btk.PNG_SIGNATURE)
        proc = _FakeProc()
        return proc
    monkeypatch.setattr(btk.subprocess, "Popen", incomplete)
    monkeypatch.setattr(btk, "_stop_chromium", lambda proc: stopped.append(proc))
    ticks = iter((0.0, 2.0))
    monkeypatch.setattr(btk.time, "monotonic", lambda: next(ticks))
    with pytest.raises(TimeoutError, match="complete"):
        btk.chrome_screenshot(str(page), out=shot, executable=fake, timeout_s=1)
    assert len(stopped) == 1 and shot.read_bytes() == btk.PNG_SIGNATURE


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

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []
            self.navigation_events = [
                {"method": "Runtime.consoleAPICalled", "params": {"type": "log", "args": [{"value": "ok"}]}},
                {"method": "Runtime.exceptionThrown", "params": {"exceptionDetails": {"text": "Uncaught ReferenceError"}}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append(method)
            if method == "Page.navigate":
                self.events.extend(self.navigation_events)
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

    use_fake_cdp(monkeypatch, FakeCdp, lifecycles)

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
                    {"width": 0}, {"limit": 0}):
        with pytest.raises(ValueError):
            btk.chrome_inspect(str(page), **options)
    assert lifecycles == ["open", "close", "open", "close"]


def test_chrome_cdp_slices_a11y_and_net(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<button>Go</button>", encoding="utf-8")

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []
            self.navigation_events = [
                {"method": "Network.requestWillBeSent", "params": {"requestId": "1", "type": "Document", "request": {"url": "file:///p.html", "method": "GET"}}},
                {"method": "Network.responseReceived", "params": {"requestId": "1", "response": {"status": 200, "mimeType": "text/html"}}},
                {"method": "Network.requestWillBeSent", "params": {"requestId": "2", "type": "Image", "request": {"url": "file:///x.png", "method": "GET"}}},
                {"method": "Network.loadingFailed", "params": {"requestId": "2", "errorText": "net::ERR_FILE_NOT_FOUND"}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                self.events.extend(self.navigation_events)
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Accessibility.getFullAXTree":
                return {"nodes": [
                    {"ignored": False, "role": {"value": "button"}, "name": {"value": "Go"}},
                    {"ignored": True, "role": {"value": "button"}, "name": {"value": "Hidden"}},
                    {"ignored": False, "role": {"value": "link"}, "name": {"value": "Home"}},
                ]}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "a11y", str(page), "--role", "button", "--json"]) == 0
    a11y = json.loads(capsys.readouterr().out)
    assert a11y["count"] == 1 and a11y["nodes"] == [{"role": "button", "name": "Go"}]

    assert btk.main(["chrome", "net", str(page), "--fail-on-error", "--json"]) == 1
    net = json.loads(capsys.readouterr().out)
    assert net["request_count"] == 2 and net["error_count"] == 1 and net["errors"][0]["error"] == "net::ERR_FILE_NOT_FOUND"


def test_chrome_security_storage_and_ext(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<p>s</p>", encoding="utf-8")

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []
            self.navigation_events = [
                {"method": "Security.visibleSecurityStateChanged", "params": {"visibleSecurityState": {"securityState": "secure"}}},
                {"method": "Network.responseReceived", "params": {"type": "Image", "frameId": "main", "loaderId": "loader", "response": {"url": "https://third.example/asset", "securityDetails": {"subjectName": "wrong"}}}},
                {"method": "Network.responseReceived", "params": {"type": "Document", "frameId": "main", "loaderId": "loader", "response": {"url": page.as_uri(), "securityState": "secure", "securityDetails": {
                    "protocol": "TLS 1.3", "cipher": "AES_128_GCM", "subjectName": "example.com", "issuer": "CA"}}}},
            ]

        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                self.events.extend(self.navigation_events)
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Network.getCookies":
                return {"cookies": [{"name": "sid", "domain": "example.com", "path": "/", "httpOnly": True, "secure": True, "sameSite": "Lax", "value": "secret"}]}
            if method == "Runtime.evaluate":
                return {"result": {"value": {"localStorage": ["k1"], "sessionStorage": ["k2"]}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "security", str(page), "--json"]) == 0
    sec = json.loads(capsys.readouterr().out)
    assert sec["security_state"] == "secure" and sec["certificate"]["protocol"] == "TLS 1.3"
    assert sec["certificate"]["subject"] == "example.com" and sec["document_url"] == page.as_uri()
    assert sec["security_state_source"] == "Security.visibleSecurityStateChanged"
    client = FakeCdp()
    client.events.extend(client.navigation_events[1:])
    client.events[-1]["params"]["response"]["securityDetails"] = None
    fallback = btk._observe_security({}, client, page.as_uri(), {"frameId": "main", "loaderId": "loader"})
    assert fallback["security_state_source"] == "Network.responseReceived" and fallback["certificate"] is None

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
    fake_png = base64.b64encode(_minimal_png(390, 844)).decode("ascii")

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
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

    use_fake_cdp(monkeypatch, FakeCdp)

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
        events = []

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
        events = []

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


def test_artifact_complete_rejects_header_only_png_and_pdf():
    assert btk._chromium_artifact_complete("png", btk.PNG_SIGNATURE) is False
    assert btk._chromium_artifact_complete("pdf", b"%PDF") is False
    with pytest.raises(ValueError, match="header"):
        btk.check_pdf(b"%PDF")


def test_artifact_complete_accepts_finished_png_and_pdf():
    png = _minimal_png()
    pdf = _minimal_pdf()
    assert btk._chromium_artifact_complete("png", png) is True
    assert btk.png_dimensions(png) == (1, 1)
    assert btk._chromium_artifact_complete("pdf", pdf) is True
    btk.check_pdf(pdf)


def test_check_pdf_rejects_eof_not_at_end():
    with pytest.raises(ValueError, match="not at the end"):
        btk.check_pdf(b"%PDF-1.4\n%%EOF\ntrailer-junk")


def test_wait_artifact_header_only_times_out(tmp_path, monkeypatch):
    path = tmp_path / "partial.png"
    path.write_bytes(btk.PNG_SIGNATURE)
    proc = _FakeProc()
    monkeypatch.setattr(btk.time, "sleep", lambda _: None)
    # Force a single deadline miss after a few polls by freezing monotonic after N calls.
    ticks = {"n": 0}

    def mono():
        ticks["n"] += 1
        return 0.0 if ticks["n"] < 4 else 100.0

    monkeypatch.setattr(btk.time, "monotonic", mono)
    with pytest.raises(TimeoutError, match="complete"):
        btk._wait_chromium_artifact(path, "png", timeout=1, proc=proc)
    assert proc.poll() is None
    assert path.read_bytes() == btk.PNG_SIGNATURE


def test_wait_artifact_progresses_from_partial_to_complete(tmp_path, monkeypatch):
    path = tmp_path / "growing.png"
    path.write_bytes(btk.PNG_SIGNATURE)
    complete = _minimal_png()
    proc = _FakeProc()
    monkeypatch.setattr(btk.time, "sleep", lambda _: None)
    polls = {"n": 0}
    real_read = Path.read_bytes

    def growing(self):
        polls["n"] += 1
        if polls["n"] >= 3:
            self.write_bytes(complete)
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", growing)
    monkeypatch.setattr(btk.time, "monotonic", lambda: 0.0)
    btk._wait_chromium_artifact(path, "png", timeout=5, proc=proc)
    assert proc.poll() is None
    assert btk._chromium_artifact_complete("png", path.read_bytes())


def test_wait_artifact_corrupt_after_exit_raises(tmp_path, monkeypatch):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"%PDF-1.4\nnot finished")
    proc = _FakeProc()
    proc.returncode = 0  # already exited
    monkeypatch.setattr(btk.time, "sleep", lambda _: None)
    monkeypatch.setattr(btk.time, "monotonic", lambda: 0.0)
    with pytest.raises(RuntimeError, match="incomplete"):
        btk._wait_chromium_artifact(path, "pdf", timeout=5, proc=proc)


def test_default_flags_omit_no_sandbox(monkeypatch):
    monkeypatch.delenv("BTK_CHROMIUM_NO_SANDBOX", raising=False)
    assert "--no-sandbox" not in btk._chromium_base_flags()
    assert "--no-sandbox" in btk._chromium_base_flags(no_sandbox=True)


@pytest.mark.browser
def test_chromium_cli_screenshot_and_pdf(tmp_path):
    url = (ROOT / "fixtures/index.html").as_uri()
    png = Path(os.environ.get("BTK_CLI_PNG", tmp_path / "out.png"))
    meta = btk.chrome_screenshot(url, out=png, width=1280, height=800)
    assert png.is_file() and meta["width"] == 1280 and meta["height"] == 800
    assert meta["sha256"] == __import__("hashlib").sha256(png.read_bytes()).hexdigest()
    assert "--no-sandbox" not in meta["argv"]
    pdf = tmp_path / "out.pdf"
    pdf_meta = btk.chrome_pdf(url, out=pdf)
    assert pdf.is_file()
    btk.check_pdf(pdf.read_bytes())
    assert pdf_meta["bytes"] > 0


def test_chrome_query_style_and_perf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<button id='go' style='color:red'>Go</button>", encoding="utf-8")

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Performance.getMetrics":
                return {"metrics": [{"name": "Nodes", "value": 42}, {"name": "JSHeapUsedSize", "value": 1024}]}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "getComputedStyle" in expr:
                    return {"result": {"value": {"matched": 1, "elements": [{"index": 0, "tag": "button", "id": "go", "classes": [], "inline_style": "color:red", "rect": {"x": 0, "y": 0, "width": 80, "height": 30}, "computed": {"display": "inline-block", "color": "rgb(255, 0, 0)"}}]}}}
                if "querySelectorAll" in expr:
                    return {"result": {"value": {"matched": 1, "elements": [{"index": 0, "tag": "button", "id": "go", "classes": [], "attrs": {"id": "go"}, "text": "Go", "visible": True, "rect": {"x": 0, "y": 0, "width": 80, "height": 30}}]}}}
                return {"result": {"value": {"navigation": {"dom_interactive_ms": 12.5, "dom_content_loaded_ms": 20.0, "load_event_ms": 35.0, "transfer_size": 512}, "resource_count": 2}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "query", str(page), "button", "--json"]) == 0
    q = json.loads(capsys.readouterr().out)
    assert q["matched"] == 1 and q["elements"][0]["tag"] == "button" and q["elements"][0]["visible"] is True

    assert btk.main(["chrome", "style", str(page), "#go", "--prop", "display", "--prop", "color", "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["properties"] == ["display", "color"] and st["elements"][0]["computed"]["color"] == "rgb(255, 0, 0)"

    assert btk.main(["chrome", "perf", str(page), "--json"]) == 0
    pf = json.loads(capsys.readouterr().out)
    assert pf["metrics"]["Nodes"] == 42 and pf["resource_count"] == 2 and pf["navigation"]["load_event_ms"] == 35.0


def test_chrome_links_forms_and_meta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html lang='ja'><title>Demo</title><form><input name='q'></form><a href='https://example.com'>Ex</a></html>", encoding="utf-8")

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "querySelectorAll('form')" in expr:
                    return {"result": {"value": {"form_count": 1, "forms": [{"index": 0, "id": "", "action": "", "method": "get", "fields": []}], "field_count": 1, "fields": [{"tag": "input", "type": "text", "id": "", "name": "q", "placeholder": "", "label": "", "required": False, "disabled": False, "missing_label": True, "missing_placeholder": True}], "missing_label_count": 1, "missing_placeholder_count": 1}}}
                if "document.title" in expr:
                    return {"result": {"value": {"title": "Demo", "lang": "ja", "charset": "UTF-8", "canonical": "", "icon": "", "metas": {"description": "Hi"}, "headings": [{"level": 1, "text": "Top"}]}}}
                return {"result": {"value": {"total": 1, "items": [{"kind": "a", "url": "https://example.com/", "label": "Ex", "external": True}]}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "links", str(page), "--kind", "a", "--json"]) == 0
    lk = json.loads(capsys.readouterr().out)
    assert lk["total"] == 1 and lk["external_count"] == 1 and lk["items"][0]["kind"] == "a"

    assert btk.main(["chrome", "forms", str(page), "--json"]) == 0
    fm = json.loads(capsys.readouterr().out)
    assert fm["form_count"] == 1 and fm["missing_label_count"] == 1 and fm["missing_placeholder_count"] == 1

    assert btk.main(["chrome", "meta", str(page), "--json"]) == 0
    mt = json.loads(capsys.readouterr().out)
    assert mt["title"] == "Demo" and mt["lang"] == "ja" and mt["headings"][0]["level"] == 1


def test_chrome_media_fonts_and_headers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "page.html"
    page.write_text("<img src='a.png'><svg></svg>", encoding="utf-8")

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            if method == "Page.navigate":
                self.events.append({
                    "method": "Network.responseReceived",
                    "params": {
                        "type": "Document",
                        "frameId": "main",
                        "response": {
                            "url": page.as_uri(),
                            "status": 200,
                            "statusText": "OK",
                            "mimeType": "text/html",
                            "protocol": "h2",
                            "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
                        },
                    },
                })
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "document.fonts" in expr:
                    return {"result": {"value": {"face_count": 1, "loaded_count": 1, "faces": [{"family": "Inter", "status": "loaded", "weight": "400", "style": "normal"}], "used_families": ["Inter, sans-serif"]}}}
                return {"result": {"value": {"image_count": 1, "broken_count": 0, "missing_alt_count": 1, "svg_count": 1, "video_count": 0, "audio_count": 0, "canvas_count": 0, "images": [{"src": "a.png", "alt": "", "missing_alt": True, "complete": True, "natural_width": 10, "natural_height": 10, "rendered_width": 10, "rendered_height": 10, "broken": False}], "canvases": []}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "media", str(page), "--json"]) == 0
    md = json.loads(capsys.readouterr().out)
    assert md["image_count"] == 1 and md["missing_alt_count"] == 1 and md["svg_count"] == 1

    assert btk.main(["chrome", "fonts", str(page), "--json"]) == 0
    fn = json.loads(capsys.readouterr().out)
    assert fn["face_count"] == 1 and fn["loaded_count"] == 1 and fn["used_families"] == ["Inter, sans-serif"]

    assert btk.main(["chrome", "headers", str(page), "--json"]) == 0
    hd = json.loads(capsys.readouterr().out)
    assert hd["status"] == 200 and hd["protocol"] == "h2" and hd["headers"]["cache-control"] == "no-store"


@pytest.mark.browser
def test_chrome_cdp_slices_with_real_chromium(tmp_path: Path, capsys) -> None:
    """Compare the same fixture, viewport and budget in isolated measured commands."""
    import sys

    page = tmp_path / "cdp.html"
    page.write_text(
        """<!doctype html>
<meta charset="utf-8"><link rel="icon" href="data:,">
<style>html, body { margin: 0 } #wide { width: 900px; height: 40px }</style>
<div id="wide">ready</div><button>Go</button>
<img src="missing.png" alt="missing">
<script>
document.cookie = "sid=secret-cookie-value; path=/; SameSite=Lax";
localStorage.setItem("persistent", "secret-local-value");
sessionStorage.setItem("session", "secret-session-value");
console.log("ready-log"); console.error("expected-error");
</script>
""",
        encoding="utf-8",
    )
    # Both modes use the same observation functions and explicitly identical parameters.
    # The arbitrary eval changes the page after all passive observations.
    script = """
import json, sys
from unittest.mock import patch
import btk
checks = ("console", "net", "security", "layout", "a11y", "storage", "eval")
expression = '(() => { const el = document.querySelector("#wide"); const value = el.textContent; el.remove(); localStorage.setItem("eval-only","x"); document.cookie="eval-only=x"; console.error("eval-only"); return value })()'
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
    with btk.serve_static(tmp_path) as origin:
        url = f"{origin}/cdp.html"
        for mode in ("independent", "shared"):
            report = tmp_path / f"{mode}.json"
            completed = subprocess.run(
                [sys.executable, "-m", "btklib.nano_resources", str(report), "--",
                 sys.executable, "-c", script, url, mode],
                check=True, capture_output=True, text=True, timeout=180,
            )
            data = json.loads(completed.stdout)
            evidence[mode] = {**json.loads(report.read_text(encoding="utf-8")), **data}
    independent, shared = (evidence[name]["result"] for name in ("independent", "shared"))
    assert evidence["independent"]["launches"] == 7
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
        assert any(r["url"].endswith("missing.png") and r["status"] == 404 for r in result["net"]["errors"])
        security = result["security"]
        assert security["document_url"] == url and security["certificate"] is None
        assert security["security_state_source"] in ("Security.visibleSecurityStateChanged", "Network.responseReceived")
        storage = result["storage"]
        assert storage["document_url"] == url
        assert storage["cookie_count"] == 1 and storage["cookies"][0]["name"] == "sid"
        assert storage["cookies"][0]["value_bytes"] == len("secret-cookie-value")
        assert storage["local_storage_keys"] == ["persistent"]
        assert storage["session_storage_keys"] == ["session"]
        assert "secret-" not in json.dumps(storage)
    assert independent["security"] == shared["security"]
    assert independent["storage"] == shared["storage"]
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
        if kwargs.get("prefix") == "btk-chromium-":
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
        assert btk.png_dimensions((tmp_path / "patch.png").read_bytes()) == (390, 844)
        assert patched["screenshot"]["sha256"] == btk.hashlib.sha256((tmp_path / "patch.png").read_bytes()).hexdigest()
        preview = btk.chrome_preview("-", stdin_html="<title>preview</title><script>console.error('preview-error')</script>",
                                     out=tmp_path / "preview.png", width=390, height=844)
        assert preview["title"] == "preview" and preview["error_count"] == 1
        assert btk.png_dimensions((tmp_path / "preview.png").read_bytes()) == (390, 844)
        assert preview["screenshot"]["sha256"] == btk.hashlib.sha256((tmp_path / "preview.png").read_bytes()).hexdigest()
        with pytest.raises(RuntimeError, match="JS exception"):
            btk.chrome_inspect(url, checks=("frames", "eval"), expression="throw new Error('failure')")
        with pytest.raises(RuntimeError, match="navigation failed"):
            btk.chrome_inspect((tmp_path / "does-not-exist.html").as_uri(), checks=("frames",))

    assert len(profiles) == len(clients) == 6
    assert len(set(profiles)) == 6
    assert all(not profile.exists() for profile in profiles)
    assert all(proc.poll() is not None for proc in processes)
    assert all(client._sock.fileno() == -1 for client in clients)


def test_preview_batch_reuses_browser_and_releases_context_on_failure(tmp_path, monkeypatch):
    from unittest.mock import patch
    first = tmp_path / "first.html"
    second = tmp_path / "second.html"
    first.write_text("<title>first</title>", encoding="utf-8")
    second.write_text("<title>second</title>", encoding="utf-8")
    events = []

    class Browser:
        ws_url = "ws://localhost:123/devtools/browser/test"
        count = 0

        def call(self, method, params=None):
            if method == "Target.createBrowserContext":
                self.count += 1
                events.append(("context", self.count))
                return {"browserContextId": str(self.count)}
            if method == "Target.createTarget":
                return {"targetId": params["browserContextId"]}
            assert method == "Target.disposeBrowserContext"
            events.append(("dispose", int(params["browserContextId"])))
            return {}

    class Client:
        def __init__(self, endpoint, **kwargs):
            self.id = int(endpoint.rsplit("/", 1)[1])
            events.append(("page", self.id))

        def close(self):
            events.append(("close", self.id))

    @contextlib.contextmanager
    def open_browser(**kwargs):
        assert kwargs["browser"] is True
        events.append(("launch",))
        try:
            yield {}, Browser()
        finally:
            events.append(("stop",))

    def preview(resolved, client, url, **kwargs):
        assert url.endswith(("first.html", "second.html"))
        if client.id == 2:
            raise RuntimeError("second document failed")
        return {"observation": "first"}

    with patch.object(btk, "_open_cdp_page", open_browser), patch.object(btk, "_CdpLiteClient", Client):
        monkeypatch.setattr(btk, "_preview_document", preview)
        with pytest.raises(RuntimeError, match="second document failed"):
            btk.chrome_preview_batch([first, second], site_root=tmp_path)
    assert events == [("launch",), ("context", 1), ("page", 1), ("close", 1), ("dispose", 1),
                      ("context", 2), ("page", 2), ("close", 2), ("dispose", 2), ("stop",)]


def test_rectangle_agreement_contact_containment_missing_and_displacement():
    from btklib.platform_adapter import rectangle_agreement
    box = {"x": 0, "y": 0, "width": 10, "height": 10}
    assert rectangle_agreement(box, box)["iou"] == 1
    assert rectangle_agreement(box, {**box, "x": 10})["iou"] == 0
    covered = rectangle_agreement(box, {**box, "width": 2, "height": 2})
    assert covered["iou"] == covered["reference_coverage"] == .04
    assert covered["candidate_coverage"] == 1
    assert rectangle_agreement(box, {**box, "x": 1})["max_edge_delta"] == 1
    for other in (None, {**box, "width": 0}, {**box, "x": float("nan")}):
        assert rectangle_agreement(box, other)["iou"] is None


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("magnitude", [1e308, 10**308])
def test_rectangle_agreement_rejects_unrepresentable_edge_delta(axis, magnitude):
    from btklib.platform_adapter import rectangle_agreement
    first = dict(x=0, y=0, width=1, height=1)
    second = dict(first)
    first[axis], second[axis] = -magnitude, magnitude
    for a, b in ((first, second), (second, first)):
        with pytest.raises(ValueError, match="box edge delta"):
            rectangle_agreement(a, b)
    assert first[axis] == -magnitude and second[axis] == magnitude


@pytest.mark.parametrize("extent", [1e200, 10**200])
def test_rectangle_agreement_rejects_unrepresentable_areas(extent):
    from btklib.platform_adapter import rectangle_agreement
    box = dict(x=0, y=0, width=extent, height=extent)
    with pytest.raises(ValueError, match="box areas"):
        rectangle_agreement(box, box)


def test_rectangle_agreement_rejects_mixed_union_overflow():
    from btklib.platform_adapter import rectangle_agreement
    first = dict(x=0, y=0, width=10**154, height=10**154)
    second = dict(first, x=1.0)
    for a, b in ((first, second), (second, first)):
        with pytest.raises(ValueError, match="box areas"):
            rectangle_agreement(a, b)


@pytest.mark.browser
def test_preview_batch_final_html_and_geometry(tmp_path, monkeypatch):
    from unittest.mock import patch
    from btklib.platform_adapter import preview_agreement
    a = tmp_path / "before.html"
    b = tmp_path / "after.html"
    (tmp_path / "style.css").write_text("body{margin:0} .region{width:100px;height:50px}", encoding="utf-8")
    shared = '<!doctype html><link rel="icon" href="data:,"><link rel="stylesheet" href="/style.css">'
    a.write_text(shared + '<section id="old" class="region">A</section>'
                 '<script>localStorage.setItem("previous","1")</script>', encoding="utf-8")
    b.write_text(shared + '<article id="new" class="region">B</article>', encoding="utf-8")
    with patch.object(btk, "_open_cdp_page", wraps=btk._open_cdp_page) as launch:
        rows = btk.chrome_preview_batch([a, b], site_root=tmp_path,
                                        expressions=['localStorage.getItem("previous")'] * 2)
        assert launch.call_count == 1
    assert [row["observation"] for row in rows] == ["1", None]
    assert rows[0]["html_sha256"] == btk.hashlib.sha256(a.read_bytes()).hexdigest()
    result = preview_agreement(a, b, {"display": ["#old", "#new"], "missing": ["#none", "#none"]},
                               site_roots=[tmp_path, tmp_path], output_dir=tmp_path / "evidence", pixels=True)
    assert result["regions"][0]["iou"] == 1
    assert result["regions"][0]["reference"]["width"] == 100
    # Reuse detached real geometry; corrupt only the copies, not the page.
    from btklib.platform_adapter import rectangle_agreement
    region = result["regions"][0]
    for axis in ("x", "y"):
        first = dict(region["reference"], **{axis: -1e308})
        second = dict(region["candidate"], **{axis: 1e308})
        with pytest.raises(ValueError, match="box edge delta"):
            rectangle_agreement(first, second)
    assert rectangle_agreement(region["reference"], region["candidate"])["iou"] == 1
    json.dumps(region, allow_nan=False)
    assert result["regions"][1]["iou"] is None
    assert result["pixels"]["same_size"] and result["pixels"]["differs"]
    assert Path(result["geometry_overlay"]).is_file()
    assert 'opacity="0.5"' in Path(result["pixel_overlay"]).read_text(encoding="utf-8")


@pytest.mark.browser
def test_preview_batch_matches_independent_and_disposes_contexts(tmp_path, monkeypatch, capsys):
    """Same-origin documents must not share storage, DOM, error events or navigation order."""
    (tmp_path / "write.html").write_text("""<!doctype html><meta charset=utf-8><link rel="icon" href="data:,">
<title>write</title><style>body { margin: 0 } #wide { width: 900px; height: 40px }</style>
<script>
if (localStorage.getItem('previous') || sessionStorage.getItem('previous') ||
    document.cookie.includes('previous=')) console.error('contamination');
localStorage.setItem('previous', 'x'); sessionStorage.setItem('previous', 'x');
document.cookie = 'previous=x; path=/'; console.error('expected');
</script><div id="wide">write</div>""", encoding="utf-8")
    (tmp_path / "read.html").write_text("""<!doctype html><meta charset=utf-8><link rel="icon" href="data:,"><title>read</title>
<script>
if (localStorage.getItem('previous') || sessionStorage.getItem('previous') ||
    document.cookie.includes('previous=')) { document.title = 'contaminated'; console.error('leak'); }
</script>""", encoding="utf-8")
    processes, clients, disposed = [], [], []
    original_popen, original_client = btk.subprocess.Popen, btk._CdpLiteClient

    def popen(cmd, *args, **kwargs):
        proc = original_popen(cmd, *args, **kwargs)
        if "--remote-debugging-port=0" in cmd:
            processes.append(proc)
        return proc

    class TrackedClient(original_client):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            clients.append(self)

        def call(self, method, params=None):
            result = super().call(method, params)
            if method == "Target.disposeBrowserContext":
                disposed.append(params["browserContextId"])
            return result

    monkeypatch.setattr(btk.subprocess, "Popen", popen)
    monkeypatch.setattr(btk, "_CdpLiteClient", TrackedClient)
    with btk.serve_static(tmp_path) as base:
        targets = [base + "/write.html", base + "/read.html", base + "/write.html"]
        options = dict(width=390, height=844, budget_ms=50)
        independent = [btk.chrome_preview(target, **options) for target in targets]
        assert len(processes) == 3
        batch = btk.chrome_preview_batch(targets, **options)
        assert batch == independent
        assert len(processes) == 4
        assert [row["title"] for row in batch] == ["write", "read", "write"]
        assert [row["error_count"] for row in batch] == [1, 0, 1]
        assert [row["horizontal_overflow"] for row in batch] == [True, False, True]
        assert len(disposed) == len(set(disposed)) == 3
        assert btk.main(["chrome", "preview", *targets, "--width", "390", "--height", "844",
                         "--budget-ms", "50", "--json"]) == 0
        assert json.loads(capsys.readouterr().out) == independent
        assert len(processes) == 5 and len(disposed) == 6
        with pytest.raises(RuntimeError, match="navigation failed"):
            btk.chrome_preview_batch([targets[0], (tmp_path / "absent.html").as_uri(), targets[1]], **options)
        assert len(processes) == 6 and len(disposed) == 8
        # Invalid batch inputs are rejected before creating a browser.
        with pytest.raises(ValueError, match="stdin"):
            btk.chrome_preview_batch(["-", targets[0]])
        assert len(processes) == 6
        assert btk.main(["chrome", "preview", *targets, "--out", str(tmp_path / "ambiguous.png")]) == 1
        assert "output-dir" in capsys.readouterr().err
        assert len(processes) == 6

    assert all(proc.poll() is not None for proc in processes)
    assert all(client._sock.fileno() == -1 for client in clients)


def test_v8_script_coverage_and_slice_validation(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<p>ok</p>", encoding="utf-8")

    functions = [
        {"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 57, "count": 1}]},
        {"functionName": "hit", "ranges": [{"startOffset": 0, "endOffset": 24, "count": 1}]},
        {"functionName": "dead", "ranges": [{"startOffset": 25, "endOffset": 50, "count": 0}]},
    ]
    assert btk._v8_script_coverage(functions) == (57, 32)
    assert btk._v8_script_coverage([]) == (0, 0)
    assert btk._merge_used_spans([(10, 20), (15, 30), (40, 60)], 50) == 30
    assert btk._merge_used_spans([], 50) == 0

    with pytest.raises(ValueError, match="kind"):
        btk.chrome_coverage(str(page), kind="html")
    with pytest.raises(ValueError, match="min_js requires js coverage"):
        btk.chrome_coverage(str(page), kind="css", min_js=50.0)
    with pytest.raises(ValueError, match="min_css must be between 0 and 100"):
        btk.chrome_coverage(str(page), min_css=101.0)
    with pytest.raises(ValueError, match="timeout-s"):
        btk.chrome_coverage(str(page), timeout_s=0)

    with pytest.raises(ValueError, match="color-scheme"):
        btk.chrome_emulate(str(page), color_scheme="sepia")
    with pytest.raises(ValueError, match="reduced-motion"):
        btk.chrome_emulate(str(page), reduced_motion="fast")
    with pytest.raises(ValueError, match="contrast"):
        btk.chrome_emulate(str(page), contrast="high")
    with pytest.raises(ValueError, match="media"):
        btk.chrome_emulate(str(page), media="tv")
    with pytest.raises(ValueError, match="scale"):
        btk.chrome_emulate(str(page), scale=0)
    with pytest.raises(ValueError, match="width and height"):
        btk.chrome_emulate(str(page), width=0)

    with pytest.raises(ValueError, match="at least one step or assertion"):
        btk.chrome_act(str(page))
    with pytest.raises(ValueError, match="fill requires SELECTOR=VALUE"):
        btk.chrome_act(str(page), steps=[("fill", "#q")])
    with pytest.raises(ValueError, match="expect-text requires SELECTOR=SUBSTR"):
        btk.chrome_act(str(page), expect_text=["#out"])
    with pytest.raises(ValueError, match="unsupported key name"):
        btk.chrome_act(str(page), steps=[("key", "FooKey")])
    with pytest.raises(ValueError, match="settle-ms"):
        btk.chrome_act(str(page), steps=[("key", "Enter")], settle_ms=-1)


def test_chrome_coverage_emulate_and_act_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "app.html"
    page.write_text("<p>app</p>", encoding="utf-8")
    fake_png = base64.b64encode(_minimal_png(10, 10)).decode("ascii")
    calls: list[tuple[str, dict | None]] = []

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []
            self.overflow = False

        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append((method, params))
            if method == "Page.navigate":
                self.events.extend([
                    {"method": "CSS.styleSheetAdded", "params": {"header": {
                        "styleSheetId": "ua1", "origin": "user-agent", "sourceURL": "", "length": 500}}},
                    {"method": "CSS.styleSheetAdded", "params": {"header": {
                        "styleSheetId": "s1", "origin": "regular", "sourceURL": page.as_uri(),
                        "isInline": True, "length": 100}}},
                ])
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Profiler.takePreciseCoverage":
                return {"result": [
                    {"scriptId": "0", "url": "", "functions": [{"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 10, "count": 1}]}]},
                    {"scriptId": "1", "url": page.as_uri(), "functions": [
                        {"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 57, "count": 1}]},
                        {"functionName": "hit", "ranges": [{"startOffset": 0, "endOffset": 24, "count": 1}]},
                        {"functionName": "dead", "ranges": [{"startOffset": 25, "endOffset": 50, "count": 0}]},
                    ]},
                ]}
            if method == "CSS.stopRuleUsageTracking":
                return {"ruleUsage": [
                    {"styleSheetId": "ua1", "startOffset": 0, "endOffset": 500, "used": True},
                    {"styleSheetId": "s1", "startOffset": 0, "endOffset": 25, "used": True},
                    {"styleSheetId": "s1", "startOffset": 20, "endOffset": 50, "used": True},
                    {"styleSheetId": "s1", "startOffset": 50, "endOffset": 100, "used": False},
                ]}
            if method == "Page.getLayoutMetrics":
                content_w = 500.0 if self.overflow else 390.0
                return {"cssContentSize": {"width": content_w, "height": 844.0},
                        "cssLayoutViewport": {"clientWidth": 390.0}}
            if method == "Page.captureScreenshot":
                return {"data": fake_png}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "window.matchMedia" in expr:
                    return {"result": {"value": {
                        "matched": {"dark": True, "light": False, "reduced_motion": True, "more_contrast": False, "print": False},
                        "root_style": {"color_scheme": "dark", "color": "rgb(255, 255, 255)", "background_color": "rgb(1, 2, 3)"},
                    }}}
                if "elementFromPoint" in expr:
                    if "#covered" in expr:
                        return {"result": {"value": {"ok": False, "reason": "occluded", "point": [40, 15], "blocker": "#shield"}}}
                    return {"result": {"value": {"ok": True, "point": [40, 15], "tag": "button"}}}
                if "dispatchEvent" in expr:
                    return {"result": {"value": {"ok": True, "tag": "input", "value_length": 2}}}
                if "actual.includes" in expr:
                    return {"result": {"value": {"ok": True, "actual": "ok", "reason": None}}}
                if "reason: visible" in expr:
                    return {"result": {"value": {"ok": True, "reason": None}}}
                return {"result": {"value": "done"}}
            return {}

    fake = FakeCdp()

    use_fake_cdp(monkeypatch, lambda: fake)

    assert btk.main(["chrome", "coverage", str(page), "--min-js", "50", "--min-css", "40", "--json"]) == 0
    cov = json.loads(capsys.readouterr().out)
    assert cov["ok"] is True and cov["js"]["used_bytes"] == 32 and cov["css"]["used_pct"] == 50.0
    assert cov["css"]["stylesheet_count"] == 1

    assert btk.main(["chrome", "coverage", str(page), "--min-js", "80", "--json"]) == 1
    cov_fail = json.loads(capsys.readouterr().out)
    assert cov_fail["ok"] is False and cov_fail["failed"] == ["min_js"]

    shot = tmp_path / "emulate.png"
    assert btk.main(["chrome", "emulate", str(page), "--color-scheme", "dark", "--reduced-motion", "reduce",
                     "--mobile", "--width", "390", "--height", "844", "--out", str(shot), "--json"]) == 0
    em = json.loads(capsys.readouterr().out)
    assert em["emulation"]["mobile"] is True and em["matched"]["dark"] is True and shot.read_bytes().startswith(b"\x89PNG")

    fake.overflow = True
    assert btk.main(["chrome", "emulate", str(page), "--width", "390", "--height", "844", "--fail-on-overflow", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["horizontal_overflow"] is True
    fake.overflow = False

    calls.clear()
    assert btk.main(["chrome", "act", str(page), "--fill", "#q=hi", "--key", "Enter", "--click", "#go",
                     "--expect-visible", "#out", "--expect-text", "#out=ok", "--json"]) == 0
    act_ok = json.loads(capsys.readouterr().out)
    assert act_ok["ok"] is True and [s["action"] for s in act_ok["steps"]] == ["fill", "key", "click"]
    assert any(m == "Input.dispatchMouseEvent" and (p or {}).get("type") == "mousePressed" for m, p in calls)
    assert any(m == "Input.dispatchKeyEvent" and (p or {}).get("key") == "Enter" for m, p in calls)

    calls.clear()
    assert btk.main(["chrome", "act", str(page), "--click", "#covered", "--json"]) == 1
    act_occ = json.loads(capsys.readouterr().out)
    assert act_occ["ok"] is False and act_occ["failed"] == ["click:#covered:occluded"]
    assert not any(m == "Input.dispatchMouseEvent" for m, _ in calls)


@pytest.mark.browser
def test_chrome_test_slices_with_real_chromium(tmp_path: Path) -> None:
    page = tmp_path / "app.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">
<title>Test Slices</title>
<style>
  body { margin: 0; color: #111; background: #fff; }
  .used { color: rgb(10, 20, 30); }
  .unused-rule { color: rgb(200, 100, 50); }
  @media (prefers-color-scheme: dark) { body { background: rgb(1, 2, 3); } }
</style>
<input id="q" class="used" onkeydown="if (event.key === 'Enter') document.querySelector('#out').textContent = 'sent:' + this.value;">
<button id="ok" onclick="document.querySelector('#out').textContent += ':clicked';">OK</button>
<div style="position:relative;width:80px;height:30px">
  <button id="covered" style="width:80px;height:30px">Under</button>
  <div id="shield" style="position:absolute;inset:0;background:rgba(0,0,0,0.4)"></div>
</div>
<div id="out"></div>
<script>
function hit() { return 1; }
function dead() { return 2; }
hit();
</script>""", encoding="utf-8")

    cov = btk.chrome_coverage(str(page), budget_ms=50)
    assert cov["ok"] is True
    assert cov["js"]["script_count"] >= 1 and 0 < cov["js"]["used_pct"] < 100
    assert cov["css"]["stylesheet_count"] >= 1 and 0 < cov["css"]["used_pct"] <= 100

    em = btk.chrome_emulate(str(page), color_scheme="dark", reduced_motion="reduce",
                            width=390, height=844, mobile=True, budget_ms=50)
    assert em["matched"]["dark"] is True and em["matched"]["reduced_motion"] is True
    assert em["root_style"]["background_color"] == "rgb(1, 2, 3)"
    assert em["error_count"] == 0

    shot = tmp_path / "act.png"
    res = btk.chrome_act(
        str(page),
        steps=[("fill", "#q=hello"), ("key", "Enter"), ("click", "#ok")],
        expect_visible=["#out"],
        expect_text=["#out=sent:hello:clicked"],
        out=shot,
        budget_ms=50,
    )
    assert res["ok"] is True and res["error_count"] == 0 and shot.read_bytes().startswith(b"\x89PNG")

    occ = btk.chrome_act(str(page), steps=[("click", "#covered")], budget_ms=50)
    assert occ["ok"] is False and occ["failed"] == ["click:#covered:occluded"]
    assert occ["steps"][0]["blocker"] == "#shield"


def test_chrome_emulate_device_presets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "p.html"
    page.write_text("<p>hi</p>", encoding="utf-8")

    with pytest.raises(ValueError, match="unknown device preset"):
        btk.chrome_emulate(str(page), device="nokia3310")
    with pytest.raises(ValueError, match="devices must be a nonempty sequence"):
        btk.chrome_emulate_batch(str(page), devices=[])

    seen_calls: list[tuple[str, dict | None]] = []

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            seen_calls.append((method, params))
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 412.0, "height": 915.0},
                        "cssLayoutViewport": {"clientWidth": 412.0}}
            if method == "Runtime.evaluate":
                return {"result": {"value": {"matched": {"dark": False}, "root_style": {"color_scheme": "normal"}}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "emulate", str(page), "--device", "pixel", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["emulation"]["device"] == "pixel" and res["emulation"]["mobile"] is True
    assert res["viewport"] == {"width": 412, "height": 915}
    assert any(m == "Emulation.setUserAgentOverride" and "Pixel 7" in (p or {}).get("userAgent", "") for m, p in seen_calls)


@pytest.mark.browser
def test_chrome_emulate_batch_desktop_and_mobile_real_chromium(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from unittest.mock import patch
    page = tmp_path / "resp.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">
<style>body{margin:0} .box{width:600px;height:40px}</style>
<div class="box">600px wide</div>""", encoding="utf-8")

    out_dir = tmp_path / "shots"
    with patch.object(btk, "_open_cdp_page", wraps=btk._open_cdp_page) as launch:
        assert btk.main(["chrome", "emulate", str(page), "--devices", "desktop", "pixel",
                         "--output-dir", str(out_dir), "--fail-on-overflow", "--budget-ms", "50", "--json"]) == 1
        assert launch.call_count == 1
    report = json.loads(capsys.readouterr().out)
    assert report["devices"] == ["desktop", "pixel"]
    assert report["overflow_count"] == 1 and report["error_count"] == 0
    assert report["results"][0]["horizontal_overflow"] is False
    assert report["results"][1]["horizontal_overflow"] is True
    assert (out_dir / "00-desktop.png").read_bytes().startswith(b"\x89PNG")
    assert (out_dir / "01-pixel.png").read_bytes().startswith(b"\x89PNG")



def test_chrome_probe_kinds_scripts_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """🧪 #737 §2: one CDP evaluation per probe kind; fetch-failure installs its fetch stub before navigation."""
    page = tmp_path / "page.html"
    page.write_text("<div id='metadata'>Loading...</div>", encoding="utf-8")
    calls: list[tuple[str, dict]] = []
    values = {
        "firstElementChild": {"matched": 2, "groups": [{"group": 0, "count": 2, "heights": [40, 56], "spread": 16}], "max_spread": 16},
        "0x10FFFD": {"font": "16px serif", "glyphs": [{"glyph": "✕", "same_as_notdef": True, "blank": False, "width": 20}]},
        "__btkFetchFailures": {"injected": ["file:///meta.json"], "residual_count": 1, "residual": [{"tag": "div", "id": "metadata", "text": "Loading..."}]},
        "location.hash = h": {"steps": [{"hash": ""}, {"hash": "#a"}], "final_delta": {"style": 1, "duplicate_ids": 0}},
    }

    class FakeCdp(FakeCdpPage):
        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append((method, params or {}))
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                return {"result": {"value": next(v for k, v in values.items() if k in expr)}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp)

    assert btk.main(["chrome", "probe", "card-heights", str(page), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["max_spread"] == 16
    assert '".ui-shelf-row > li"' in calls[-1][1]["expression"]

    assert btk.main(["chrome", "probe", "glyphs", str(page), "--glyph", "✕"]) == 0
    assert capsys.readouterr().out.strip() == "glyphs: ✕:tofu"

    calls.clear()
    assert btk.main(["chrome", "probe", "fetch-failure", str(page), "--selector", "#metadata", "--fail-url", "meta.json", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["residual_count"] == 1 and out["kind"] == "fetch-failure"
    methods = [m for m, _ in calls]
    assert methods.index("Page.addScriptToEvaluateOnNewDocument") < methods.index("Page.navigate")
    stub = dict(calls)["Page.addScriptToEvaluateOnNewDocument"]["source"]
    assert '"meta.json"' in stub and "injected fetch failure" in stub

    assert btk.main(["chrome", "probe", "hash-cycle", str(page), "--hash", "#a", "--budget-ms", "0"]) == 0
    assert "final_delta=" in capsys.readouterr().out
    assert '"hashes": ["#a"]' in calls[-1][1]["expression"]

    with pytest.raises(ValueError):
        btk.chrome_probe(str(page), "hash-cycle")
    with pytest.raises(ValueError):
        btk.chrome_probe(str(page), "unknown")


@pytest.mark.browser
def test_chrome_probe_real_chromium(tmp_path: Path) -> None:
    """🧪 #737 §2 against real Chromium: card spread, notdef self-check, fetch-failure residue, hash-cycle growth."""
    page = tmp_path / "probe.html"
    page.write_text(
        """<!doctype html>
<meta charset="utf-8"><link rel="icon" href="data:,">
<style>body{margin:0;font:16px sans-serif} ul{display:flex;align-items:flex-start;gap:8px;list-style:none;margin:0;padding:0}</style>
<ul class="ui-shelf-row"><li><div style="height:40px">a</div></li><li><div style="height:56px">b</div></li></ul>
<ul class="ui-shelf-row"><li><div style="height:24px">c</div></li></ul>
<div id="metadata">Loading...</div><div id="other">Loading...</div>
<script>
fetch("meta.json").then(r => r.json()).then(m => { document.querySelector("#other").textContent = "ok"; }).catch(() => {});
addEventListener("hashchange", () => { const s = document.createElement("style"); s.id = "leak"; document.head.append(s); });
</script>
""",
        encoding="utf-8",
    )
    cards = btk.chrome_probe(str(page), "card-heights", budget_ms=100)
    assert cards["matched"] == 3 and [g["spread"] for g in cards["groups"]] == [16, 0] and cards["max_spread"] == 16
    glyphs = btk.chrome_probe(str(page), "glyphs", glyphs=("A", "\U0010fffd", " "), budget_ms=100)
    by = {g["glyph"]: g for g in glyphs["glyphs"]}
    assert by["A"]["same_as_notdef"] is False and by["A"]["blank"] is False
    assert by["\U0010fffd"]["same_as_notdef"] is True       # the reference box compared with itself
    assert by[" "]["blank"] is True
    failed = btk.chrome_probe(str(page), "fetch-failure", selector="#metadata, #other", fail_url="meta.json", budget_ms=300)
    assert [u.rsplit("/", 1)[-1] for u in failed["injected"]] == ["meta.json"]
    assert failed["residual_count"] == 2 and [r["id"] for r in failed["residual"]] == ["metadata", "other"]
    cycle = btk.chrome_probe(str(page), "hash-cycle", hashes=("#a", "#b", "#c"), budget_ms=50)
    assert [s["hash"] for s in cycle["steps"]] == ["", "#a", "#b", "#c"]
    assert cycle["final_delta"]["style"] == 3 and cycle["final_delta"]["duplicate_ids"] == 2


def test_chrome_inspect_unifies_read_only_slices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "all.html"
    page.write_text("<h1>All</h1>", encoding="utf-8")
    calls: list[str] = []
    lifecycles: list[str] = []

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []

        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append(method)
            if method == "Page.navigate":
                self.events.append({
                    "method": "Network.responseReceived",
                    "params": {
                        "type": "Document",
                        "frameId": "main",
                        "response": {
                            "url": "http://127.0.0.1/all.html",
                            "status": 200,
                            "statusText": "OK",
                            "mimeType": "text/html",
                            "protocol": "http/1.1",
                            "headers": {"X-Test": "ok"},
                        },
                    },
                })
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Performance.getMetrics":
                return {"metrics": [{"name": "Nodes", "value": 12}]}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "resource_count" in expr:
                    return {"result": {"value": {"navigation": None, "resource_count": 2}}}
                if "external" in expr:
                    return {"result": {"value": {"total": 1, "items": [{"kind": "a", "url": "http://127.0.0.1/x", "label": "X", "external": False}]}}}
                if "missing_placeholder_count" in expr:
                    return {"result": {"value": {"form_count": 1, "forms": [], "field_count": 1, "fields": [], "missing_label_count": 0, "missing_placeholder_count": 0}}}
                if "headings" in expr:
                    return {"result": {"value": {"title": "All", "lang": "ja", "charset": "UTF-8", "canonical": "", "icon": "", "metas": {}, "headings": []}}}
                if "svg_count" in expr:
                    return {"result": {"value": {"image_count": 0, "broken_count": 0, "missing_alt_count": 0, "svg_count": 1, "video_count": 0, "audio_count": 0, "canvas_count": 0, "images": [], "canvases": []}}}
                if "used_families" in expr:
                    return {"result": {"value": {"face_count": 0, "loaded_count": 0, "faces": [], "used_families": ["sans-serif"]}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp, lifecycles)

    rc = btk.main([
        "chrome", "inspect", str(page),
        "--checks", "headers", "fonts", "media", "meta", "forms", "links", "perf",
        "--link-kind", "a", "--limit", "5",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert list(out) == ["perf", "links", "forms", "meta", "media", "fonts", "headers"]
    assert lifecycles == ["open", "close"]
    assert calls.count("Performance.enable") == 1
    assert calls.count("Runtime.enable") == 1
    assert calls.count("Network.enable") == 1
    assert out["perf"]["metrics"] == {"Nodes": 12}
    assert out["links"]["kind"] == "a" and out["links"]["total"] == 1
    assert out["headers"]["status"] == 200 and out["headers"]["headers"] == {"x-test": "ok"}

    for bad in ({"checks": ("links",), "link_kind": "bad"}, {"checks": ("links",), "limit": 0}, {"checks": ("media",), "limit": 0}):
        with pytest.raises(ValueError):
            btk.chrome_inspect(str(page), **bad)
    assert lifecycles == ["open", "close"]


@pytest.mark.browser
def test_chrome_inspect_read_only_slices_real_chromium(capsys: pytest.CaptureFixture[str]) -> None:
    import http.server
    import threading

    html = (
        "<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
        "<title>Unified Inspect</title>"
        "<link rel='icon' href='data:,'>"
        "<link rel='stylesheet' href='/missing-or-noop.css'>"
        "<meta name='description' content='single-launch'>"
        "</head><body><h1>Hello</h1>"
        "<a href='/next'>Next</a>"
        "<form><label for='q'>Query</label><input id='q' type='text' placeholder='Search'></form>"
        "<svg width='8' height='8'></svg>"
        "</body></html>"
    ).encode("utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("X-Inspect-Header", "unified")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/css")
                self.send_header("Content-Length", "0")
                self.end_headers()

        def log_message(self, format, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        rc = btk.main([
            "chrome", "inspect", url,
            "--checks", "perf", "links", "forms", "meta", "media", "fonts", "headers",
            "--link-kind", "a", "--budget-ms", "100",
        ])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert list(out) == ["perf", "links", "forms", "meta", "media", "fonts", "headers"]
        assert out["headers"]["status"] == 200
        assert out["headers"]["headers"].get("x-inspect-header") == "unified"
        assert out["meta"]["title"] == "Unified Inspect" and out["meta"]["lang"] == "ja"
        assert out["links"]["kind"] == "a" and [i["label"] for i in out["links"]["items"]] == ["Next"]
        assert out["forms"]["form_count"] == 1 and out["forms"]["missing_placeholder_count"] == 0
        assert out["media"]["svg_count"] == 1
        assert isinstance(out["fonts"]["used_families"], list)
        assert isinstance(out["perf"]["metrics"], dict) and out["perf"]["metrics"]
    finally:
        server.shutdown()
        server.server_close()


def test_chrome_inspect_device_query_style(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "card.html"
    page.write_text("<div class='card'>Hi</div>", encoding="utf-8")
    calls: list[tuple[str, dict | None]] = []
    lifecycles: list[str] = []

    class FakeCdp(FakeCdpPage):
        def __init__(self):
            self.events = []

        def call(self, method: str, params: dict | None = None) -> dict:
            calls.append((method, params))
            if method == "Page.navigate":
                return {"frameId": "main", "loaderId": "loader"}
            if method == "Performance.getMetrics":
                return {"metrics": [{"name": "Nodes", "value": 4}]}
            if method == "Page.getLayoutMetrics":
                return {"cssContentSize": {"width": 412, "height": 900}, "cssLayoutViewport": {"clientWidth": 412, "clientHeight": 915}}
            if method == "Runtime.evaluate":
                expr = (params or {}).get("expression", "")
                if "inline_style" in expr:
                    return {"result": {"value": {"matched": 1, "elements": [{"index": 0, "tag": "div", "id": "", "classes": ["card"], "inline_style": "", "rect": {"x": 0, "y": 0, "width": 100, "height": 20}, "computed": {"color": "rgb(0, 0, 0)"}}]}}}
                if "document.querySelectorAll" in expr:
                    return {"result": {"value": {"matched": 1, "elements": [{"index": 0, "tag": "div", "id": "", "classes": ["card"], "attrs": {"class": "card"}, "text": "Hi", "visible": True, "rect": {"x": 0, "y": 0, "width": 100, "height": 20}}]}}}
            return {}

    use_fake_cdp(monkeypatch, FakeCdp, lifecycles)

    rc = btk.main([
        "chrome", "inspect", str(page),
        "--device", "pixel",
        "--checks", "layout", "query", "style",
        "--selector", ".card", "--prop", "color",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert list(out) == ["layout", "query", "style"]
    assert lifecycles == ["open", "close"]
    by_method = dict(calls)
    assert by_method["Emulation.setDeviceMetricsOverride"]["width"] == 412
    assert by_method["Emulation.setDeviceMetricsOverride"]["height"] == 915
    assert by_method["Emulation.setDeviceMetricsOverride"]["mobile"] is True
    assert "Emulation.setTouchEmulationEnabled" in by_method
    assert "Emulation.setUserAgentOverride" in by_method
    assert out["query"]["matched"] == 1 and out["query"]["elements"][0]["text"] == "Hi"
    assert out["style"]["properties"] == ["color"]
    assert out["style"]["elements"][0]["computed"] == {"color": "rgb(0, 0, 0)"}

    for bad in (
        {"checks": ("query",)},
        {"checks": ("style",)},
        {"checks": ("layout",), "selector": ".card"},
        {"checks": ("layout",), "device": "nokia"},
        {"checks": ("query",), "selector": ".card", "limit": 0},
    ):
        with pytest.raises(ValueError):
            btk.chrome_inspect(str(page), **bad)
    assert lifecycles == ["open", "close"]


@pytest.mark.browser
def test_chrome_inspect_batch_real_chromium(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ok_page = tmp_path / "ok.html"
    ok_page.write_text(
        "<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>OK Page</title><link rel='icon' href='data:,'>"
        "<style>body{margin:0}h1{font-size:24px}</style></head>"
        "<body><h1>Responsive</h1></body></html>",
        encoding="utf-8",
    )
    wide_page = tmp_path / "wide.html"
    wide_page.write_text(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Wide Page</title><link rel='icon' href='data:,'>"
        "<style>body{margin:0}h1{font-size:32px}.wide{width:900px}</style></head>"
        "<body><h1 class='wide'>Overflow</h1></body></html>",
        encoding="utf-8",
    )
    rc = btk.main([
        "chrome", "inspect", str(ok_page), str(wide_page),
        "--site-root", str(tmp_path),
        "--device", "pixel",
        "--checks", "layout", "meta", "query", "style",
        "--selector", "h1", "--prop", "fontSize",
        "--budget-ms", "100",
    ])
    assert rc == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 2
    assert rows[0]["html_path"] == str(ok_page.resolve())
    assert rows[1]["html_path"] == str(wide_page.resolve())
    assert rows[0]["layout"]["horizontal_overflow"] is False
    assert rows[1]["layout"]["horizontal_overflow"] is True
    assert rows[0]["meta"]["title"] == "OK Page" and rows[1]["meta"]["title"] == "Wide Page"
    assert rows[0]["query"]["elements"][0]["text"] == "Responsive"
    assert rows[1]["query"]["elements"][0]["text"] == "Overflow"
    assert rows[0]["style"]["elements"][0]["computed"]["fontSize"] == "24px"
    assert rows[1]["style"]["elements"][0]["computed"]["fontSize"] == "32px"




def test_chrome_parser_shared_runtime_keeps_command_specific_defaults():
    """One runtime option owner; each command retains its former defaults."""
    parser = btk._chrome_parser()
    # (minimal valid arguments, budget default, default viewport if present)
    cases = [
        (["dom", "page.html"], None, None),
        (["shot", "page.html", "--out", "a.png"], None, (1280, 720)),
        (["pdf", "page.html", "--out", "a.pdf"], None, None),
        (["eval", "page.html", "1+1"], None, None),
        (["console", "page.html"], 200, None),
        (["layout", "page.html"], None, (1280, 720)),
        (["a11y", "page.html"], None, None),
        (["net", "page.html"], 200, None),
        (["security", "page.html"], None, None),
        (["storage", "page.html"], None, None),
        (["inspect", "page.html"], 200, (None, None)),
        (["patch", "page.html", "p"], None, (1280, 720)),
        (["preview", "page.html"], 200, (1280, 720)),
        (["query", "page.html", "p"], None, (1280, 720)),
        (["style", "page.html", "p"], None, (1280, 720)),
        (["perf", "page.html"], 200, None),
        (["links", "page.html"], None, None),
        (["forms", "page.html"], None, None),
        (["meta", "page.html"], None, None),
        (["media", "page.html"], None, None),
        (["fonts", "page.html"], None, None),
        (["probe", "card-heights", "page.html"], 200, None),
        (["headers", "page.html"], 200, None),
        (["coverage", "page.html"], 200, None),
        (["emulate", "page.html"], 200, (None, None)),
        (["act", "page.html"], 200, (1280, 720)),
    ]
    for argv, budget, viewport in cases:
        args = parser.parse_args(argv)
        assert (args.budget_ms, args.timeout_s, args.executable, args.no_sandbox) == (budget, 30.0, None, False), argv
        if viewport is not None:
            assert (args.width, args.height) == viewport, argv
        changed = parser.parse_args([*argv, "--budget-ms", "17", "--timeout-s", "2", "--executable", "chrome", "--no-sandbox"])
        assert (changed.budget_ms, changed.timeout_s, changed.executable, changed.no_sandbox) == (17, 2.0, Path("chrome"), True), argv
        with pytest.raises(SystemExit) as failed:
            parser.parse_args([*argv, "--timeout-s", "not-a-number"])
        assert failed.value.code == 2, argv
    for argv in (["which"], ["ext", "manifest.json"]):
        args = parser.parse_args(argv)
        assert not hasattr(args, "budget_ms") and not hasattr(args, "no_sandbox")


def test_chrome_cli_keeps_standalone_entry_help(tmp_path):
    """The copied btk.py remains independently usable; no btklib import."""
    import sys
    script = tmp_path / "btk.py"
    script.write_bytes((ROOT / "btk.py").read_bytes())
    result = subprocess.run([sys.executable, "-S", str(script), "chrome", "--help"], cwd=tmp_path,
                            text=True, capture_output=True, check=True)
    for command in ("inspect", "probe", "coverage", "emulate", "act"):
        assert command in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize("command,flags,payload,expected,positionals,keywords", [
    ("console", ["--fail-on-error"], {"messages": [{"level": "log", "text": "hello"}], "error_count": 1},
     "[log] hello\n", (), {}),
    ("layout", ["--width", "320", "--height", "800"],
     {"content_size": {"width": 320, "height": 800}, "horizontal_overflow": False, "nodes": 3},
     "320x800 overflow=False nodes=3\n", (), {"width": 320, "height": 800}),
    ("a11y", ["--role", "button", "--limit", "3"], {"nodes": [{"role": "button", "name": "go"}]},
     "button: go\n", (), {"role": "button", "limit": 3}),
    ("net", ["--fail-on-error"], {"requests": [{"failed": False,"status": 200,"method": "GET","url": "/ok"},
                                              {"failed": True,"status": None,"method": "GET","url": "/bad"}], "error_count": 1},
     "200 GET /ok\nFAILED GET /bad\n", (), {}),
    ("security", [], {"security_state": "secure", "certificate": {"protocol": "TLS", "issuer": "Example"}},
     "secure TLS Example\n", (), {}),
    ("storage", [], {"cookie_count": 2, "local_storage_keys": ["key"], "session_storage_keys": []},
     "cookies=2 localStorage=['key'] sessionStorage=[]\n", (), {}),
    ("query", ["p", "--limit", "4", "--width", "400"],
     {"matched": 2, "elements": [{"id": "id", "index": 0, "tag": "p", "visible": True, "text": "hello"},
                                   {"id": "", "index": 1, "tag": "p", "visible": False, "text": ""}]},
     "matched=2\n[0] <p#id> visible=True 'hello'\n[1] <p> visible=False ''\n", ("p",),
     {"limit": 4, "width": 400, "height": 720}),
    ("style", ["p", "--prop", "color", "--prop", "font-family", "--limit", "3"],
     {"matched": 1, "elements": [{"id": "", "index": 0, "tag": "p", "computed": {"color": "red", "font-family": "sans"}}]},
     "matched=1\n[0] <p> color=red font-family=sans\n", ("p",),
     {"limit": 3, "width": 1280, "height": 720, "props": ["color", "font-family"]}),
    ("perf", [], {"navigation": None, "resource_count": 5, "metrics": {"Nodes": 3}},
     "dcl=Nonems load=Nonems resources=5 nodes=3\n", (), {}),
    ("links", ["--kind", "img", "--limit", "7"], {"total": 1, "external_count": 0,
     "items": [{"kind": "img", "url": "/image.png", "label": "logo"}]},
     "total=1 external=0\n[img] /image.png (logo)\n", (), {"kind": "img", "limit": 7}),
    ("forms", [], {"form_count": 1, "field_count": 2, "missing_label_count": 0, "missing_placeholder_count": 1},
     "forms=1 fields=2 missing_label=0 missing_placeholder=1\n", (), {}),
    ("meta", [], {"title": "Title", "lang": "ja", "metas": {"a": "b"}, "headings": ["h"]},
     "title='Title' lang='ja' metas=1 headings=1\n", (), {}),
    ("media", ["--limit", "8"], {"image_count": 1, "broken_count": 0, "missing_alt_count": 1, "svg_count": 2, "canvas_count": 3},
     "images=1 broken=0 missing_alt=1 svg=2 canvas=3\n", (), {"limit": 8}),
    ("fonts", [], {"face_count": 2, "loaded_count": 1, "used_families": ["Meiryo"]},
     "faces=2 loaded=1 used=1\n", (), {}),
    ("headers", [], {"status": 200, "protocol": "h2", "headers": {"type": "html"}},
     "status=200 protocol=h2 headers=1\n", (), {}),
])
def test_chrome_observation_cli_preserves_output_arguments_and_failure_codes(
        monkeypatch, capsys, command, flags, payload, expected, positionals, keywords):
    """The common dispatch passes the same public API arguments and emits the same text/JSON or errors."""
    calls = []
    runtime = {"budget_ms": 17, "timeout_s": 2.0, "executable": Path("chrome"), "no_sandbox": True}
    argv = ["chrome", command, "dummy.html", *flags, "--budget-ms", "17", "--timeout-s", "2",
            "--executable", "chrome", "--no-sandbox"]

    def observe(*args, **kwargs):
        calls.append((args, kwargs))
        return payload

    monkeypatch.setattr(btk, "chrome_" + command, observe)
    code = int(command in ("console", "net"))
    assert btk.main(argv) == code
    assert capsys.readouterr() == (expected, "")
    assert btk.main(argv + ["--json"]) == code
    assert capsys.readouterr() == (btk.dumps(payload), "")
    assert calls == [(("dummy.html", *positionals), {**keywords, **runtime})] * 2
    # JSON mode must never evaluate the text-only fields.
    monkeypatch.setattr(btk, "chrome_" + command, lambda *a, **k: {"error_count": 0})
    assert btk.main(argv + ["--json"]) == 0
    assert capsys.readouterr() == (btk.dumps({"error_count": 0}), "")

    def fail(*args, **kwargs):
        raise ValueError("fixture failure")

    monkeypatch.setattr(btk, "chrome_" + command, fail)
    assert btk.main(argv) == 1
    assert capsys.readouterr() == ("", "btk.py chrome: fixture failure\n")
