#!/usr/bin/env python3
"""Record real repository CLI runs as a PSWB guide terminal GIF.

Execution is CPython or the parent's njs_launch.py (no shell, no fake terminal).
PSWB renders the captured stdout/stderr; BrowserTestKit evidence_gif records it.
The resulting page is a recording, not an interactive OS shell or Pyodide session.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time


SCHEMA = "btk-guide-cli-demo/1"
LIMIT = 128 * 1024


def source(root: Path, value: str, suffixes: tuple[str, ...]) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("source must be a repository-relative path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path.suffix not in suffixes:
        raise ValueError("source path must be relative, within checkout, and have the expected suffix")
    selected = root / path
    if selected.is_symlink() or not selected.resolve().is_relative_to(root.resolve()) or not selected.is_file():
        raise ValueError("source does not exist as a regular file inside checkout")
    return selected


def load_plan(file: Path) -> list[dict]:
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("steps"), list):
        raise ValueError("expected btk-guide-cli-demo/1 with steps")
    if not 1 <= len(data["steps"]) <= 12:
        raise ValueError("expected 1-12 demo steps")
    for step in data["steps"]:
        if not isinstance(step, dict) or set(step) - {"label", "argv", "expect_stdout_contains", "exit_code"}:
            raise ValueError("unknown demo step fields")
        if not isinstance(step.get("label"), str) or not step["label"] or len(step["label"]) > 80:
            raise ValueError("step label is required")
        argv = step.get("argv")
        if not isinstance(argv, list) or not 2 <= len(argv) <= 30 or any(
            not isinstance(arg, str) or not arg or "\0" in arg or len(arg) > 1000 for arg in argv
        ) or argv[0] not in ("python", "node"):
            raise ValueError("only explicit python or node argument lists are accepted")
        if step.get("exit_code", 0) != 0:
            raise ValueError("only successful commands may seed guide GIFs")
        if not isinstance(step.get("expect_stdout_contains"), str) or not step["expect_stdout_contains"]:
            raise ValueError("each step must assert on real stdout")
    return data["steps"]


def execute(root: Path, step: dict, *, njs_launch: Path | None, timeout: int) -> dict:
    argv = step["argv"]
    python = argv[0] == "python"
    flags = 2 if python and argv[1] == "-S" else 1
    if len(argv) <= flags:
        raise ValueError("missing CLI entry script")
    started = time.monotonic()
    if python:
        command = [sys.executable, *argv[1:flags]]
        if argv[flags] == "-m":
            if len(argv) <= flags + 1 or flags != 2:
                raise ValueError("Python module demos require -S -m btklib.<module>")
            package, _, name = argv[flags + 1].partition(".")
            if package != "btklib" or not name.isidentifier():
                raise ValueError("expected a direct btklib module")
            source(root, "btklib/__init__.py", (".py",))
            target = source(root, f"btklib/{name}.py", (".py",))
            command.extend(["-E", *argv[flags:]])
        else:
            target = source(root, argv[flags], (".py",))
            command.extend([str(target), *argv[flags + 1:]])
    else:
        target = source(root, argv[flags], (".js", ".mjs", ".cjs"))
        if njs_launch is None:
            raise ValueError("Node demos require the existing parent njs_launch.py (--njs-launch)")
        launcher = njs_launch.resolve()
        if launcher.is_symlink() or not launcher.is_file() or launcher.name != "njs_launch.py":
            raise ValueError("expected a regular parent njs_launch.py")
        spec = importlib.util.spec_from_file_location("_btk_njs_launch", launcher)
        if spec is None or spec.loader is None:
            raise ValueError("cannot load parent njs_launch.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # Delegate Node 26+ discovery/validation to the canonical parent launcher.
        # Execute in the caller checkout so relative file access matches Python CLI runs.
        command = module.node_command(str(target), *argv[flags + 1:])
    result = subprocess.run(command, cwd=root, input=b"", stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, check=False, shell=False)
    stdout, stderr = result.stdout, result.stderr
    if len(stdout) + len(stderr) > LIMIT:
        raise ValueError("CLI output exceeds 128 KiB; use a smaller demonstration")
    decoded = stdout.decode("utf-8", errors="replace")
    return {"label": step["label"], "argv": argv, "exit_code": result.returncode,
            "stdout": decoded, "stderr": stderr.decode("utf-8", errors="replace"),
            "seconds": round(time.monotonic() - started, 3),
            "entry_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "passed": result.returncode == 0 and step["expect_stdout_contains"] in decoded}


def render(records: list[dict], site: Path) -> list[dict]:
    # Use PSWB's actual page renderer, not a parallel HTML/CSS terminal implementation.
    import pysaiyanweboo as pswb
    shots = []
    for index, record in enumerate(records, 1):
        command = " ".join(shlex.quote(arg) for arg in record["argv"])
        output = "$ " + command + "\n" + record["stdout"]
        if record["stderr"]:
            output += "\n[stderr]\n" + record["stderr"]
        output += "\n[exit " + str(record["exit_code"]) + "]"
        document = pswb.page_document({
            "schema": pswb.PAGE_SCHEMA, "title": record["label"], "theme": "terminal",
            "blocks": [{"type": "text", "text": "実際のCLI実行結果 · " + record["label"]},
                       {"type": "output", "text": output}],
        })
        name = f"step-{index:02d}.html"
        (site / name).write_text(document, encoding="utf-8")
        shots.append({"label": record["label"], "url": "/" + name, "viewport": "1280x800",
                      "hold": 1300, "steps": []})
    return shots


def capture(root: Path, plan: Path, out: Path, *, njs_launch: Path | None = None,
            timeout: int = 20, prepare_only: bool = False) -> bool:
    steps = load_plan(plan)
    root = root.resolve()
    if not root.is_dir() or out.is_symlink():
        raise ValueError("invalid repository or output")
    records = [execute(root, step, njs_launch=njs_launch, timeout=timeout) for step in steps]
    out.parent.mkdir(parents=True, exist_ok=True)
    receipt = out.with_name(out.stem + "-cli.json")
    receipt.write_text(json.dumps({"schema": SCHEMA, "steps": records}, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="btk-guide-cli-") as temp:
        site = Path(temp)
        shots = render(records, site)
        if prepare_only:
            return all(r["passed"] for r in records)
        from btklib import evidence_gif
        # The genuine BTK recorder drives Chromium and PSWB's GIF encoder.
        args = [str(out), "--serve", str(site), "--force", "--width", "720", "--height", "480",
                "--max-frames", "100", "--last-hold", "1400"]
        for shot in shots:
            args += ["--shot", f"{shot['label']}|{shot['url']}|{shot['viewport']}"]
        status = evidence_gif.main(args)
        return all(r["passed"] for r in records) and status == 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--njs-launch", type=Path, help="existing parent njs_launch.py for Node CLI steps")
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--prepare-only", action="store_true", help="validate genuine commands without Chromium")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 60:
        parser.error("--timeout must be 1-60 seconds")
    try:
        return 0 if capture(args.root, args.plan, args.out, njs_launch=args.njs_launch,
                            timeout=args.timeout, prepare_only=args.prepare_only) else 1
    except (OSError, ValueError, subprocess.TimeoutExpired, subprocess.SubprocessError) as error:
        print(f"guide CLI capture: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
