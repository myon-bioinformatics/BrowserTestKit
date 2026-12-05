"""Select browser engines for the browser lanes with BTK_BROWSER_ENGINES (default: all engines); expose the vendored test helpers."""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

OPTIONAL_ENGINES = ("firefox", "webkit")

# Shared Node discovery from the checkout's vendor directory.
_spec = importlib.util.spec_from_file_location(
    "fleet_check", Path(__file__).resolve().parents[2] / "vendor/fleet_check.py"
)
sys.modules["fleet_check"] = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sys.modules["fleet_check"])


def _selected_engines() -> set[str]:
    raw = os.environ.get("BTK_BROWSER_ENGINES", "chromium,firefox,webkit")
    return {name.strip() for name in raw.split(",") if name.strip()}


def pytest_collection_modifyitems(config, items):
    selected = _selected_engines()
    kept, dropped = [], []
    for item in items:
        params = getattr(getattr(item, "callspec", None), "params", {})
        engine = params.get("browser_name", params.get("browser"))
        if engine in OPTIONAL_ENGINES and engine not in selected:
            dropped.append(item)
        else:
            kept.append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = kept
