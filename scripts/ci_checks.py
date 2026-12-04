#!/usr/bin/env python3
"""Declarative CI helpers for BrowserTestKit workflows.

Each subcommand encapsulates one multi-step workflow operation so GitHub Actions
steps stay single-command and free of inline shell/Python scripts.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]

_cli_spec = importlib.util.spec_from_file_location("btk_ci_cli_args", ROOT / "vendor" / "cli_args.py")
_cli_args = importlib.util.module_from_spec(_cli_spec)
sys.modules[_cli_spec.name] = _cli_args
_cli_spec.loader.exec_module(_cli_args)


def prepare_nano_node() -> None:
    """Prepare and install the fixed 30-package Node browser environment."""
    started = time.perf_counter()
    checkout = Path(os.environ["GITHUB_WORKSPACE"]).resolve()
    target = checkout / "node_modules"
    if target.exists() or target.is_symlink():
        raise RuntimeError("refusing to replace existing checkout node_modules")
    revision = os.environ["NANO_PARENT_REV"]
    digest = os.environ["NANO_HELPER_SHA256"]
    if not re.fullmatch("[0-9a-f]{40}", revision) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("expected fixed parent commit and helper SHA-256")
    work = Path(tempfile.mkdtemp(prefix="btk-node-deps-", dir=os.environ["RUNNER_TEMP"])).resolve()
    url = f"https://raw.githubusercontent.com/myon-bioinformatics/myon-bioinformatics/{revision}/tools/nano_node.py"
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("parent helper download differs from its fixed hash")
    tool = work / "nano_node.py"
    tool.write_bytes(data)
    spec = importlib.util.spec_from_file_location("nano_node", tool)
    nano = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nano)
    feature = nano.select_btk_node26_profile(checkout)
    source_commit, source_blobs, selected, expected_paths = nano.BTK_NODE26_PROFILES[feature]
    prepared = nano.prepare(checkout, work / "prepared", feature=feature, dependencies_only=True)
    project = prepared / "browser-test-kit"
    receipt = json.loads((prepared / "receipt.json").read_bytes())
    if (
        receipt.get("feature") != feature
        or receipt.get("source_commit") != source_commit
        or receipt.get("source_git_blobs") != source_blobs
        or receipt.get("dependencies_only") is not True
        or receipt.get("application_source_staged") is not False
        or receipt["candidate_locked_package_records"] != 30
        or set(receipt["source_git_blobs"]) != {"package.json", "package-lock.json"}
        or {p.name for p in project.iterdir()} != {"package.json", "package-lock.json"}
    ):
        raise ValueError("expected dependency-only preparation with no copied application/tests")
    snapshot = nano.read_snapshot(checkout, blobs=source_blobs)
    original = json.loads(snapshot["package-lock.json"])
    manifest = json.loads(snapshot["package.json"])
    manifest["devDependencies"] = selected
    if json.loads((project / "package.json").read_bytes()) != manifest:
        raise ValueError("unexpected projected manifest")
    nano.validate_projection(
        original,
        json.loads((project / "package-lock.json").read_bytes()),
        feature=feature,
    )
    preparation_seconds = time.perf_counter() - started
    for name in ("home", "config", "tmp", "cache"):
        (work / name).mkdir()
    for name in ("user.npmrc", "global.npmrc"):
        (work / name).write_text("", encoding="utf-8")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(work / "home"),
        "XDG_CONFIG_HOME": str(work / "config"),
        "TMPDIR": str(work / "tmp"),
        "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
    }
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("existing npm executable is required")
    options = [
        "--userconfig", str(work / "user.npmrc"),
        "--globalconfig", str(work / "global.npmrc"),
        "--cache", str(work / "cache"),
    ]
    install_started = time.perf_counter()
    subprocess.run(
        [
            npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund",
            "--no-update-notifier", "--registry", "https://registry.npmjs.org/",
            "--fetch-retries=0", "--fetch-timeout=30000", *options,
        ],
        cwd=project,
        env=env,
        check=True,
        timeout=300,
    )
    install_seconds = time.perf_counter() - install_started
    for name, field in [("package.json", "projected_manifest_sha256"), ("package-lock.json", "projected_lock_sha256")]:
        if hashlib.sha256((project / name).read_bytes()).hexdigest() != receipt[field]:
            raise ValueError("npm changed a prepared input")
    listed = subprocess.run(
        [npm, "ls", "--all", "--parseable", "--offline", *options],
        cwd=project,
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    installed = {Path(line).resolve() for line in listed.stdout.splitlines() if line.strip()} - {project.resolve()}
    expected = {(project / path).resolve() for path in expected_paths}
    if installed != expected or len(installed) != 30:
        raise ValueError("installed paths differ from the reviewed 30-record closure")
    lock = json.loads((project / "package-lock.json").read_bytes())
    for path in expected_paths:
        if json.loads((project / path / "package.json").read_bytes())["version"] != lock["packages"][path]["version"]:
            raise ValueError("installed package version differs from the lock")
    apparent_bytes = sum(
        p.stat().st_size for p in (project / "node_modules").rglob("*")
        if p.is_file() and not p.is_symlink()
    )
    if nano.read_snapshot(checkout, blobs=source_blobs) != snapshot:
        raise ValueError("checkout package inputs changed during setup")
    target.symlink_to(project / "node_modules", target_is_directory=True)
    print(json.dumps({
        "schema": "nano-ci-setup/1",
        "feature": feature,
        "dependency_only": True,
        "live_checkout_tests": True,
        "installed_package_paths": len(installed),
        "node_modules_apparent_regular_bytes": apparent_bytes,
        "preparation_seconds": preparation_seconds,
        "npm_ci_seconds": install_seconds,
        "setup_seconds": time.perf_counter() - started,
        "browser_bytes_included": False,
        "shared_runtime_bytes_included": False,
    }, sort_keys=True))


def _cmd_prepare_nano_node(_args: argparse.Namespace) -> int:
    prepare_nano_node()
    return 0


def _deb_digest(archives: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(archives.glob("*.deb")):
        h.update(p.name.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
    return h.hexdigest()


def _cmd_install_playwright_deps(args: argparse.Namespace) -> int:
    archives = Path(args.archives).resolve()
    (archives / "partial").mkdir(parents=True, exist_ok=True)
    before = _deb_digest(archives)
    apt_conf = f'Dir::Cache::Archives "{archives}/";\n'
    _cli_args.run_command(
        _cli_args.Command(["sudo", "tee", "/etc/apt/apt.conf.d/90-ci-archives"]),
        stdin=apt_conf, capture=True, check=True,
    )
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    _cli_args.run_command(
        _cli_args.Command(["sudo", "dpkg", "--configure", "-a"]),
        env=env, capture=False, check=True,
    )
    if args.runner == "node":
        _cli_args.run_command(
            _cli_args.Command(["npx", "playwright", "install-deps", *args.browsers]),
            capture=False, check=True,
        )
    else:
        _cli_args.run_command(
            _cli_args.Command([sys.executable, "-m", "playwright", "install-deps", *args.browsers]),
            capture=False, check=True,
        )
    _cli_args.run_command(_cli_args.Command(["sudo", "apt-get", "autoclean", "-qq"]), capture=False, check=True)
    _cli_args.run_command(
        _cli_args.Command(["sudo", "rm", "-rf", str(archives / "partial"), str(archives / "lock")]),
        capture=False, check=True,
    )
    _cli_args.run_command(
        _cli_args.Command(["sudo", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(archives)]),
        capture=False, check=True,
    )
    after = _deb_digest(archives)
    if after != before:
        out_path = os.environ.get("GITHUB_OUTPUT")
        if out_path:
            with Path(out_path).open("a", encoding="utf-8") as fh:
                fh.write("changed=true\n")
    return 0


def _cmd_ensure_headless_shell_deps(_args: argparse.Namespace) -> int:
    cache = Path.home() / ".cache" / "ms-playwright"
    matches = sorted(cache.rglob("chrome-headless-shell"))
    if not matches:
        raise RuntimeError(f"chrome-headless-shell not found under {cache}")
    shell_dir = matches[0].parent
    missing = False
    saw_mapping = False
    for item in sorted(shell_dir.iterdir()):
        if not item.is_file():
            continue
        res = _cli_args.run_command(_cli_args.Command(["ldd", str(item)]), check=False, capture=True)
        for line in res.stdout.splitlines():
            if "=>" in line:
                saw_mapping = True
            if "not found" in line:
                missing = True
    if not saw_mapping or missing:
        _cli_args.run_command(
            _cli_args.Command([sys.executable, "-m", "playwright", "install-deps", "--only-shell", "chromium"]),
            capture=False, check=True,
        )
    else:
        print("headless shell libraries are present; skipping apt")
    return 0


def _cmd_run_node_launch_tests(_args: argparse.Namespace) -> int:
    env = dict(os.environ)
    env["BTK_PYTHON"] = sys.executable
    env["BTK_REQUIRE_PLAYWRIGHT"] = "1"
    _cli_args.run_command(
        _cli_args.Command([
            "node", "--test",
            "tests/node-unit/page_inspect.test.mjs",
            "tests/node-unit/btk_playwright.test.mjs",
        ]),
        cwd=ROOT, env=env, capture=False, check=True,
    )
    return 0


def _cmd_verify_nonempty(args: argparse.Namespace) -> int:
    for raw in args.paths:
        path = Path(raw)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"expected non-empty file: {path}")
    return 0


def _cmd_recreate_vendor_staging(_args: argparse.Namespace) -> int:
    tool = ROOT / ".vendor-sync-tools" / "vendor_sync.py"
    manifest = ROOT / "vendor.lock.json"
    base = [sys.executable, "-S", str(tool)]
    _cli_args.run_command(
        _cli_args.Command([*base, "check", "--root", str(ROOT), "--manifest", "vendor.lock.json"]),
        cwd=ROOT, capture=False, check=True,
    )
    with tempfile.TemporaryDirectory(prefix=".locked-vendor-", dir=ROOT) as directory:
        staging = Path(directory)
        shutil.copyfile(manifest, staging / "vendor.lock.json")
        for mode in ("materialize", "check"):
            _cli_args.run_command(
                _cli_args.Command([*base, mode, "--root", str(staging), "--manifest", "vendor.lock.json"]),
                cwd=ROOT, capture=False, check=True,
            )
        for entry in json.loads(manifest.read_text(encoding="utf-8"))["files"]:
            relative = entry["destination"]
            dest = ROOT / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / relative, dest)
    _cli_args.run_command(
        _cli_args.Command([*base, "check", "--root", str(ROOT), "--manifest", "vendor.lock.json"]),
        cwd=ROOT, capture=False, check=True,
    )
    return 0


def _cmd_verify_base_metadata(_args: argparse.Namespace) -> int:
    meta = importlib.metadata.metadata("browser-test-kit-tools")
    assert meta["Requires-Python"] == ">=3.11", meta["Requires-Python"]
    assert meta.get_all("Requires-Dist", []) == [], meta.get_all("Requires-Dist", [])
    return 0


def _cmd_sync_pages_marks(_args: argparse.Namespace) -> int:
    _cli_args.run_command(
        _cli_args.Command([
            sys.executable, "-S", ".cacherecycle/cacherecycle.py", "sync",
            "camera-validation.png=BrowserTestKit.camera-validation.icon",
            "pipeline-hub.png=BrowserTestKit.pipeline-hub.icon",
            "--cache", "_site/marks",
        ]),
        cwd=ROOT, capture=False, check=True,
    )
    marker = ROOT / "_site" / "marks" / ".cacherecycle.json"
    if marker.exists():
        marker.unlink()
    return 0


def _cmd_install_linux_platform_deps(_args: argparse.Namespace) -> int:
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    _cli_args.run_command(
        _cli_args.Command(["sudo", "dpkg", "--configure", "-a"]),
        env=env, capture=False, check=True,
    )
    _cli_args.run_command(
        _cli_args.Command([sys.executable, "-m", "playwright", "install-deps", "chromium", "firefox", "webkit"]),
        capture=False, check=True,
    )
    return 0


def _append_step_summary(text: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as fh:
            fh.write(f"```text\n{text}```\n")


def _cmd_collect_platform_matrix(args: argparse.Namespace) -> int:
    status_file = ROOT / "platform-results" / ".collect-status"
    status_file.parent.mkdir(parents=True, exist_ok=True)
    mode = "headed" if (args.headed or args.mode == "headed") else args.mode
    status = int(status_file.read_text(encoding="utf-8")) if (mode == "headed" and status_file.is_file()) else 0
    probe = [sys.executable, "-m", "btklib.platform_probe"]
    if mode in ("headless", "all"):
        for browser in ("chromium", "firefox", "webkit"):
            for profile in ("desktop", "iphone", "pixel"):
                res = _cli_args.run_command(
                    _cli_args.Command([*probe, "collect", "--out", "platform-results", "--browser", browser, "--profile", profile]),
                    cwd=ROOT, check=False, capture=False,
                )
                if res.returncode != 0:
                    status = 1
        if mode == "headless":
            status_file.write_text(str(status), encoding="utf-8")
            return 0
    if mode in ("headed", "all"):
        is_linux = os.environ.get("RUNNER_OS") == "Linux"
        for browser in ("chromium", "firefox", "webkit"):
            cmd = [*probe, "collect", "--browser", browser, "--headed", "--out", "platform-results"]
            if is_linux:
                cmd = ["xvfb-run", "-a", *cmd]
            res = _cli_args.run_command(_cli_args.Command(cmd), cwd=ROOT, check=False, capture=False)
            if res.returncode != 0:
                status = 1
        for channel in ("chrome", "msedge"):
            res = _cli_args.run_command(
                _cli_args.Command([*probe, "collect", "--browser", "chromium", "--channel", channel, "--out", "platform-results"]),
                cwd=ROOT, check=False, capture=False,
            )
            if res.returncode != 0:
                print(f"::warning title=platform-matrix {args.os}::channel {channel} not measured")
    if status_file.is_file():
        status_file.unlink()
    summary_res = _cli_args.run_command(
        _cli_args.Command([sys.executable, "-S", "-m", "btklib.platform_probe", "summary", "platform-results"]),
        cwd=ROOT, check=False, capture=True,
    )
    summary_text = summary_res.stdout
    (ROOT / "summary.txt").write_text(summary_text, encoding="utf-8")
    _append_step_summary(summary_text)
    lines = summary_text.splitlines()
    pass_count = sum(1 for line in lines if line.startswith("pass"))
    fail_lines = [line for line in lines if line.startswith("fail")]
    print(f"::notice title=platform-matrix {args.os}::{pass_count} pass, {len(fail_lines)} fail")
    for line in fail_lines:
        print(f"::error title=platform-matrix {args.os}::{line}")
    return status


def _cmd_verify_offline_recovery(args: argparse.Namespace) -> int:
    report = Path(args.report)
    _cli_args.run_command(
        _cli_args.Command([
            sys.executable, "-m", "pytest", "-q",
            "tests/python/test_page_inspect_scenarios.py::test_offline_is_observed_and_restored_in_each_engine[chromium]",
            f"--junitxml={report}",
        ]),
        cwd=ROOT, capture=False, check=True,
    )
    cases = ET.parse(report).findall(".//testcase")
    if len(cases) != 1 or any(cases[0].find(tag) is not None for tag in ("skipped", "failure", "error")):
        raise RuntimeError("expected one passing offline/recovery test")
    return 0


def _cmd_render_platform_matrix(_args: argparse.Namespace) -> int:
    out_dir = ROOT / "platform-matrix"
    out_dir.mkdir(parents=True, exist_ok=True)
    _cli_args.run_command(
        _cli_args.Command([sys.executable, "-S", "-m", "btklib.platform_probe", "merge", "platform-results", "--out", "platform-matrix/dataset.json"]),
        cwd=ROOT, capture=False, check=True,
    )
    _cli_args.run_command(
        _cli_args.Command([sys.executable, "-m", "btklib.platform_probe", "render", "platform-matrix/dataset.json", "--out", "platform-matrix/index.html"]),
        cwd=ROOT, capture=False, check=True,
    )
    summary_res = _cli_args.run_command(
        _cli_args.Command([sys.executable, "-S", "-m", "btklib.platform_probe", "summary", "platform-matrix/dataset.json"]),
        cwd=ROOT, check=False, capture=True,
    )
    (out_dir / "summary.txt").write_text(summary_res.stdout, encoding="utf-8")
    _append_step_summary(summary_res.stdout)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Declarative CI helpers for BrowserTestKit.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare-nano-node", help="Install the fixed 30-package Node browser environment.")
    p.set_defaults(func=_cmd_prepare_nano_node)

    p = sub.add_parser("install-playwright-deps", help="Install Playwright system libraries with apt archive caching.")
    p.add_argument("--runner", choices=("node", "python"), required=True)
    p.add_argument("--archives", required=True)
    p.add_argument("--browsers", nargs="+", required=True)
    p.set_defaults(func=_cmd_install_playwright_deps)

    p = sub.add_parser("ensure-headless-shell-deps", help="Install headless shell apt deps only if ldd reports missing libs.")
    p.set_defaults(func=_cmd_ensure_headless_shell_deps)

    p = sub.add_parser("run-node-launch-tests", help="Run Node launch tests with BTK_PYTHON bound to current Python.")
    p.set_defaults(func=_cmd_run_node_launch_tests)

    p = sub.add_parser("verify-nonempty", help="Assert that every given output file exists and is non-empty.")
    p.add_argument("paths", nargs="+")
    p.set_defaults(func=_cmd_verify_nonempty)

    p = sub.add_parser("recreate-vendor-staging", help="Recreate locked vendor files in a staging dir and replace atomically.")
    p.set_defaults(func=_cmd_recreate_vendor_staging)

    p = sub.add_parser("verify-base-metadata", help="Verify browser-test-kit-tools has no runtime dependencies.")
    p.set_defaults(func=_cmd_verify_base_metadata)

    p = sub.add_parser("sync-pages-marks", help="Sync CaChereCyCle marks into _site/marks for GitHub Pages.")
    p.set_defaults(func=_cmd_sync_pages_marks)

    p = sub.add_parser("install-linux-platform-deps", help="Install Linux Playwright system libraries for platform-matrix.")
    p.set_defaults(func=_cmd_install_linux_platform_deps)

    p = sub.add_parser("collect-platform-matrix", help="Collect platform-matrix probes across browsers, profiles, and modes.")
    p.add_argument("--os", required=True)
    p.add_argument("--mode", choices=("headless", "headed", "all"), default="all")
    p.add_argument("--browser", help="Browser marker for workflow plan inspection.")
    p.add_argument("--headed", action="store_true", help="Collect headed probes.")
    p.set_defaults(func=_cmd_collect_platform_matrix)

    p = sub.add_parser("verify-offline-recovery", help="Run and verify the Chromium offline/recovery JUnit report.")
    p.add_argument("--report", default="platform-results/offline-recovery.xml")
    p.set_defaults(func=_cmd_verify_offline_recovery)

    p = sub.add_parser("render-platform-matrix", help="Merge, render, and summarize platform-matrix outputs.")
    p.set_defaults(func=_cmd_render_platform_matrix)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
