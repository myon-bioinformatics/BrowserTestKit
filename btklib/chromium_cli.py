"""Chromium CLI capture: screenshot and print-to-PDF without Playwright.

Uses ``btk.find_browser`` to resolve a system Chromium/Chrome (or an explicit
path), then launches ``--headless=new`` with ``--screenshot`` / ``--print-to-pdf``.
Some Chromium builds write the file and then hang; this module waits for a
structurally complete artifact (not just magic bytes) and terminates the
process group.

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
# Baseline flags never include --no-sandbox; that weakens the browser sandbox
# and is only added when the caller opts in (containers/CI often need it).
DEFAULT_FLAGS = (
    "--headless=new",
    "--disable-gpu",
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


def check_pdf(data: bytes) -> None:
    """Reject incomplete or header-only PDF bytes.

    Fleet note: Ironmate's ``cdn_pypdf_pages`` uses pypdf for page geometry; that
    is heavier than a capture gate needs. Here we only require a ``%PDF`` header
    and a terminal ``%%EOF`` so mid-write / magic-only files are not accepted.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("PDF data must be bytes")
    raw = bytes(data)
    if len(raw) < 16 or not raw.startswith(PDF_MAGIC):
        raise ValueError("not a PDF header")
    if b"%%EOF" not in raw:
        raise ValueError("PDF missing %%EOF trailer")
    tail = raw.rstrip(b"\0\r\n\t ")
    if not tail.endswith(b"%%EOF"):
        raise ValueError("PDF %%EOF is not at the end")


def artifact_complete(kind: str, data: bytes) -> bool:
    """True when ``data`` is a finished PNG or PDF suitable to stop the writer."""
    try:
        if kind == "png":
            btk.png_dimensions(data)
            return True
        if kind == "pdf":
            check_pdf(data)
            return True
    except ValueError:
        return False
    raise ValueError(f"unknown artifact kind: {kind}")


def _wait_artifact(path: Path, kind: str, *, timeout: float, proc) -> None:
    """Poll until ``path`` is structurally complete, then stop ``proc``.

    Magic alone is not enough: Chromium may still be writing when the header
    appears. We require two consecutive reads with the same size and a passing
    ``artifact_complete`` check before killing the process group.
    """
    deadline = time.monotonic() + timeout
    last_ok_size: int | None = None
    while time.monotonic() < deadline:
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if artifact_complete(kind, data):
            size = len(data)
            if last_ok_size == size:
                _stop(proc)
                return
            last_ok_size = size
        else:
            last_ok_size = None
        if proc.poll() is not None:
            if artifact_complete(kind, data):
                return
            raise RuntimeError(
                f"chromium exited {proc.returncode} before writing a complete {path.name}"
                + (f": {path}" if not path.exists() else " (artifact incomplete)")
            )
        time.sleep(0.05)
    _stop(proc)
    try:
        final = path.read_bytes()
    except OSError:
        final = b""
    if artifact_complete(kind, final):
        return
    raise TimeoutError(f"chromium did not write a complete {path.name} within {timeout:.0f}s")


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


def _launch(chromium: str, *args: str, no_sandbox: bool = False):
    flags = DEFAULT_FLAGS + (("--no-sandbox",) if no_sandbox else ())
    command = cli_args.Command((chromium, *flags, *args))
    # Start a new session so we can kill the whole Chromium tree.
    # Discard stdout/stderr: an unread PIPE can fill and stall Chromium while we
    # wait on the artifact (cli_args bounded drain needs process exit; hung
    # Chromium never exits, so DEVNULL is the safe hang-resistant choice).
    return __import__("subprocess").Popen(
        command.argv,
        stdout=__import__("subprocess").DEVNULL,
        stderr=__import__("subprocess").DEVNULL,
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
    no_sandbox: bool = False,
) -> dict:
    """Write a PNG of ``url`` at ``width``×``height``. Returns capture metadata."""
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ValueError("width and height must be positive integers")
    if type(no_sandbox) is not bool:
        raise TypeError("no_sandbox must be bool")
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
        no_sandbox=no_sandbox,
    )
    try:
        _wait_artifact(out, "png", timeout=timeout, proc=proc)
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
    no_sandbox: bool = False,
) -> dict:
    """Write a PDF of ``url`` (Chromium's print path; Ctrl+P equivalent)."""
    if type(no_sandbox) is not bool:
        raise TypeError("no_sandbox must be bool")
    if not isinstance(url, str) or not url:
        raise ValueError("url is required")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    found = resolve_chromium(executable)
    extra: list[str] = [f"--print-to-pdf={out}", "--no-pdf-header-footer"]
    proc, command = _launch(found["path"], *extra, url, no_sandbox=no_sandbox)
    try:
        _wait_artifact(out, "pdf", timeout=timeout, proc=proc)
    finally:
        _stop(proc)
    data = out.read_bytes()
    check_pdf(data)
    return {
        "kind": "pdf",
        "url": url,
        "path": str(out),
        "bytes": len(data),
        "sha256": __import__("hashlib").sha256(data).hexdigest(),
        "executable": found,
        "argv": list(command.argv),
    }
