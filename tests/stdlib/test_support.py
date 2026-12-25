"""Dependency-free support checks, run with python -S on Python 3.12+."""
import base64, importlib, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from btklib.vendor_sources import cli_args


class StdlibSupport(unittest.TestCase):
    def test_imports_without_site_packages(self):
        importlib.import_module("btk")
        for source in sorted((ROOT / "btklib").glob("*.py")):
            if source.name == "pytest_btk_events.py":
                continue  # Explicit pytest plugin belongs to the 3.12+ dev lane.
            with self.subTest(module=source.stem):
                importlib.import_module("btklib." + source.stem)

    def test_png_validation_without_image_dependency(self):
        from btk import png_dimensions as dimensions
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
        )
        self.assertEqual(dimensions(png), (1, 1))
        with self.assertRaises(ValueError):
            dimensions(b"not a png")
        with self.assertRaisesRegex(ValueError, "CRC"):
            dimensions(png[:29] + bytes([png[29] ^ 1]) + png[30:])
        with self.assertRaisesRegex(ValueError, "IDAT"):
            dimensions(png[:33] + png[-12:])

    def test_single_screenshot_receipt_without_site_packages(self):
        import hashlib
        import tempfile
        from btk import record_screenshot

        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="
        )
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            image = root / "shot.png"
            image.write_bytes(png)
            self.assertEqual(
                record_screenshot("stagehand", image, root, run_id="1", head_sha="a" * 40),
                {"schema": "browser-screenshot-evidence/1", "engine": "stagehand",
                 "run_id": "1", "head_sha": "a" * 40, "screenshot": "shot.png",
                 "size_bytes": len(png), "sha256": hashlib.sha256(png).hexdigest()},
            )

    def test_static_fixture_server_lifecycle(self):
        import tempfile
        from urllib.error import HTTPError, URLError
        from urllib.request import ProxyHandler, build_opener
        from urllib.parse import urlsplit
        from btk import serve_static

        opener = build_opener(ProxyHandler({}))
        with serve_static(None) as origin:
            self.assertIsNone(origin)
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / "index.html").write_bytes(b"<p>fixture</p>")
            with self.assertRaisesRegex(RuntimeError, "consumer failed"):
                with serve_static(root) as origin:
                    self.assertEqual(urlsplit(origin).hostname, "127.0.0.1")
                    port = urlsplit(origin).port
                    with opener.open(origin + "/index.html", timeout=5) as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.read(), b"<p>fixture</p>")
                    with self.assertRaises(HTTPError) as missing:
                        opener.open(origin + "/missing", timeout=5)
                    self.assertEqual(missing.exception.code, 404)
                    missing.exception.close()
                    with self.assertRaises(OSError):
                        with serve_static(root, port=port):
                            self.fail("occupied port must not yield")
                    raise RuntimeError("consumer failed")
            with self.assertRaises(URLError):
                opener.open(origin + "/index.html", timeout=2)
            with self.assertRaises(ValueError):
                with serve_static(root, port=-1):
                    self.fail("invalid port must not yield")
            with self.assertRaises(ValueError):
                with serve_static(root / "index.html"):
                    self.fail("file must not yield")
            with self.assertRaises(FileNotFoundError):
                with serve_static(root / "missing"):
                    self.fail("missing directory must not yield")

    def test_checkout_cli_helper_is_shared(self):
        from scripts import ci_checks
        import test_js_search

        self.assertIs(ci_checks._cli_args, cli_args)
        self.assertIs(test_js_search.cli_args, cli_args)
        self.assertEqual(pathlib.Path(cli_args.__file__).resolve(), ROOT / "vendor/cli_args.py")

    def test_offline_recovery_receipt_from_relocated_cwd(self):
        import argparse
        import os
        import tempfile
        from unittest.mock import patch
        from scripts import ci_checks

        name = "test_offline_is_observed_and_restored_in_each_engine[chromium]"
        good = f'<testsuites><testsuite><testcase name="{name}"/></testsuite></testsuites>'
        bad = (
            '<testsuite><testcase name="unrelated"/></testsuite>',
            '<testsuite/>',
            f'<other><testcase name="{name}"/></other>',
            f'<testsuite><testcase name="{name}"/><testcase name="{name}"/></testsuite>',
            *(f'<testsuite><testcase name="{name}"><{tag}/></testcase></testsuite>'
              for tag in ("skipped", "failure", "error")),
        )

        with tempfile.TemporaryDirectory() as directory:
            caller = pathlib.Path(directory)
            report = caller / "receipt.xml"
            previous = pathlib.Path.cwd()
            try:
                os.chdir(caller)
                for payload in (good, *bad):
                    with self.subTest(payload=payload):
                        report.write_text('<testsuite><testcase name="stale"/></testsuite>', encoding="utf-8")

                        def produce(command, *, cwd, capture, check):
                            self.assertEqual(cwd, ROOT)
                            self.assertTrue(check)
                            output = pathlib.Path(command.argv[-1].split("=", 1)[1])
                            self.assertEqual(output, report)
                            output.write_text(payload, encoding="utf-8")

                        with patch.object(ci_checks._cli_args, "run_command", side_effect=produce) as run:
                            args = argparse.Namespace(report="receipt.xml")
                            if payload == good:
                                self.assertEqual(ci_checks._cmd_verify_offline_recovery(args), 0)
                            else:
                                with self.assertRaisesRegex(RuntimeError, "one passing offline/recovery"):
                                    ci_checks._cmd_verify_offline_recovery(args)
                            self.assertEqual(run.call_count, 1)
            finally:
                os.chdir(previous)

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
