"""Paired, fresh-process measurement of matched CDP checks (stdlib only).

Providers are explicit trusted checkout paths, not downloaded at runtime.
NagoyAction's joules are a CI model, not a hardware energy reading.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from threading import Event, Thread
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("console", "net", "layout", "a11y", "eval")
EXPRESSION = "document.querySelector('#go').textContent"
VIEWPORT = (390, 844)
BUDGET_MS = 200
FIXTURE = """<!doctype html><meta charset="utf-8">
<style>html,body{margin:0}button{width:900px}</style>
<button id="go">Go</button><img src="missing.png" alt="">
<script>console.log("ready");console.error("expected")</script>"""


def load_provider(name, path):
    spec = importlib.util.spec_from_file_location(name, path.resolve())
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def sample_tree(yourself, stop, samples, missing):
    """Sample visible descendant RSS (shared pages counted; not PSS)."""
    root = os.getpid()
    while not stop.is_set():
        snapshot = yourself.process_rss_snapshot()
        rows = snapshot["rows"]
        if snapshot["complete"] and any(row["pid"] == root for row in rows):
            children = {}
            for row in rows:
                children.setdefault(row["ppid"], []).append(row)
            pending = [root]
            seen = {root}
            total = next(row["resident_rss_bytes"] for row in rows if row["pid"] == root)
            while pending:
                for row in children.get(pending.pop(), ()):
                    if row["pid"] not in seen:
                        seen.add(row["pid"])
                        pending.append(row["pid"])
                        total += row["resident_rss_bytes"]
            samples.append(total)
        else:
            missing.append(snapshot.get("reason") or "root_missing")
        stop.wait(0.05)


def worker(mode, target, executable, no_sandbox):
    sys.path.insert(0, str(ROOT))
    import btk
    yourself = load_provider("yourself", ROOT / "vendor/yourself.py")
    opts = dict(viewport=VIEWPORT, budget_ms=BUDGET_MS, executable=executable,
                no_sandbox=no_sandbox, role="button")
    before = [yourself.process_usage(scope=scope) for scope in ("self", "waited_children")]
    stop = Event()
    rss_samples, rss_missing = [], []
    sampler = Thread(target=sample_tree, args=(yourself, stop, rss_samples, rss_missing), daemon=True)
    started = time.perf_counter()
    sampler.start()
    try:
        with patch.object(btk.subprocess, "Popen", wraps=btk.subprocess.Popen) as launches:
            if mode == "shared":
                results = btk.chrome_inspect(str(target), checks=CHECKS, expression=EXPRESSION, **opts)
            else:
                results = {}
                for name in CHECKS:
                    results.update(btk.chrome_inspect(str(target), checks=(name,),
                                   expression=EXPRESSION if name == "eval" else None, **opts))
            count = sum(any(str(arg).startswith("--user-data-dir=") for arg in call.args[0])
                        for call in launches.call_args_list)
    finally:
        stop.set()
        sampler.join()
    wall = time.perf_counter() - started
    after = [yourself.process_usage(scope=scope) for scope in ("self", "waited_children")]
    counters = [(a["cpu"]["cpu_seconds"], b["cpu"]["cpu_seconds"]) for a, b in zip(before, after)]
    cpu = sum(b - a for a, b in counters) if all(a is not None and b is not None and b >= a
                                                 for a, b in counters) else None
    return {"mode": mode, "launches": count, "wall_seconds": wall, "cpu_seconds": cpu,
            "worker_peak_rss_bytes": after[0]["peak_rss"]["peak_rss_bytes"],
            "waited_children_peak_rss_bytes": after[1]["peak_rss"]["peak_rss_bytes"],
            "sampled_tree_peak_rss_bytes": max(rss_samples, default=None),
            "rss_samples": len(rss_samples), "rss_missing": rss_missing,
            "usage_before": before, "usage_after": after, "observations": results}


def fixture_valid(observation):
    return (observation["eval"]["value"] == "Go"
            and observation["layout"]["horizontal_overflow"] is True
            and observation["layout"]["content_size"]["width"] >= 900
            and observation["layout"]["nodes"] > 0
            and observation["layout"]["js_heap_used_bytes"] > 0
            and observation["a11y"]["nodes"] == [{"role": "button", "name": "Go"}]
            and any(m["text"] == "ready" for m in observation["console"]["messages"])
            and any(m["text"] == "expected" for m in observation["console"]["errors"])
            and any(r["failed"] and r["url"].endswith("/missing.png")
                    for r in observation["net"]["requests"]))


def stable_projection(observation):
    return {kind: {k: v for k, v in row.items()
                   if kind != "layout" or k not in ("nodes", "js_heap_used_bytes")}
            for kind, row in observation.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nagoyaction", type=Path, help="trusted NagoyAction nagoyaction.py")
    parser.add_argument("--sakanalytics", type=Path, help="trusted SakAnalytics sakalib/metrics.py")
    parser.add_argument("--runner-label", help="explicit CI model label; omit for unestimated joules")
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--no-sandbox", action="store_true")
    parser.add_argument("--worker", choices=("independent", "shared"))
    parser.add_argument("--target", type=Path)
    args = parser.parse_args(argv)
    if args.worker:
        print(json.dumps(worker(args.worker, args.target, args.executable, args.no_sandbox)))
        return 0
    if args.pairs < 1 or args.nagoyaction is None or args.sakanalytics is None:
        parser.error("positive --pairs and both provider paths are required")
    na = load_provider("nagoyaction", args.nagoyaction)
    sa = load_provider("saka_metrics", args.sakanalytics)
    sys.path.insert(0, str(ROOT))
    import btk
    executable = Path(btk._resolve_chromium(args.executable)["path"]).resolve()
    version = subprocess.check_output([str(executable), "--version"], text=True, timeout=10).strip()
    fields = ("launches", "wall_seconds", "cpu_seconds", "worker_peak_rss_bytes",
              "waited_children_peak_rss_bytes", "sampled_tree_peak_rss_bytes", "estimated_joules")
    pairs = []
    with tempfile.TemporaryDirectory(prefix="btk-paired-cdp-") as directory:
        target = Path(directory) / "page.html"
        target.write_text(FIXTURE, encoding="utf-8")
        for i in range(args.pairs):
            modes = ("independent", "shared") if i % 2 == 0 else ("shared", "independent")
            row = {"sample_id": str(i + 1), "execution_order": modes}
            for mode in modes:
                cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", mode, "--target", str(target)]
                cmd += ["--executable", str(executable)]
                if args.no_sandbox:
                    cmd += ["--no-sandbox"]
                try:
                    completed = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
                    if completed.returncode:
                        row[mode] = {"failure": completed.stderr, "returncode": completed.returncode}
                        continue
                    arm = json.loads(completed.stdout)
                except subprocess.TimeoutExpired:
                    row[mode] = {"failure": "worker timeout"}
                    continue
                arm["energy"] = (na.ci_energy_estimate(args.runner_label, cpu_seconds=arm["cpu_seconds"])
                                 if args.runner_label and arm["cpu_seconds"] is not None else None)
                arm["estimated_joules"] = arm["energy"]["estimated_joules"] if arm["energy"] else None
                row[mode] = arm
            baseline, candidate = row["independent"], row["shared"]
            if "failure" in baseline or "failure" in candidate:
                row.update(equivalent=None, nodes_equal=None, valid_launches=None, valid_fixture=False)
            else:
                row["valid_fixture"] = all(fixture_valid(arm["observations"]) for arm in (baseline, candidate))
                row["equivalent"] = stable_projection(baseline["observations"]) == stable_projection(candidate["observations"])
                row["nodes_equal"] = baseline["observations"]["layout"]["nodes"] == candidate["observations"]["layout"]["nodes"]
                row["valid_launches"] = baseline["launches"] == 5 and candidate["launches"] == 1
            pairs.append(row)
    def samples(field):
        return [(row["sample_id"], row["independent"][field], row["shared"][field])
                if row["valid_fixture"] and row["equivalent"] and row["valid_launches"] else (row["sample_id"], None, None)
                for row in pairs]
    providers = {name: {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                 for name, path in (("yourself", ROOT / "vendor/yourself.py"),
                                    ("nagoyaction", args.nagoyaction), ("sakanalytics", args.sakanalytics),
                                    ("btk", ROOT / "btk.py"))}
    print(json.dumps({"schema": "btk-cdp-paired/1", "providers": providers,
        "conditions": {"viewport": VIEWPORT, "budget_ms": BUDGET_MS, "fixture_sha256": hashlib.sha256(FIXTURE.encode()).hexdigest(),
                       "python": sys.version, "platform": sys.platform, "runner_label_model": args.runner_label,
                       "executable": str(executable), "browser_version": version,
                       "no_sandbox": args.no_sandbox, "cpu_scope": "worker + OS-accounted waited descendants; includes sampling overhead",
                       "rss_scope": "fresh worker lifetime peaks; sampled tree RSS includes shared pages, complete samples only, 50 ms interval"},
        "pairs": pairs, "summaries": {field: sa.paired_sample_summary(samples(field)) for field in fields}},
        ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if all(row["valid_fixture"] and row["equivalent"] and row["valid_launches"] for row in pairs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
