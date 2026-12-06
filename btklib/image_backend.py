"""Resolve and load the one locked pillow_min backend for BrowserTestKit.

Source checkouts and installed wheels use the same loader; never import PIL
or an arbitrary pillow_min module from sys.path.
"""
from functools import cache
import importlib.util
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_DATA = "share/browser-test-kit/pillow_min/pillow_min.py"
_CHECKOUT = _ROOT / "vendor/pillow_min/pillow_min.py"


@cache
def _backend_path():
    if _CHECKOUT.is_file():
        return _CHECKOUT
    # Wheel RECORD locates data for normal, virtualenv and --prefix installs.
    try:
        installed = distribution("browser-test-kit-tools")
    except PackageNotFoundError:
        return _CHECKOUT
    for entry in installed.files or ():
        if entry.as_posix().endswith(_DATA):
            candidate = Path(installed.locate_file(entry))
            if candidate.is_file():
                return candidate
    # pip --target relocates the data directory next to the package.
    target = _ROOT / _DATA
    return target if target.is_file() else _CHECKOUT


@cache
def _load_path(path):
    if not path.is_file():
        raise ValueError("vendored pillow_min.py is missing (see vendor.lock.json)")
    spec = importlib.util.spec_from_file_location("btk_pillow_min", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load pillow_min from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_backend():
    """Return the shared module instance; unsupported runtime and missing data fail closed."""
    if sys.version_info < (3, 12):
        raise ValueError("Python >=3.12 is required for image features")
    return _load_path(_backend_path())
