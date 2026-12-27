"""Run another repository's Playwright Test with a browser already on disk."""
from __future__ import annotations

import argparse, contextlib, json, re, subprocess, sys, tempfile
from pathlib import Path

from btk import find_browser

__all__ = ["PW_TEST_BRIDGE", "pw_test_cli"]


PW_TEST_BRIDGE = """'use strict';
// Written by btklib.pw_test: the repository's own config, unchanged except for the browser and absolute paths.
const path = require('node:path');
const o = %s;
const base = require(o.config);
const cfg = base.default || base;
const dir = path.dirname(o.config);
const use = (u) => {
  const next = { ...u, launchOptions: { ...((u && u.launchOptions) || {}) } };
  if (o.browser && (next.browserName || 'chromium') === 'chromium') {
    next.launchOptions.executablePath = o.browser;
    delete next.channel;  // a path replaces the Chromium channel build only
  }
  return next;
};
const paths = (config) => Object.fromEntries(['testDir', 'outputDir', 'snapshotDir']
  .filter(key => config[key] !== undefined).map(key => [key, path.resolve(dir, config[key])]));
const cwd = (s) => ({ ...s, cwd: path.resolve(dir, s.cwd || '.') });
module.exports = {
  ...cfg,
  ...(cfg.webServer ? { webServer: Array.isArray(cfg.webServer) ? cfg.webServer.map(cwd) : cwd(cfg.webServer) } : {}),
  testDir: path.resolve(dir, cfg.testDir || '.'),
  outputDir: path.resolve(dir, cfg.outputDir || 'test-results'),
  ...paths(cfg),
  // Do not let a global Chromium executable leak into a Firefox/WebKit project.
  use: cfg.projects ? (cfg.use || {}) : use(cfg.use || {}),
  ...(cfg.projects ? { projects: cfg.projects.map((p) => ({ ...p, ...paths(p), use: use({
    ...(cfg.use || {}), ...(p.use || {}),
    launchOptions: { ...((cfg.use || {}).launchOptions || {}), ...((p.use || {}).launchOptions || {}) },
  }) })) } : {}),
};
"""


def pw_test_cli(argv: list[str] | None = None) -> int:
    """Run a repository's Playwright Test (Node) and print a short JSON receipt (``btk-pw-test/1``).

    When Playwright's own Chromium is not installed, the run uses one already on disk (``find_browser``: another
    revision, then an installed Chrome / Chromium / Edge) instead of failing, so a nano environment needs no
    ``playwright install``. The repository's config is used as it is, through a bridge file written for the run.
    Exit code: the test run's own, 124 on timeout, 127 when node could not start, 2 for a usage error."""
    import subprocess
    parser = argparse.ArgumentParser(prog="python -m btklib.pw_test", description=pw_test_cli.__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--root", default=".", help="the repository to test (holds node_modules/@playwright/test)")
    parser.add_argument("--config", default="playwright.config.js", help="its Playwright config, relative to --root")
    parser.add_argument("--browser", help="launch this executable instead of looking for one")
    parser.add_argument("--timeout", type=float, default=900, help="seconds before the run is stopped")
    parser.add_argument("--limit", type=int, default=20, help="receipt lines to keep; 0 keeps all")
    parser.add_argument("--match", default=r"passed|failed|skipped|flaky|^\s+\d+\) |Error:", help="regex of output lines worth keeping")
    parser.add_argument("--node", default="node")
    parser.add_argument("--dry-run", action="store_true", help="print the command and the browser, run nothing")
    parser.add_argument("specs", nargs="*", help="spec files or filters passed to playwright test")
    args = parser.parse_args(argv)
    if args.timeout <= 0 or args.limit < 0:
        parser.error("timeout must be positive and limit nonnegative")
    root = Path(args.root).resolve()
    config, cli = root / args.config, root / "node_modules/@playwright/test/cli.js"
    if not config.is_file():
        parser.error(f"missing {config}")
    if args.browser:
        if not Path(args.browser).is_file():
            parser.error(f"browser not found: {args.browser}")
        browser = {"source": "explicit", "path": str(Path(args.browser).resolve())}
    else:
        expected = None                                               # where this Playwright would look for its own build
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            asked = subprocess.run([args.node, "-e", "process.stdout.write(require('@playwright/test').chromium.executablePath())"],
                                   cwd=root, capture_output=True, text=True, timeout=30)
            expected = asked.stdout.strip() if asked.returncode == 0 and asked.stdout.strip() else None
        browser = find_browser("chromium", expected)
    with tempfile.TemporaryDirectory(prefix="btk-pw-test-") as directory:
        bridge = Path(directory) / "playwright.bridge.config.cjs"
        bridge.write_text(PW_TEST_BRIDGE % json.dumps({"config": str(config), "browser": browser["path"]}), encoding="utf-8")
        command = [args.node, str(cli), "test", "-c", str(bridge), *args.specs, "--reporter=line"]
        if args.dry_run:
            print(json.dumps({"schema": "btk-pw-test/1", "command": command, "browser": browser, "cwd": str(root)}, ensure_ascii=False))
            return 0
        receipt = {"schema": "btk-pw-test/1", "exit_code": None, "timed_out": False, "browser": browser, "lines": []}
        try:
            done = subprocess.run(command, cwd=root, capture_output=True, text=True, errors="replace", timeout=args.timeout)
            lines = [line for line in (done.stdout + "\n" + done.stderr).splitlines() if re.search(args.match, line)]
            receipt.update(exit_code=done.returncode if done.returncode >= 0 else 128 - done.returncode,
                           lines=lines[:args.limit] if args.limit else lines)
        except subprocess.TimeoutExpired:
            receipt.update(exit_code=124, timed_out=True)
        except OSError as exc:
            receipt.update(exit_code=127, error=str(exc))
    print(json.dumps(receipt, ensure_ascii=False))
    return receipt["exit_code"]


def main(argv=None) -> int:
    return pw_test_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
