"""Locate locked specialist sources in a checkout or an installed wheel."""

import runpy, sys
from importlib.metadata import distribution, PackageNotFoundError
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def source_path(checkout_path, installed_path):
    """Resolve a declared source through checkout, target install or wheel RECORD."""
    data_path = f"share/browsertestkit/{installed_path}"
    places = [_ROOT / "vendor" / checkout_path, _ROOT / data_path]
    try:
        installed = distribution("browsertestkit")
    except PackageNotFoundError:
        pass
    else:
        places += [Path(installed.locate_file(entry)) for entry in installed.files or ()
                   if entry.as_posix().endswith(data_path)]
    path = next((place for place in places if place.is_file()), None)
    if path is None:
        raise FileNotFoundError(f"locked {checkout_path} is missing")
    return path


_source = source_path("cli_args.py", "cli_args/cli_args.py")
_load = getattr(sys.modules.get("browser_test_kit_cli_args"), "load_vendored", None) or runpy.run_path(str(_source))["load_vendored"]
cli_args = _load("browser_test_kit_cli_args", _source)  # cli_args loads and source-checks itself (its README bootstrap)
