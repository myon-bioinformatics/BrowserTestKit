"""Load the checkout's locked CLI helper for CI and tests, not for the runtime."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
_source = (ROOT / "vendor" / "cli_args.py").resolve(strict=True)
_name = "browser_test_kit_cli_args"
if _name in sys.modules:
    cli_args = sys.modules[_name]
    if Path(cli_args.__file__).resolve() != _source:
        raise ImportError("BrowserTestKit CLI helper is bound to a different checkout")
else:
    _spec = spec_from_file_location(_name, _source)
    if _spec is None or _spec.loader is None:
        raise ImportError(f"cannot load the BrowserTestKit CLI helper: {_source}")
    cli_args = module_from_spec(_spec)
    sys.modules[_name] = cli_args
    try:
        _spec.loader.exec_module(cli_args)
    except BaseException:
        sys.modules.pop(_name, None)
        raise
