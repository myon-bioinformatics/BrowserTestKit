"""Genuine guide CLI capture: execute source, check stdout, render using PSWB."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("pysaiyanweboo")

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("guide_cli_capture", ROOT / "btklib/guide_cli_capture.py")
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)


def prepare(tmp_path, *, script='print("REAL RESULT")\n', fragment="REAL RESULT"):
    (tmp_path / "real.py").write_text(script, encoding="utf-8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({
        "schema": "btk-guide-cli-demo/1",
        "steps": [{"label": "実行", "argv": ["python", "-S", "real.py"],
                   "expect_stdout_contains": fragment}]
    }), encoding="utf-8")
    return plan, tmp_path / "evidence/demo.gif"


def test_real_python_process_and_receipt(tmp_path):
    plan, gif = prepare(tmp_path, script='import sys\nprint("REAL RESULT", sys.version_info.major)\n')
    assert capture.capture(tmp_path, plan, gif, prepare_only=True)
    receipt = json.loads((tmp_path / "evidence/demo-cli.json").read_text(encoding="utf-8"))
    step = receipt["steps"][0]
    assert step["passed"] and step["exit_code"] == 0
    assert step["stdout"].startswith("REAL RESULT 3")
    assert step["entry_sha256"] == hashlib.sha256((tmp_path / "real.py").read_bytes()).hexdigest()
    assert step["argv"] == ["python", "-S", "real.py"]
    assert not gif.exists()


def test_repository_plan_runs_both_canonical_entry_points(tmp_path):
    gif = tmp_path / "demo.gif"
    assert capture.capture(ROOT, ROOT / "docs/guide-cli-demo.toon", gif, prepare_only=True)
    receipt = json.loads((tmp_path / "demo-cli.json").read_text(encoding="utf-8"))
    entries = [ROOT / "btk.py", ROOT / "btklib/jsonl_digest.py"]
    assert [step["entry_sha256"] for step in receipt["steps"]] == [
        hashlib.sha256(entry.read_bytes()).hexdigest() for entry in entries
    ]


@pytest.mark.parametrize("module", ["os", "btklib../other", "btklib.module.nested"])
def test_refuses_module_outside_the_direct_btklib_package(tmp_path, module):
    step = {"label": "CLI", "argv": ["python", "-S", "-m", module],
            "expect_stdout_contains": "usage:"}
    with pytest.raises(ValueError, match="direct btklib"):
        capture.execute(tmp_path, step, timeout=5)


def test_render_reuses_pswb_terminal_document(tmp_path, monkeypatch):
    import pysaiyanweboo

    for name in ("page_document", "PAGE_SCHEMA"):
        monkeypatch.delattr(pysaiyanweboo, name, raising=False)
    plan, gif = prepare(tmp_path)
    record = capture.execute(tmp_path, capture.load_plan(plan)[0], timeout=5)
    shots = capture.render([record], tmp_path)
    document = (tmp_path / "step-01.html").read_text()
    assert shots == [{"label": "実行", "url": "/step-01.html",
                      "viewport": "1280x800", "hold": 1300, "steps": []}]
    assert "REAL RESULT" in document and "real.py" in document
    assert "<html" in document.lower()


def test_wrong_stdout_is_not_reported_as_success(tmp_path):
    plan, gif = prepare(tmp_path, script='print("ACTUAL")\n')
    assert capture.capture(tmp_path, plan, gif, prepare_only=True) is False
    receipt = json.loads((tmp_path / "evidence/demo-cli.json").read_text())
    assert receipt["steps"][0]["stdout"].strip() == "ACTUAL"
    assert not receipt["steps"][0]["passed"]


@pytest.mark.parametrize("script", ["", "../outside.py", "/tmp/unsafe.py", "fixture.sh"])
def test_invalid_source_is_rejected(tmp_path, script):
    with pytest.raises(ValueError):
        capture.source(tmp_path, script, (".py",))


def test_symlink_source_is_rejected(tmp_path):
    outside = tmp_path.parent / "outside.py"
    outside.write_text('print("fake")\n')
    (tmp_path / "entry.py").symlink_to(outside)
    with pytest.raises(ValueError):
        capture.source(tmp_path, "entry.py", (".py",))


def test_refuses_arbitrary_shell_and_missing_assertion(tmp_path):
    plan, _ = prepare(tmp_path)
    data = json.loads(plan.read_text())
    data["steps"][0]["argv"] = ["bash", "real.py"]
    plan.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="python or node"):
        capture.load_plan(plan)
    data["steps"][0]["argv"] = ["python", "real.py"]
    data["steps"][0].pop("expect_stdout_contains")
    plan.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="assert"):
        capture.load_plan(plan)


def test_real_node_runs_through_the_locked_cli_args(tmp_path):
    try:
        capture.cli_args.resolve_node()
    except FileNotFoundError:
        pytest.skip("Node 26+ not available")
    (tmp_path / "real.mjs").write_text('console.log("REAL JS")\n')
    step = {"label": "JS", "argv": ["node", "real.mjs"],
            "expect_stdout_contains": "REAL JS"}
    record = capture.execute(tmp_path, step, timeout=10)
    assert record["exit_code"] == 0 and record["passed"]


def test_python_failure_preserves_exit_and_stderr(tmp_path):
    plan, _ = prepare(tmp_path, script='import sys\nprint("error", file=sys.stderr)\nsys.exit(7)\n',
                      fragment="REAL RESULT")
    step = capture.execute(tmp_path, capture.load_plan(plan)[0], timeout=5)
    assert step["exit_code"] == 7 and step["stderr"].strip() == "error"
    assert step["passed"] is False


def test_timeout_rejects_stuck_program(tmp_path):
    plan, _ = prepare(tmp_path, script='import time\ntime.sleep(4)\n')
    with pytest.raises(__import__("subprocess").TimeoutExpired):
        capture.execute(tmp_path, capture.load_plan(plan)[0], timeout=1)


def test_combined_output_byte_limit_stops_the_running_child(tmp_path):
    script = ("import sys, time\n"
              "sys.stdout.buffer.write('あ'.encode('utf-8'))\n"
              "sys.stdout.flush()\n"
              f"sys.stderr.buffer.write(b'x' * {capture.LIMIT - 3})\n")
    plan, _ = prepare(tmp_path, script=script, fragment="あ")
    step = capture.load_plan(plan)[0]
    result = capture.execute(tmp_path, step, timeout=5)
    assert result["passed"] and result["stderr"] == "x" * (capture.LIMIT - 3)
    prepare(tmp_path, script=script + "sys.stderr.buffer.write(b'!')\nsys.stderr.flush()\ntime.sleep(10)\n")
    with pytest.raises(ValueError, match="128 KiB"):
        capture.execute(tmp_path, step, timeout=5)
