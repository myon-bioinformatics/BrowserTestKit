"""Chromium CLI capture: screenshot and print-to-PDF without Playwright.

Uses ``btk.find_browser`` to resolve a system Chromium/Chrome (or an explicit
path), then launches ``--headless=new`` with ``--screenshot`` / ``--print-to-pdf``.
Some Chromium builds write the file and then hang; this module waits for a valid
artifact and terminates the process group.

Stdlib + the locked ``cli_args`` only. No Playwright import.
"""
from __future__ import annotations

import os
import signal
import time
from pathlib import Path

import btk
from btklib.vendor_sources import cli_args

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PDF_MAGIC = b"%PDF"
DEFAULT_FLAGS = (
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
)


def resolve_chromium(executable: str | Path | None = None) -> dict:
    """Return ``{source, path}`` for a Chromium binary that can take screenshots."""
    if executable is not None:
        path = Path(executable)
        if not path.is_file():
            raise FileNotFoundError(f"chromium executable not found: {path}")
        return {"source": "explicit", "path": str(path.resolve())}
    found = btk.find_browser("chromium", None, headless=True)
    if found["source"] == "missing" or not found.get("path"):
        # find_browser returns path=None when Playwright's own build is present;
        # for the CLI driver we need a real filesystem path.
        for name in btk.SYSTEM_CHROMIUM:
            which = __import__("shutil").which(name)
            if which:
                return {"source": "system", "path": which}
            if os.path.isabs(name) and os.path.isfile(name):
                return {"source": "system", "path": name}
        raise FileNotFoundError(
            "no Chromium/Chrome executable found (install Chrome/Chromium or pass --executable)"
        )
    return found


def _wait_artifact(path: Path, magic: bytes, *, timeout: float, proc) -> None:
    """Poll until ``path`` exists with ``magic``, then stop ``proc``'s process group."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if len(data) >= len(magic) and data.startswith(magic):
            _stop(proc)
            return
        if proc.poll() is not None:
            if len(data) >= len(magic) and data.startswith(magic):
                return
            raise RuntimeError(
                f"chromium exited {proc.returncode} before writing {path.name}"
                + (f": {path}" if not path.exists() else " (artifact incomplete)")
            )
        time.sleep(0.05)
    _stop(proc)
    if path.is_file() and path.read_bytes()[: len(magic)] == magic:
        return
    raise TimeoutError(f"chromium did not write {path} within {timeout:.0f}s")


def _stop(proc) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        proc.terminate()
    try:
        proc.wait(timeout=2)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()
        with __import__("contextlib").suppress(Exception):
            proc.wait(timeout=2)


def _launch(chromium: str, *args: str):
    command = cli_args.Command((chromium, *DEFAULT_FLAGS, *args))
    # Start a new session so we can kill the whole Chromium tree.
    return __import__("subprocess").Popen(
        command.argv,
        stdout=__import__("subprocess").DEVNULL,
        stderr=__import__("subprocess").PIPE,
        start_new_session=True,
    ), command


def screenshot(
    url: str,
    out: str | Path,
    *,
    width: int = 1280,
    height: int = 800,
    executable: str | Path | None = None,
    timeout: float = 30,
) -> dict:
    """Write a PNG of ``url`` at ``width``×``height``. Returns capture metadata."""
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ValueError("width and height must be positive integers")
    if not isinstance(url, str) or not url:
        raise ValueError("url is required")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    found = resolve_chromium(executable)
    proc, command = _launch(
        found["path"],
        f"--window-size={width},{height}",
        f"--screenshot={out}",
        url,
    )
    try:
        _wait_artifact(out, PNG_MAGIC, timeout=timeout, proc=proc)
    finally:
        _stop(proc)
    data = out.read_bytes()
    width_px, height_px = btk.png_dimensions(data)
    return {
        "kind": "screenshot",
        "url": url,
        "path": str(out),
        "bytes": len(data),
        "sha256": __import__("hashlib").sha256(data).hexdigest(),
        "width": width_px,
        "height": height_px,
        "viewport": {"width": width, "height": height},
        "executable": found,
        "argv": list(command.argv),
    }


def print_pdf(
    url: str,
    out: str | Path,
    *,
    executable: str | Path | None = None,
    timeout: float = 45,
) -> dict:
    """Write a PDF of ``url`` (Chromium's print path; Ctrl+P equivalent)."""
    if not isinstance(url, str) or not url:
        raise ValueError("url is required")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    found = resolve_chromium(executable)
    extra: list[str] = [f"--print-to-pdf={out}", "--no-pdf-header-footer"]
    proc, command = _launch(found["path"], *extra, url)
    try:
        _wait_artifact(out, PDF_MAGIC, timeout=timeout, proc=proc)
    finally:
        _stop(proc)
    data = out.read_bytes()
    return {
        "kind": "pdf",
        "url": url,
        "path": str(out),
        "bytes": len(data),
        "sha256": __import__("hashlib").sha256(data).hexdigest(),
        "executable": found,
        "argv": list(command.argv),
    }
