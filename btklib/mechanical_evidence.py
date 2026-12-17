#!/usr/bin/env python3
"""Playwright-free mechanical browser evidence: Chromium CLI shots → compressed GIF → receipt.

Three plan shapes share one capture/encode/judge path:

* **A (IDs / URLs)** — ``--plan`` shots with ``url`` / ``viewport`` / ``label`` (no interactive steps).
* **B (blocks / pages)** — ``--paged-html`` splits print HTML on page markers, screenshots each page,
  and optionally writes the full Ctrl+P PDF via ``--pdf``.
* **C (emoji trail)** — ``--trail`` + ``--registry`` expands through ``btklib.route_trail`` then shoots each stop.

Encoding uses PySaiyanWeBoo's ``gif.js`` ``Encoder`` under Node (no DOM, no Playwright). Judgment reuses
``btk.py check-png`` structure plus the receipt's digests; optional stills seal with
``btk.py check-capture-evidence``.

    python -m btklib.mechanical_evidence out/demo.gif --serve fixtures \\
        --shot '🏠|/index.html|800x600' --force
    python -m btklib.mechanical_evidence out/pages.gif --paged-html pages.html --pdf out/pages.pdf
    python -m btklib.mechanical_evidence out/trail.gif --serve fixtures \\
        --trail '🏠 → 🗺' --registry fixtures/route_trail_registry.json --hash-routing
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import btk
from btklib import route_trail
from btklib.image_backend import load_backend
from btklib.vendor_sources import cli_args

SCHEMA = "btk-mechanical-evidence/1"
PACKAGE = Path(__file__).resolve().parent
ENCODE_JS = PACKAGE / "encode_gif_node.mjs"
PAGE_MARK = re.compile(
    r"(?:<!--\s*btk:page\s*-->)|(?:<hr\b[^>]*\bdata-btk-page\b[^>]*/?>)",
    re.IGNORECASE,
)
PAGE_BREAK_STYLE = re.compile(
    r"break-(?:before|after)\s*:\s*page|page-break-(?:before|after)\s*:\s*always",
    re.IGNORECASE,
)


def parse_viewport(text: str) -> tuple[int, int]:
    width, sep, height = text.lower().partition("x")
    if not sep or not width.isdigit() or not height.isdigit() or int(width) < 1 or int(height) < 1:
        raise ValueError(f"viewport must be WIDTHxHEIGHT: {text!r}")
    return int(width), int(height)


def parse_shot(text: str) -> dict:
    parts = text.split("|")
    if len(parts) != 3 or not parts[1]:
        raise ValueError(f"shot must be 'label|url|WIDTHxHEIGHT': {text!r}")
    return {"label": parts[0], "url": parts[1], "viewport": parts[2]}


def check_plan(shots: list, *, hold_ms: int = 800) -> list[dict]:
    if not shots:
        raise ValueError("no shots (use --shot, --plan, --paged-html or --trail)")
    checked = []
    for shot in shots:
        if not isinstance(shot, dict) or not isinstance(shot.get("url"), str) or not shot["url"]:
            raise ValueError(f"shot needs a url: {shot!r}")
        if shot.get("steps"):
            raise ValueError(
                "mechanical evidence rejects interactive steps "
                "(use btklib.evidence_gif / Playwright for click/fill/layout)"
            )
        checked.append({
            "label": str(shot.get("label", shot["url"])),
            "url": shot["url"],
            "viewport": parse_viewport(str(shot.get("viewport", "1280x800"))),
            "hold_ms": int(shot.get("hold", hold_ms)),
        })
    return checked


def split_paged_html(html: str) -> list[str]:
    """Split print HTML into one document per page/block.

    Markers (first match wins):
    1. ``<!-- btk:page -->`` or ``<hr data-btk-page>``
    2. Sibling elements whose inline style sets ``page-break-*`` / ``break-*: page``
    3. Whole document as a single page
    """
    if not isinstance(html, str) or not html.strip():
        raise ValueError("paged HTML is empty")
    if PAGE_MARK.search(html):
        parts = [p for p in PAGE_MARK.split(html) if p.strip()]
        if len(parts) < 1:
            raise ValueError("paged HTML markers produced no pages")
        return [_as_document(part, index) for index, part in enumerate(parts, 1)]
    # Elements with page-break styles: wrap each top-level break carrier.
    chunks = _split_break_elements(html)
    if chunks:
        return [_as_document(chunk, index) for index, chunk in enumerate(chunks, 1)]
    return [html if "<html" in html.lower() else _as_document(html, 1)]


def _as_document(fragment: str, index: int) -> str:
    body = fragment.strip()
    if re.search(r"<html\b", body, re.I):
        return body
    return (
        "<!doctype html><html><head><meta charset=utf-8>"
        f"<title>page {index}</title>"
        "<style>html,body{margin:0;background:#fff}</style></head><body>"
        f"{body}</body></html>"
    )


def _split_break_elements(html: str) -> list[str]:
    """Heuristic: split on block tags that declare a page break in style=."""
    pattern = re.compile(
        r"(<(?:div|section|article|hr)\b[^>]*style=\"[^\"]*(?:"
        + PAGE_BREAK_STYLE.pattern
        + r")[^\"]*\"[^>]*>)",
        re.IGNORECASE,
    )
    if not pattern.search(html):
        return []
    parts = pattern.split(html)
    # Keep break tag with the following content.
    pages, buf = [], ""
    for part in parts:
        if pattern.fullmatch(part or ""):
            if buf.strip():
                pages.append(buf)
            buf = part
        else:
            buf += part
    if buf.strip():
        pages.append(buf)
    return [p for p in pages if p.strip()] if len(pages) > 1 else []


def shots_from_trail(
    trail: str,
    registry_text: str,
    *,
    base: str,
    hash_routing: bool = True,
    viewport: str = "1280x800",
    map_name: str | None = None,
) -> list[dict]:
    registry = route_trail.load_registry(registry_text, map_name=map_name)
    rows = route_trail.resolve(trail, registry, base=base, hash_routing=hash_routing)
    return [
        {"label": row.get("emoji", row["route"]), "url": row["url"], "viewport": viewport}
        for row in rows
    ]


def _absolute_url(url: str, origin: str | None) -> str:
    if url.startswith(("http://", "https://", "file://", "data:")):
        return url
    if origin is None:
        raise ValueError(f"relative url {url!r} needs --serve")
    return origin.rstrip("/") + "/" + url.lstrip("/")


def png_rgba(png: bytes) -> tuple[int, int, bytes]:
    """Decode PNG to contiguous RGBA bytes via the locked pillow_min backend."""
    backend = load_backend()
    width, height, rows = backend.decode_png_rgba(png)
    return width, height, b"".join(rows)


def encode_gif(
    frames: list[tuple[bytes, int]],
    *,
    colors: int = 255,
    max_bytes: int | None = None,
    comment: str = "BrowserTestKit mechanical_evidence",
) -> tuple[bytes, dict]:
    """Compress PNG frames with PSWB gif.js Encoder under Node (Playwright-free)."""
    if not frames:
        raise ValueError("no frames to encode")
    try:
        import pysaiyanweboo as pswb
    except ImportError as exc:
        raise RuntimeError(
            "GIF encode needs PySaiyanWeBoo (uv run --group pages) so gif.js can be loaded"
        ) from exc
    if not ENCODE_JS.is_file():
        raise RuntimeError(f"missing encoder bridge {ENCODE_JS}")
    width = height = None
    payload_frames = []
    for png, delay_ms in frames:
        w, h, rgba = png_rgba(png)
        if width is None:
            width, height = w, h
        elif (w, h) != (width, height):
            raise ValueError(f"frame size {w}x{h} != {width}x{height}")
        payload_frames.append({"delayMs": int(delay_ms), "rgbaB64": base64.b64encode(rgba).decode("ascii")})
    with tempfile.TemporaryDirectory(prefix="btk-gif-") as tmp:
        gif_js = Path(tmp) / "gif.js"
        gif_js.write_text(pswb.js_source("gif.js"), encoding="utf-8", newline="\n")
        payload = {
            "gifJs": str(gif_js),
            "width": width,
            "height": height,
            "colors": colors,
            "maxBytes": max_bytes or 0,
            "comment": comment,
            "frames": payload_frames,
        }
        result = cli_args.run_node(
            ENCODE_JS,
            stdin=json.dumps(payload),
            timeout=120,
            max_output_bytes=32 * 1024 * 1024,
        )
        if result.returncode != 0:
            raise RuntimeError(f"gif encode failed: {result.stderr or result.stdout}")
        body = json.loads(result.stdout)
    data = base64.b64decode(body["gifB64"])
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise RuntimeError("encoder did not return a GIF")
    return data, body["report"]


def record(
    out_gif: Path,
    shots: list[dict],
    *,
    serve_dir: Path | None = None,
    executable: str | Path | None = None,
    stills: Path | None = None,
    pdf_out: Path | None = None,
    paged_source_url: str | None = None,
    colors: int = 255,
    max_bytes: int | None = None,
    hold_ms: int = 800,
    last_hold_ms: int = 1600,
    force: bool = False,
    sha: str | None = None,
    no_sandbox: bool = False,
) -> dict:
    """Capture shots with Chromium CLI, encode GIF, write receipt beside the GIF."""
    plan = check_plan(shots, hold_ms=hold_ms)
    out_gif = Path(out_gif)
    receipt_path = out_gif.with_suffix(".json")
    if out_gif.exists() and not force:
        raise FileExistsError(f"{out_gif} exists (pass --force)")
    out_gif.parent.mkdir(parents=True, exist_ok=True)
    if stills is not None:
        stills = Path(stills)
        stills.mkdir(parents=True, exist_ok=True)

    captures: list[dict] = []
    frames: list[tuple[bytes, int]] = []
    with btk.serve_static(serve_dir) as origin:
        if pdf_out is not None:
            if paged_source_url is None:
                raise ValueError("--pdf needs the original paged HTML url")
            btk.chrome_pdf(
                _absolute_url(paged_source_url, origin),
                out=pdf_out,
                executable=executable,
                no_sandbox=no_sandbox,
            )
        for index, shot in enumerate(plan):
            width, height = shot["viewport"]
            label = shot["label"]
            url = _absolute_url(shot["url"], origin)
            if stills:
                png_path = stills / f"{index + 1:02d}-{_safe(label)}-{width}x{height}.png"
            else:
                fd, filename = tempfile.mkstemp(prefix="btk-shot-", suffix=".png")
                os.close(fd)
                png_path = Path(filename)
            try:
                meta = btk.chrome_screenshot(
                    url, out=png_path, width=width, height=height, executable=executable,
                    no_sandbox=no_sandbox,
                )
                png = Path(meta["path"]).read_bytes()
                delay = last_hold_ms if index + 1 == len(plan) else shot["hold_ms"]
                frames.append((png, delay))
                captures.append({
                    "label": label,
                    "url": url,
                    "file": png_path.name if stills else None,
                    "bytes": meta["bytes"],
                    "sha256": meta["sha256"],
                    "width": meta["width"],
                    "height": meta["height"],
                    "viewport": meta["viewport"],
                    "status": "pass",
                })
            except Exception as exc:
                captures.append({
                    "label": label,
                    "url": url,
                    "status": "fail",
                    "error": str(exc),
                })
                raise
            finally:
                if stills is None:
                    Path(png_path).unlink(missing_ok=True)

    gif_bytes, report = encode_gif(
        frames,
        colors=colors,
        max_bytes=max_bytes,
        comment=f"BrowserTestKit mechanical_evidence {sha or 'unspecified'}",
    )
    out_gif.write_bytes(gif_bytes)
    chromium = btk.resolve_chromium(executable)
    receipt = {
        "schema": SCHEMA,
        "gif": out_gif.name,
        "bytes": len(gif_bytes),
        "sha256": hashlib.sha256(gif_bytes).hexdigest(),
        "frames": report.get("frames", len(frames)),
        "driver": "chromium-cli",
        "executable": chromium,
        "encoder": {"module": "PySaiyanWeBoo gif.js Encoder (node)", **report},
        "summary": {
            "pass": sum(1 for c in captures if c.get("status") == "pass"),
            "fail": sum(1 for c in captures if c.get("status") == "fail"),
        },
        "shots": captures,
        "plan": [{"label": s["label"], "url": s["url"], "viewport": f"{s['viewport'][0]}x{s['viewport'][1]}"} for s in plan],
        "commit": sha,
        "pdf": pdf_out.name if pdf_out else None,
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if stills is not None and sha and all(c.get("status") == "pass" and c.get("file") for c in captures):
        _seal_stills(stills, captures, sha=sha)
    return receipt


def _seal_stills(stills: Path, captures: list[dict], *, sha: str) -> None:
    names = ",".join(c["file"] for c in captures)
    cli_args.run_cli(
        Path(__file__).resolve().parents[1] / "btk.py",
        "write-capture-evidence",
        stills,
        "--receipt",
        "evidence-chromium-cli.json",
        "--project",
        "chromium-cli",
        "--captures",
        names,
        "--sha",
        sha,
        "--run-id",
        "mechanical",
        "--run-attempt",
        "1",
        "--stage",
        "complete",
        python_options=("-S",),
    )


def _safe(label: str) -> str:
    text = re.sub(r"[^\w.-]+", "-", label, flags=re.UNICODE).strip("-")
    return (text or "shot")[:40]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path, help="output GIF path")
    parser.add_argument("--shot", action="append", default=[], help="label|url|WIDTHxHEIGHT")
    parser.add_argument("--plan", type=Path, help="JSON list of shots or a receipt with plan[]")
    parser.add_argument("--serve", type=Path, help="directory to serve on loopback for relative urls")
    parser.add_argument("--paged-html", type=Path, help="print HTML to split into page/block shots (B)")
    parser.add_argument("--pdf", type=Path, help="also write Chromium print-to-PDF of the paged HTML")
    parser.add_argument("--trail", help="emoji trail e.g. '🏠 → 🗺' (C)")
    parser.add_argument("--registry", type=Path, help="route_trail registry for --trail")
    parser.add_argument("--map", dest="map_name", help="named map inside the registry file")
    parser.add_argument("--base", default=None, help="base URL for trail routes (default: served origin + /)")
    parser.add_argument("--hash-routing", action="store_true", help="trail URLs use #/route")
    parser.add_argument("--path-routing", action="store_true", help="trail URLs use /route (default with --trail)")
    parser.add_argument("--viewport", default="1280x800", help="default viewport for trail/paged shots")
    parser.add_argument("--stills", type=Path, help="directory for per-shot PNGs + capture receipt")
    parser.add_argument("--executable", help="Chromium binary (default: btk.find_browser / system)")
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="pass Chromium --no-sandbox (opt-in; needed in some containers)",
    )
    parser.add_argument("--colors", type=int, default=255)
    parser.add_argument("--max-bytes", type=int, default=None)
    parser.add_argument("--hold", type=int, default=800, help="ms per frame")
    parser.add_argument("--last-hold", type=int, default=1600, help="ms on the last frame")
    parser.add_argument("--sha", help="tested commit for stills sealing")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    shots: list[dict] = [parse_shot(s) for s in args.shot]
    paged_url = None
    serve = args.serve
    if args.plan:
        data = json.loads(args.plan.read_text(encoding="utf-8"))
        shots.extend(data["plan"] if isinstance(data, dict) and "plan" in data else data)
    page_tmpdir = None
    if args.paged_html:
        html = args.paged_html.read_text(encoding="utf-8")
        pages = split_paged_html(html)
        if serve is None:
            page_tmpdir = Path(tempfile.mkdtemp(prefix="btk-pages-"))
            serve = page_tmpdir
            dest = page_tmpdir
            url_prefix = ""
            paged_url = "/full.html"
        else:
            dest = serve / ".btk-pages"
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True)
            url_prefix = "/.btk-pages"
            paged_url = "/.btk-pages/full.html"
        for index, page in enumerate(pages, 1):
            (dest / f"page-{index:02d}.html").write_text(page, encoding="utf-8")
        (dest / "full.html").write_text(
            html if "<html" in html.lower() else _as_document(html, 0), encoding="utf-8"
        )
        shots.extend(
            {
                "label": f"page-{index:02d}",
                "url": f"{url_prefix}/page-{index:02d}.html",
                "viewport": args.viewport,
            }
            for index in range(1, len(pages) + 1)
        )
    if args.trail:
        if not args.registry:
            parser.error("--trail needs --registry")
        if serve is None and not args.base:
            parser.error("--trail needs --serve or --base")
        hash_routing = bool(args.hash_routing) if args.hash_routing or args.path_routing else True
        if args.path_routing:
            hash_routing = False
        # Resolve against a placeholder host, then keep only path/hash for --serve.
        base = args.base or "http://127.0.0.1/"
        trail_shots = shots_from_trail(
            args.trail,
            args.registry.read_text(encoding="utf-8"),
            base=base,
            hash_routing=hash_routing,
            viewport=args.viewport,
            map_name=args.map_name,
        )
        if args.base is None and serve is not None:
            from urllib.parse import urlsplit

            rewritten = []
            for shot in trail_shots:
                parts = urlsplit(shot["url"])
                relative = (parts.path or "/") + (f"#{parts.fragment}" if parts.fragment else "")
                rewritten.append({**shot, "url": relative})
            trail_shots = rewritten
        shots.extend(trail_shots)

    if args.pdf and not args.paged_html:
        parser.error("--pdf requires --paged-html")

    try:
        receipt = record(
            args.out,
            shots,
            serve_dir=serve,
            executable=args.executable,
            stills=args.stills,
            pdf_out=args.pdf,
            paged_source_url=paged_url,
            colors=args.colors,
            max_bytes=args.max_bytes,
            hold_ms=args.hold,
            last_hold_ms=args.last_hold,
            force=args.force,
            sha=args.sha,
            no_sandbox=args.no_sandbox,
        )
    except (ValueError, FileExistsError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        if page_tmpdir is not None:
            shutil.rmtree(page_tmpdir, ignore_errors=True)

    s, e = receipt["summary"], receipt["encoder"]
    print(
        f"🎞️ {args.out}  {receipt['bytes'] // 1024} KiB  frames={receipt['frames']}  "
        f"✅{s['pass']} ⛔{s['fail']}  colors={e.get('colors')}  driver=chromium-cli"
    )
    return 0 if s["fail"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
