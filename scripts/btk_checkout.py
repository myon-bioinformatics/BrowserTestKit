"""Load the checkout's locked CLI helper for CI and tests, not for the runtime."""

import runpy, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_source = ROOT / "vendor" / "cli_args.py"
_load = getattr(sys.modules.get("browser_test_kit_cli_args"), "load_vendored", None) or runpy.run_path(str(_source))["load_vendored"]
cli_args = _load("browser_test_kit_cli_args", _source)  # vendored cli_args loads and source-checks itself (its README bootstrap)
