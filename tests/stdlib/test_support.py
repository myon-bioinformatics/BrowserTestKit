"""Dependency-free support checks, run with python -S on Python 3.11+."""
import base64, importlib, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.btk_checkout import cli_args


class StdlibSupport(unittest.TestCase):
    def test_imports_without_site_packages(self):
        importlib.import_module("btk")
        for source in sorted((ROOT / "btklib").glob("*.py")):
            if source.name == "pytest_btk_events.py":
                continue  # Explicit pytest plugin belongs to the 3.11+ dev lane.
            with self.subTest(module=source.stem):
                importlib.import_module("btklib." + source.stem)

    def test_png_validation_without_image_dependency(self):
        from btk import png_dimensions as dimensions
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        )
        self.assertEqual(dimensions(png), (1, 1))
        with self.assertRaises(ValueError):
            dimensions(b"not a png")

    def test_html_rendering_and_escaping(self):
        from btklib.html_builder import h
        self.assertEqual(
            h("p", "<unsafe>&", title='a"b'),
            '<p title="a&quot;b">&lt;unsafe&gt;&amp;</p>',
        )
        self.assertEqual(h("ul", h("li", "item")), "<ul><li>item</li></ul>")

    def test_checkout_cli_helper_is_shared(self):
        from scripts import ci_checks
        import test_js_search

        self.assertIs(ci_checks._cli_args, cli_args)
        self.assertIs(test_js_search.cli_args, cli_args)
        self.assertEqual(pathlib.Path(cli_args.__file__).resolve(), ROOT / "vendor/cli_args.py")

    def test_representative_cli_help(self):
        for name in ("btk", "page_text", "image_diff"):
            with self.subTest(module=name):
                result = cli_args.run_cli(
                    name if name == "btk" else "btklib." + name, "--help",
                    python_options=("-S", "-m"), timeout=30, cwd=ROOT,
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
