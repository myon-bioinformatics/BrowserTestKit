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
