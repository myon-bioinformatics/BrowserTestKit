#!/usr/bin/env python3
"""Record script elements after Chromium runs the page.

Source HTML script facts come from BlueProbe when a checkout is supplied.
This module does not parse source HTML itself and does not decide that a
script is unused.

    python -m btklib.script_snapshot page fixtures/script_snapshot.html --blueprobe /path/to/blueprobe.py

Exit codes: 0 OK; 2 usage or input error.
"""
from __future__ import annotations

import argparse, hashlib, importlib.util, json, os, subprocess, sys
from pathlib import Path

import btk
from btklib.measure_tools import _launch_flags, _no_sandbox, _null_serve, _page_href, _target_url, _wait_devtools
from btklib.page_text import load as load_html

SCHEMA = "btk-script-snapshot/1"

RENDER_JS = r"""
(() => [...document.scripts].map((el, index) => {
  const src = el.getAttribute("src");
  const inline = src === null;
  const text = inline ? (el.textContent || "") : "";
  return {
    index,
    src,
    inline,
    inline_bytes: inline ? new TextEncoder().encode(text).length : 0,
    type: el.getAttribute("type"),
    defer: el.hasAttribute("defer"),
    async: el.hasAttribute("async"),
    nomodule: el.hasAttribute("nomodule"),
  };
}))()
"""


def load_blueprobe(path: Path):
    path = Path(path).resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    name = "_btk_script_blueprobe_" + digest
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    observe = getattr(getattr(module, "scripts", None), "observe", None)
    if not callable(observe):
        raise ValueError("the supplied BlueProbe lacks scripts.observe")
    return observe, digest


def source_scripts(target: str, blueprobe: Path) -> dict:
    loaded = load_html(target)
    observe, digest = load_blueprobe(blueprobe)
    report = observe(loaded["html"])
    return {"schema": SCHEMA, "kind": "source", "url": loaded["url"],
            "blueprobe_sha256": digest, "observation": report}


def rendered_scripts(target: str, *, width=800, height=600, timeout_s=30.0) -> dict:
    resolved = btk.resolve_chromium()
    page, root = _target_url(target, None)
    server = btk.serve_static(root) if root is not None else None
    with (server or _null_serve()) as base:
        url = _page_href(page, base)
        with btk._chromium_profile() as profile_dir:
            cmd = [resolved["path"], f"--user-data-dir={profile_dir}",
                   *_launch_flags(headed=False, width=width, height=height, no_sandbox=_no_sandbox()),
                   "about:blank"]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=os.name == "posix")
            client = None
            try:
                client = btk._CdpLiteClient(_wait_devtools(profile_dir, proc, timeout_s), timeout_s=timeout_s)
                btk._cdp_viewport(client, width, height)
                btk._cdp_navigate(client, url, timeout_s=timeout_s)
                records = btk._cdp_eval(client, RENDER_JS)
                inline_bytes = sum(row["inline_bytes"] for row in records)
                return {"schema": SCHEMA, "kind": "rendered", "chromium": resolved,
                        "viewport": {"width": width, "height": height},
                        "scripts": len(records), "inline_bytes": inline_bytes, "records": records}
            finally:
                if client is not None:
                    client.close()
                btk._stop_chromium(proc)


def compare_scripts(source: dict, rendered: dict) -> dict:
    source_count = source["observation"]["scripts"]
    rendered_count = rendered["scripts"]
    return {"source_scripts": source_count, "rendered_scripts": rendered_count,
            "added_after_script": rendered_count - source_count,
            "source_duplicate_src_extra": source["observation"]["duplicate_src_extra"],
            "source_inline_bytes": source["observation"]["inline_bytes"]}


def page_snapshot(target: str, blueprobe: Path, *, width=800, height=600) -> dict:
    source = source_scripts(target, blueprobe)
    rendered = rendered_scripts(target, width=width, height=height)
    return {"schema": SCHEMA, "kind": "compare", "source": source, "rendered": rendered,
            "changed": compare_scripts(source, rendered)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    page = sub.add_parser("page", help="render script elements and compare with BlueProbe source facts")
    page.add_argument("target")
    page.add_argument("--blueprobe", type=Path, required=True)
    page.add_argument("--size", default="800x600")
    rendered = sub.add_parser("rendered", help="record script elements after Chromium")
    rendered.add_argument("target")
    rendered.add_argument("--size", default="800x600")
    args = parser.parse_args(argv)
    try:
        width, height = (int(part) for part in args.size.lower().split("x", 1))
        if args.command == "rendered":
            result = rendered_scripts(args.target, width=width, height=height)
        else:
            result = page_snapshot(args.target, args.blueprobe, width=width, height=height)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
