#!/usr/bin/env python3
"""Record real repository CLI runs as a PSWB guide terminal GIF.

Execution is CPython or Node 26+ through the locked cli_args (no shell, no fake terminal).
PSWB renders the captured stdout/stderr; BrowserTestKit evidence_gif records it.
The resulting page is a recording, not an interactive OS shell or Pyodide session.
"""
from __future__ import annotations

import argparse, hashlib, json, shlex, subprocess, sys, tempfile, time
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btklib.vendor_sources import cli_args
from btklib.json_structure import parse_json_or_toon  # 📜 Ironmate's reader: a plan is TOON (docs/guide-cli-demo.toon) or JSON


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
    data = parse_json_or_toon(file.read_text(encoding="utf-8"))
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


def execute(root: Path, step: dict, *, timeout: int) -> dict:
    argv = step["argv"]
    python = argv[0] == "python"
    flags = 2 if python and argv[1] == "-S" else 1
    if len(argv) <= flags:
        raise ValueError("missing CLI entry script")
    started = time.monotonic()
    if python:
        command = cli_args.Command((sys.executable, *argv[1:flags]))
        if argv[flags] == "-m":
            if len(argv) <= flags + 1 or flags != 2:
                raise ValueError("Python module demos require -S -m btklib.<module>")
            package, _, name = argv[flags + 1].partition(".")
            if package != "btklib" or not name.isidentifier():
                raise ValueError("expected a direct btklib module")
            source(root, "btklib/__init__.py", (".py",))
            target = source(root, f"btklib/{name}.py", (".py",))
            command = command.positional("-E", *argv[flags:])
        else:
            target = source(root, argv[flags], (".py",))
            command = command.positional(target, *argv[flags + 1:])
    else:
        target = source(root, argv[flags], (".js", ".mjs", ".cjs"))
        command = cli_args.node_command(target, *argv[flags + 1:])
    result = cli_args.run_command(command, cwd=root, stdin=b"", timeout=timeout, max_output_bytes=LIMIT)
    if result.timed_out:
        raise subprocess.TimeoutExpired(result.argv, timeout, output=result.stdout, stderr=result.stderr)
    if result.output_limited:
        raise ValueError("CLI output exceeds 128 KiB; use a smaller demonstration")
    return {"label": step["label"], "argv": argv, "exit_code": result.returncode,
            "stdout": result.stdout, "stderr": result.stderr,
            "seconds": round(time.monotonic() - started, 3),
            "entry_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "passed": result.returncode == 0 and step["expect_stdout_contains"] in result.stdout}


def render(records: list[dict], site: Path) -> list[dict]:
    # Use PSWB's actual page renderer, not a parallel HTML/CSS terminal implementation.
    from pswlib.page import PAGE_SCHEMA, page_document
    shots = []
    for index, record in enumerate(records, 1):
        command = " ".join(shlex.quote(arg) for arg in record["argv"])
        output = "$ " + command + "\n" + record["stdout"]
        if record["stderr"]:
            output += "\n[stderr]\n" + record["stderr"]
        output += "\n[exit " + str(record["exit_code"]) + "]"
        document = page_document({
            "schema": PAGE_SCHEMA, "title": record["label"], "theme": "terminal",
            "blocks": [{"type": "text", "text": "実際のCLI実行結果 · " + record["label"]},
                       {"type": "output", "text": output}],
        })
        name = f"step-{index:02d}.html"
        (site / name).write_text(document, encoding="utf-8")
        shots.append({"label": record["label"], "url": "/" + name, "viewport": "1280x800",
                      "hold": 1300, "steps": []})
    return shots


def capture(root: Path, plan: Path, out: Path, *, timeout: int = 20, prepare_only: bool = False) -> bool:
    steps = load_plan(plan)
    root = root.resolve()
    if not root.is_dir() or out.is_symlink():
        raise ValueError("invalid repository or output")
    records = [execute(root, step, timeout=timeout) for step in steps]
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
    parser.add_argument("--timeout", type=int, default=20, help="seconds per step, 1-60 (default 20)")
    parser.add_argument("--prepare-only", action="store_true", help="validate genuine commands without Chromium")
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 60:
        parser.error("--timeout must be 1-60 seconds")
    try:
        return 0 if capture(args.root, args.plan, args.out,
                            timeout=args.timeout, prepare_only=args.prepare_only) else 1
    except (OSError, ValueError, subprocess.TimeoutExpired, subprocess.SubprocessError) as error:
        print(f"guide CLI capture: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
