"""Load the locked pillow_min backend from the checkout or installed wheel."""

import sys
from functools import cache

from btklib.vendor_sources import cli_args, source_path


@cache
def _backend_path():
    return source_path("pillow_min/pillow_min.py", "pillow_min/pillow_min.py")


def load_backend():
    """Return the shared module instance, refusing missing or conflicting sources."""
    if sys.version_info < (3, 12):
        raise ValueError("Python >=3.12 is required for image features")
    try:
        return cli_args.load_vendored("browser_test_kit_pillow_min", _backend_path())
    except FileNotFoundError as exc:
        raise ValueError("vendored pillow_min.py is missing (see vendor.lock.json)") from exc
    except ImportError as exc:
        raise ValueError(f"cannot load locked pillow_min.py: {exc}") from exc
