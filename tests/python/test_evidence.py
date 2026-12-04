Warning: truncated output (original token count: 41098)
Total output lines: 2948

"""Evidence: btk events and evidence commands, the board, GIFs, JSONL digests, the pytest plugin and image diffs."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import signal
import struct
import subprocess
import sys
import textwrap
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

import pytest

import cli_args
from btklib import btk_events
from btklib import evidence_board

ROOT = Path(__file__).resolve().parents[2]


# ═══ · btk events ════════════════════════════════════════════════════════════════════════════════════════



def test_emit_writes_one_json_line_with_defaults(capsys):
    stream = io.StringIO()
    written = btk_events.emit(stream, source="unit-test", event="probe")
    line = stream.getvalue().strip()
    assert line.count("\n") == 0
    record = json.loads(line)
    assert record == written
    assert record["schema"] == "btk-event/1"
    assert record["source"] == "unit-test"
    assert record["event"] == "probe"
    assert "time" in record and "T" in record["time"]


def test_emit_rejects_missing_required_field():
    stream = io.StringIO()
    with pytest.raises(btk_events.EventError, match="source"):
        btk_events.emit(stream, event="probe")
    assert stream.getvalue() == ""  # nothing written on a rejected event


def test_emit_rejects_unknown_status():
    stream = io.StringIO()
    with pytest.raises(btk_events.EventError, match="status"):
        btk_events.emit(stream, source="unit-test", event="probe", status="ok")
    assert stream.getvalue() == ""


@pytest.mark.parametrize("status", sorted(btk_events.STATUSES))
def test_emit_accepts_every_vocabulary_status(status):
    stream = io.StringIO()
    btk_events.emit(stream, source="unit-test", event="probe", status=status)
    assert json.loads(stream.getvalue())["status"] == status


def test_emit_rejects_unknown_stage():
    stream = io.StringIO()
    with pytest.raises(btk_events.EventError, match="stage"):
        btk_events.emit(stream, source="unit-test", event="probe", stage="call")
    assert stream.getvalue() == ""


@pytest.mark.parametrize("stage", sorted(btk_events.STAGES))
def test_emit_accepts_every_vocabulary_stage(stage):
    stream = io.StringIO()
    btk_events.emit(stream, source="unit-test", event="probe", stage=stage)
    assert json.loads(stream.getvalue())["stage"] == stage


def test_emit_accepts_unconstrained_phase():
    # Unlike stage, phase carries no fixed vocabulary (pytest's own
    # setup/call/teardown report phases, or anything else a producer wants).
    stream = io.StringIO()
    btk_events.emit(stream, source="unit-test", event="probe", phase="call")
    assert json.loads(stream.getvalue())["phase"] == "call"


def test_read_from_path_skips_and_counts_malformed_lines(tmp_path):
    good = {"schema": "btk-event/1", "source": "unit-test", "time": "2026-01-01T00:00:00+00:00", "event": "probe"}
    path = tmp_path / "events.jsonl"
    path.write_text(
        "\n".join(
            [
                json.dumps(good),
                "not json at all",
                json.dumps({"source": "unit-test", "time": "x", "event": "missing-schema"}),
                "",  # blank lines are skipped, not counted
                json.dumps(good),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    result = btk_events.read(path)
    assert len(result.events) == 2
    assert result.malformed == 2
    assert result.total_lines == 4


def test_read_accepts_an_iterable_of_lines_and_a_string_path():
    good_line = json.dumps(
        {"schema": "btk-event/1", "source": "unit-test", "time": "2026-01-01T00:00:00+00:00", "event": "probe"}
    )
    result = btk_events.read([good_line, "garbage"])
    assert len(result.events) == 1
    assert result.malformed == 1


def test_classify_terminal_browser_mapping():
    classify = btk_events.classify_terminal_browser
    assert classify({"event": "TERMINAL_BROWSER_UNAVAILABLE"}) == "unavailable"
    assert classify({"event": "terminal_browser_exit", "returncode": 0}) == "passed"
    assert classify({"event": "terminal_browser_exit", "returncode": 1}) == "failed"
    assert classify({"event": "terminal_browser_exit", "returncode": 143, "signal": 15}) == "error"
    assert (
        classify({"event": "terminal_browser_exit", "returncode": 130, "signal": 2, "interrupted": True})
        == "interrupted"
    )
    assert classify({"event": "terminal_browser_found", "executable": "/x"}) is None


def test_help_runs_under_dash_s():
    result = cli_args.run_cli("btklib.btk_events", "--help", python_options=("-S", "-m"), cwd=ROOT)
    assert result.returncode == 0
    assert "btk-event/1" in result.stdout


# ═══ · btk evidence ══════════════════════════════════════════════════════════════════════════════════════
# 📸 btk.py's evidence commands, which were separate tools: check-png (check_png.py), check-evidence (check_evidence.py),
# check-capture-evidence / write-capture-evidence (check_capture_evidence.py, write_capture_evidence.py) and
# probe-capture-rejections (probe_capture_rejections.py). The CLIs run under ``python -S``.

BTK = ROOT / "btk.py"
spec = importlib.util.spec_from_file_location("btk", BTK)
btk = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(btk)


# ---- check-png ----------------------------------------------------------------------------------------------------

def test_png_header_dimensions() -> None:
    assert btk.png_dimensions(minimal_png()) == (390, 844)

def test_rejects_non_png() -> None:
    with pytest.raises(ValueError):
        btk.png_dimensions(b"not an image")

def test_rejects_wrong_ihdr_length() -> None:
    data = btk.PNG_SIGNATURE + struct.pack(">I", 12) + b"IHDR" + b"x" * 32 + b"IEND" + b"xxxx"
    with pytest.raises(ValueError, match="IHDR"):
        btk.png_dimensions(data)

def test_rejects_missing_iend() -> None:
    with pytest.raises(ValueError, match="IEND"):
        btk.png_dimensions(minimal_png()[:-8] + b"NOPE1234")


def test_check_png_cli_prints_dimensions(tmp_path):
    (tmp_path / "a.png").write_bytes(minimal_png())
    done = cli_args.run_cli(BTK, "check-png", tmp_path / "a.png", python_options=("-S",))
    assert done.returncode == 0 and done.stdout.strip().endswith(": png 390x844 45 bytes")
    assert cli_args.run_cli(BTK, "check-png", python_options=("-S",)).returncode == 2


@pytest.mark.parametrize("name,body,reason", [("missing.png", None, ""), ("bad.png", b"not an image", "not a valid PNG header")])
def test_check_png_cli_reports_unreadable_or_invalid_file_without_traceback(tmp_path, name, body, reason):
    if body is not None:
        (tmp_path / name).write_bytes(body)
    done = cli_args.run_cli(BTK, "check-png", tmp_path / name, python_options=("-S",))
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith(f"{tmp_path / name}: ") and done.stderr.strip().endswith(reason)   # the OS words the missing file
    assert "Traceback" not in done.stderr and len(done.stderr.splitlines()) == 1


# ---- check-evidence: one PNG per project ---------------------------------------------------------------------------

NODE_PROJECTS = ["chromium", "firefox", "webkit", "mobile-chromium", "mobile-webkit"]


def minimal_png(width: int = 390, height: int = 844) -> bytes:
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)
            + b"\x08\x06\x00\x00\x00" + b"xxxx" + struct.pack(">I", 0) + b"IEND" + b"xxxx")


def node_evidence(root: Path, project: str, *, attempt: str = "", png: bytes | None = None, **extra) -> Path:
    directory = root / f"smoke-shared-fixture-{project}{attempt}"
    directory.mkdir(parents=True)
    (directory / "evidence.png").write_bytes(minimal_png() if png is None else png)
    meta = {"runtime": "node", "browser": project.split("-")[-1], "project": project, "stage": "complete",
            "artifact": "evidence.png", **extra}
    (directory / "evidence.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    return directory


def run(directory: Path, pattern: str, expected: list) -> tuple:
    return btk.check_evidence(directory, pattern, expected)


def test_every_expected_node_project_passes(tmp_path: Path) -> None:
    for project in NODE_PROJECTS:
        node_evidence(tmp_path, project)
    (tmp_path / ".last-run.json").write_text('{"status": "passed"}', encoding="utf-8")
    ok, notes, problems = run(tmp_path, "**/evidence.json", NODE_PROJECTS)
    assert problems == [] and notes == []
    assert len(ok) == 5 and all("png 390x844" in line for line in ok)


def test_missing_desktop_evidence_fails_even_when_mobile_evidence_exists(tmp_path: Path) -> None:
    node_evidence(tmp_path, "mobile-chromium")
    node_evidence(tmp_path, "mobile-webkit")
    _, _, problems = run(tmp_path, "**/evidence.json", ["chromium", "mobile-chromium", "webkit", "mobile-webkit"])
    assert problems == ["missing complete evidence for project(s): chromium, webkit"]


def test_every_retry_artifact_is_validated(tmp_path: Path) -> None:
    node_evidence(tmp_path, "chromium")
    node_evidence(tmp_path, "chromium", attempt="-retry1")
    ok, _, problems = run(tmp_path, "**/evidence.json", ["chromium"])
    assert problems == [] and len(ok) == 2
    node_evidence(tmp_path, "chromium", attempt="-retry2", png=b"not a png")
    _, _, problems = run(tmp_path, "**/evidence.json", ["chromium"])
    assert len(problems) == 1 and "retry2" in problems[0] and "not a valid PNG header" in problems[0]


def test_complete_record_without_its_png_fails(tmp_path: Path) -> None:
    directory = node_evidence(tmp_path, "firefox")
    (directory / "evidence.png").unlink()
    _, _, problems = run(tmp_path, "**/evidence.json", ["firefox"])
    assert "evidence.png for firefox" in problems[0]
    assert problems[1] == "missing complete evidence for project(s): firefox"


def test_python_layout_failure_records_do_not_count(tmp_path: Path) -> None:
    (tmp_path / "webkit-desktop.png").write_bytes(minimal_png(1280, 720))
    (tmp_path / "webkit-desktop.json").write_text(json.dumps({
        "runtime": "python", "project": "webkit-desktop", "stage": "complete", "artifact": "webkit-desktop.png",
        "width": 1280, "height": 720}), encoding="utf-8")
    (tmp_path / "firefox-mobile.json").write_text(json.dumps({
        "runtime": "python", "project": "firefox-mobile", "stage": "navigate", "error": "TimeoutError"}),
        encoding="utf-8")
    (tmp_path / "firefox-mobile-failure.png").write_bytes(minimal_png())
    ok, notes, problems = run(tmp_path, "*.json", ["webkit-desktop", "firefox-mobile"])
    assert ok == [f"ok webkit-desktop: {tmp_path / 'webkit-desktop.png'} png 1280x720"]
    assert notes == [f"{tmp_path / 'firefox-mobile.json'}: firefox-mobile attempt ended at stage 'navigate'; "
                     "not counted"]
    assert problems == ["missing complete evidence for project(s): firefox-mobile"]


def test_recorded_dimensions_must_match_the_png(tmp_path: Path) -> None:
    node_evidence(tmp_path, "webkit", width=100, height=200)
    _, _, problems = run(tmp_path, "**/evidence.json", ["webkit"])
    assert "metadata says 100x200, PNG header says 390x844" in problems[0]


def test_metadata_without_project_or_unreadable_fails(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "evidence.json").write_text('{"stage": "complete"}', encoding="utf-8")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "evidence.json").write_text("{not json", encoding="utf-8")
    _, _, problems = run(tmp_path, "**/evidence.json", ["chromium"])
    assert 'metadata has no "project"' in problems[0]
    assert "unreadable metadata" in problems[1]


def test_project_names_match_exactly_and_extras_are_noted(tmp_path: Path) -> None:
    node_evidence(tmp_path, "mobile-chromium")
    _, notes, problems = run(tmp_path, "**/evidence.json", ["chromium"])
    assert problems == ["missing complete evidence for project(s): chromium"]
    assert notes == ["evidence for project(s) not in --expect: mobile-chromium"]


def test_missing_directory_reports_every_expected_project(tmp_path: Path) -> None:
    _, _, problems = run(tmp_path / "absent", "*.json", ["chromium-desktop", "webkit-mobile"])
    assert problems == [f"{tmp_path / 'absent'}: no such directory",
                        "missing complete evidence for project(s): chromium-desktop, webkit-mobile"]


def test_cli_exit_codes_without_site_packages(tmp_path: Path) -> None:
    node_evidence(tmp_path, "chromium")
    cli = [BTK, "check-evidence", tmp_path, "--expect"]
    passed = cli_args.run_cli(*cli, "chromium", python_options=("-S",))
    assert passed.returncode == 0 and passed.stdout.startswith("ok chromium: ")
    failed = cli_args.run_cli(*cli, "chromium,firefox", python_options=("-S",))
    assert failed.returncode == 1
    assert "error: missing complete evidence for project(s): firefox" in failed.stderr
    usage = cli_args.run_cli(*cli, " , ", python_options=("-S",))
    assert usage.returncode == 2


# ---- check-capture-evidence: multi-capture receipts ----------------------------------------------------------------

SHA = "a" * 40
CANONICAL = {"head": {"sha": SHA, "timestamp": "2026-09-30T01:00:00Z"},
             "generated_at": "2026-09-30T02:00:00Z"}
FILES = ["home.png", "build-diagnostics.png"]


def png(width=1, height=1):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">II5B", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0\xff")) + chunk(b"IEND", b""))


def receipt(root, project="chromium", attempt="", **changes):
    directory = root / (project + attempt)
    directory.mkdir(parents=True)
    records = []
    for filename in FILES:
        data = png()
        (directory / filename).write_bytes(data)
        records.append({"file": filename, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    value = {"project": project, "sha": SHA, "committed_at": CANONICAL["head"]["timestamp"],
             "generated_at": CANONICAL["generated_at"], "captures": records, **changes}
    save(directory, value)
    return directory, value


def save(directory, value):
    (directory / "evidence.json").write_text(json.dumps(value), encoding="utf-8")


def check(root, **kwargs):
    return btk.check_capture_evidence(root, "**/evidence.json", ["chromium", "webkit"], FILES, SHA,
                           canonical=CANONICAL, **kwargs)


def test_matrix_retries_and_flutter_legacy_shape(tmp_path):
    for project in ["chromium", "webkit"]:
        receipt(tmp_path, project)
        receipt(tmp_path, project, "-retry1")
    ok, notes, problems = check(tmp_path)
    assert ok and not problems
    assert "run identity" in notes[0]


@pytest.mark.parametrize("field,value", [("sha", "b" * 40), ("committed_at", "stale"),
                                        ("generated_at", "stale"), ("captures", None),
                                        ("project", None)])
def test_bad_receipt_is_not_covered(tmp_path, field, value):
    receipt(tmp_path, **{field: value}) if field != "project" else receipt(tmp_path, project="chromium")
    if field == "project":
        directory = tmp_path / "chromium"
        data = json.loads((directory / "evidence.json").read_text())
        data["project"] = value
        save(directory, data)
    assert not check(tmp_path)[0]


@pytest.mark.parametrize("change", ["missing", "duplicate", "hash", "size", "bool-size", "width", "corrupt", "zero", "escape", "absolute", "symlink"])
def test_invalid_capture_cannot_hide_behind_valid_retry(tmp_path, change):
    for project in ["chromium", "webkit"]:
        receipt(tmp_path, project)
    directory, value = receipt(tmp_path, "chromium", "-retry1")
    capture = value["captures"][0]
    if change == "missing":
        value["captures"].pop()
    elif change == "duplicate":
        value["captures"].append(dict(capture))
    elif change == "hash":
        capture["sha256"] = "0" * 64
    elif change == "size":
        capture["bytes"] += 1
    elif change == "bool-size":
        capture["bytes"] = True
    elif change == "width":
        capture["width"] = 2
    elif change in {"corrupt", "zero"}:
        data = b"broken" if change == "corrupt" else png(width=0)
        (directory / FILES[0]).write_bytes(data)
        capture.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    else:
        outside = tmp_path / "outside.png"
        outside.write_bytes(png())
        if change == "escape":
            capture["file"] = "../outside.png"
        elif change == "absolute":
            capture["file"] = str(outside)
        else:
            (directory / FILES[0]).unlink()
            (directory / FILES[0]).symlink_to(outside)
    save(directory, value)
    ok, _, problems = check(tmp_path)
    assert not ok and any("retry1" in problem for problem in problems)


def test_partial_receipts_do_not_combine_into_complete_scenario_set(tmp_path):
    for attempt, index in [("", 0), ("-retry", 1)]:
        directory, value = receipt(tmp_path, attempt=attempt)
        value["captures"] = [value["captures"][index]]
        save(directory, value)
    assert not check(tmp_path)[0]


def test_failure_receipt_ignored_and_missing_project_fails(tmp_path):
    receipt(tmp_path)
    receipt(tmp_path, "webkit", stage="failed")
    ok, notes, problems = check(tmp_path)
    assert not ok and any("incomplete" in note for note in notes)
    assert any("webkit" in problem for problem in problems)


def test_run_identity(tmp_path):
    for project in ["chromium", "webkit"]:
        receipt(tmp_path, project, run_id="123", run_attempt="2")
    assert check(tmp_path, run_id="123", run_attempt="2")[0]
    assert not check(tmp_path, run_id="123", run_attempt="1")[0]
    assert not check(tmp_path, run_id="124", run_attempt="2")[0]


@pytest.mark.parametrize("canonical", [None, {}, [], {**CANONICAL, "head": {"sha": "b" * 40}}])
def test_invalid_canonical_shape(tmp_path, canonical):
    receipt(tmp_path)
    # None deliberately disables canonical comparison.
    assert btk.check_capture_evidence(tmp_path, "**/evidence.json", ["chromium"], FILES, SHA, canonical)[0] is (canonical is None)


def test_cli_without_site_packages_and_exit_codes(tmp_path):
    for project in ["chromium", "webkit"]:
        receipt(tmp_path, project)
    args = [BTK, "check-capture-evidence", tmp_path, "--expect", "chromium,webkit",
            "--captures", ",".join(FILES), "--sha", SHA]
    result = cli_args.run_cli(*args, python_options=("-S",))
    assert result.returncode == 0 and "PASS" in result.stdout
    (tmp_path / "webkit" / FILES[0]).unlink()
    assert cli_args.run_cli(*args, python_options=("-S",)).returncode == 1
    assert cli_args.run_cli(*args[:-1], "short", python_options=("-S",)).returncode == 2
    canonical = tmp_path / "canonical.json"
    canonical.write_text("null")
    result = cli_args.run_cli(*args, "--canonical", canonical, python_options=("-S",))
    assert result.returncode == 1 and "must be an object" in result.stderr


@pytest.mark.parametrize("value", [[], "text", {"captures": []}])
def test_malformed_receipt(tmp_path, value):
    tmp_path.joinpath("evidence.json").write_text(json.dumps(value))
    assert not check(tmp_path)[0]


# ---- write-capture-evidence and probe-capture-rejections against each consumer's bundle shape -------------------------

@pytest.mark.parametrize("names", [
    ["original.png", "roundtrip.png"],
    [f"ironmate-{i}.png" for i in range(6)],
    [f"web-ui-{i}.png" for i in range(6)],
    ["pixiv-pages-desktop.png", "repository-diagnostics-desktop.png", "pixiv-pages-mobile.png"],
    ["pixiv-live-desktop.png", "pixiv-live-mobile.png"],
])
def test_actual_bundle_can_be_sealed_and_all_four_corruptions_rejected(tmp_path, names):
    for name in names:
        (tmp_path / name).write_bytes(png())
    identity = ["--sha", SHA, "--run-id", "123", "--run-attempt", "2", "--captures", ",".join(names)]
    writer = cli_args.run_cli(BTK, "write-capture-evidence", tmp_path, "--project", "bundle", "--stage", "complete",
                              *identity, python_options=("-S",))
    assert writer.returncode == 0, writer.stderr
    probe = cli_args.run_cli(BTK, "probe-capture-rejections", tmp_path, "--expect", "bundle", *identity,
                             python_options=("-S",))
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.count("correctly rejected:") == 4
    # Negative checks do not alter the source receipts/images.
    assert json.loads((tmp_path / "evidence.json").read_text())["stage"] == "complete"
    assert all((tmp_path / name).is_file() for name in names)


@pytest.mark.parametrize("stage", ["complete", "failed", "skipped"])
def test_absent_images_never_cover_required_success_and_old_receipt_is_replaced(tmp_path, stage):
    (tmp_path / "evidence.json").write_text('{"stage":"complete"}')
    writer = cli_args.run_cli(BTK, "write-capture-evidence", tmp_path,
        "--project", "bundle", "--captures", "required.png", "--sha", SHA,
        "--run-id", "123", "--run-attempt", "2", "--stage", stage, python_options=("-S",))
    assert (writer.returncode == 0) == (stage != "complete")
    assert json.loads((tmp_path / "evidence.json").read_text())["stage"] != "complete"
    checker = cli_args.run_cli(BTK, "check-capture-evidence", tmp_path,
        "--expect", "bundle", "--captures", "required.png", "--sha", SHA,
        "--run-id", "123", "--run-attempt", "2", python_options=("-S",))
    assert checker.returncode == 1


# ═══ · evidence board ════════════════════════════════════════════════════════════════════════════════════

SCRIPTS = ROOT / "btklib"


def run_board(*args, python_options=("-S",), **kwargs):
    return cli_args.run_cli("btklib.evidence_board", *args, python_options=(*python_options, "-m"), cwd=ROOT, **kwargs)

def test_board_uses_the_canonical_events_module():
    assert evidence_board.btk_events is btk_events
    assert btk_events.__name__ == "btklib.btk_events"


def _write_jsonl(path: Path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def _event(**fields):
    base = {"schema": "btk-event/1", "source": "unit-test", "time": "2026-01-01T00:00:00+00:00", "event": "x"}
    base.update(fields)
    return base


def test_aggregate_counts_status_and_group_and_first_failure_per_stage(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(
        path,
        [
            _event(event="test_result", status="passed", stage="assert", source="pytest-btk-events", project="p1"),
            _event(event="test_result", status="failed", stage="assert", source="pytest-btk-events", project="p1",
                   test_id="t1", message="boom"),
            _event(event="test_result", status="failed", stage="assert", source="pytest-btk-events", project="p1",
                   test_id="t2"),  # same stage: must not replace the first failure
            _event(event="terminal_browser_exit", status="unavailable", stage="launch", source="terminal-browser"),
            _event(event="lifecycle", source="terminal-browser"),  # no status: counted in group only
        ],
    )
    stats = evidence_board.aggregate([path], allow=set())
    assert stats["counts_by_status"] == {"passed": 1, "failed": 2, "unavailable": 1}
    assert stats["counts_by_group"] == {"pytest-btk-events/p1": 3, "terminal-browser": 2}
    assert set(stats["first_failure_by_stage"]) == {"assert"}
    assert stats["first_failure_by_stage"]["assert"]["test_id"] == "t1"
    assert stats["first_failure_by_stage"]["assert"]["message"] == "boom"
    assert stats["interrupted"] == 0
    assert stats["unavailable"] == 1
    assert stats["exit_code"] == 1  # failed + unavailable both block


def test_interrupted_and_unavailable_are_never_counted_as_passed(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(
        path,
        [
            _event(event="terminal_browser_exit", status="interrupted"),
            _event(event="terminal_browser_exit", status="unavailable"),
        ],
    )
    stats = evidence_board.aggregate([path], allow=set())
    assert stats["counts_by_status"].get("passed", 0) == 0
    assert stats["interrupted"] == 1
    assert stats["unavailable"] == 1
    assert stats["exit_code"] == 1


def test_allow_unavailable_makes_the_board_pass(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(path, [_event(event="terminal_browser_exit", status="unavailable")])
    stats = evidence_board.aggregate([path], allow={"unavailable"})
    assert stats["exit_code"] == 0
    assert stats["blocking_statuses"] == []


def test_malformed_lines_are_counted_not_crashing(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text("not json\n" + json.dumps(_event(status="passed")) + "\n", encoding="utf-8")
    stats = evidence_board.aggregate([path], allow=set())
    assert stats["malformed_lines"] == 1
    assert stats["counts_by_status"] == {"passed": 1}


def test_render_markdown_is_a_table_and_notes_callouts(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(path, [_event(event="terminal_browser_exit", status="unavailable")])
    stats = evidence_board.aggregate([path], allow=set())
    markdown = evidence_board.render_markdown(stats, [path])
    assert "| Status | Count |" in markdown
    assert "| unavailable | 1 |" in markdown
    assert "never counted as passed" in markdown
    assert "**Result: FAIL**" in markdown


def test_cli_exit_codes(tmp_path):
    passing = tmp_path / "pass.jsonl"
    _write_jsonl(passing, [_event(status="passed")])
    failing = tmp_path / "fail.jsonl"
    _write_jsonl(failing, [_event(status="failed")])

    ok = run_board( str(passing))
    assert ok.returncode == 0
    assert "PASS" in ok.stdout

    bad = run_board( str(failing))
    assert bad.returncode == 1
    assert "FAIL" in bad.stdout

    missing = run_board( str(tmp_path / "does-not-exist.jsonl"))
    assert missing.returncode == 2

    bad_allow = run_board( str(passing), "--allow", "not-a-status")
    assert bad_allow.returncode == 2


def test_cli_json_output(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(path, [_event(status="passed")])
    result = run_board( str(path), "--json")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["counts_by_status"] == {"passed": 1}


def test_cli_step_summary_appends_to_env_file(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(path, [_event(status="passed")])
    summary = tmp_path / "step-summary.md"
    summary.write_text("existing content\n", encoding="utf-8")
    env = {"GITHUB_STEP_SUMMARY": str(summary), "PATH": os.environ.get("PATH", "")}

    result = run_board( str(path), "--step-summary", env=env)
    assert result.returncode == 0
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("existing content\n")
    assert "# Evidence board" in text


def test_session_summary_is_reported_separately_not_double_counted(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(
        path,
        [
            _event(event="test_result", test_id="t1", phase="call", status="passed", source="pytest-btk-events"),
            _event(
                event="session_summary", status="passed", source="pytest-btk-events",
                returncode=0, run_id="run-1",
            ),
        ],
    )
    stats = evidence_board.aggregate([path], allow=set())
    # The session's own rollup status must not add a second "passed" on top
    # of the one already counted for t1's test_result.
    assert stats["counts_by_status"] == {"passed": 1}
    assert len(stats["session_summaries"]) == 1
    assert stats["session_summaries"][0]["status"] == "passed"
    assert stats["session_summaries"][0]["run_id"] == "run-1"


def test_call_failure_then_teardown_error_counts_as_one_failed_test(tmp_path):
    """3 passed + 1 failed (whose teardown also errors) + 1 xfail (skipped)
    must show failed 1 / passed 3 / skipped 1 -- not failed 1 + error 1."""
    path = tmp_path / "events.jsonl"
    events = [
        _event(event="test_result", test_id="t_pass_1", phase="call", status="passed"),
        _event(event="test_result", test_id="t_pass_2", phase="call", status="passed"),
        _event(event="test_result", test_id="t_pass_3", phase="call", status="passed"),
        _event(event="test_result", test_id="t_xfail", phase="call", status="skipped"),
        _event(event="test_result", test_id="t_broken", phase="call", status="failed", message="assert 1 == 2"),
        _event(
            event="test_result", test_id="t_broken", phase="teardown", status="error",
            message="fixture teardown boom",
        ),
        _event(event="session_summary", status="failed", returncode=1),
    ]
    _write_jsonl(path, events)

    stats = evidence_board.aggregate([path], allow=set())
    assert stats["counts_by_status"] == {"passed": 3, "failed": 1, "skipped": 1}
    assert "t_broken" in stats["test_failures"]
    assert stats["test_failures"]["t_broken"]["status"] == "failed"
    assert stats["test_failures"]["t_broken"]["teardown_message"] == "fixture teardown boom"
    assert stats["exit_code"] == 1  # failed blocks the board

    markdown = evidence_board.render_markdown(stats, [path])
    assert "| failed | 1 |" in markdown
    assert "| passed | 3 |" in markdown
    assert "| skipped | 1 |" in markdown
    assert "also errored in teardown" in markdown


def test_setup_error_with_no_call_is_one_error_not_double_counted(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_jsonl(
        path,
        [_event(event="test_result", test_id="t_setup", phase="setup", status="error", message="fixture boom")],
    )
    stats = evidence_board.aggregate([path], allow=set())
    assert stats["counts_by_status"] == {"error": 1}


def test_empty_input_exits_2_not_a_pass(tmp_path):
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    result = run_board( str(path))
    assert result.returncode == 2
    assert "no valid" in result.stderr.lower()


def test_all_malformed_lines_exits_2_not_a_pass(tmp_path):
    path = tmp_path / "junk.jsonl"
    path.write_text("not json\nalso not json\n", encoding="utf-8")
    result = run_board( str(path))
    assert result.returncode == 2


def test_malformed_line_fails_the_board_unless_allowed(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text("not json\n" + json.dumps(_event(status="passed")) + "\n", encoding="utf-8")

    result = run_board( str(path))
    assert result.returncode == 1
    assert "**Result: FAIL**" in result.stdout

    allowed = run_board( str(path), "--allow-malformed")
    assert allowed.returncode == 0

    stats = evidence_board.aggregate([path], allow=set())
    assert stats["exit_code"] == 1
    stats_allowed = evidence_board.aggregate([path], allow=set(), allow_malformed=True)
    assert stats_allowed["exit_code"] == 0


def test_help_runs_under_dash_s_evidence_board():
    result = cli_args.run_cli("btklib.evidence_board", "--help", python_options=("-S", "-m"), cwd=ROOT)
    assert result.returncode == 0
    assert "evidence" in result.stdout.lower()
    assert "--allow" in result.stdout


# ═══ · evidence gif ══════════════════════════════════════════════════════════════════════════════════════
# evidence_gif: shots are checked before any browser starts; a recording in each engine is read back by a stdlib parser, the engine itself and Pillow.

spec_evidence_gif = importlib.util.spec_from_file_location("evidence_gif", ROOT / "btklib" / "evidence_gif.py")
eg = importlib.util.module_from_spec(spec_evidence_gif)
assert spec_evidence_gif.loader
spec_evidence_gif.loader.exec_module(eg)


def test_shot_and_plan_checks():
    assert eg.parse_shot("🏠 Top|/index.html|1280x800") == {"label": "🏠 Top", "url": "/index.html", "viewport": "1280x800"}
    plan = eg.check_plan([{"url": "/a.html", "viewport": "392x848", "steps": [{"click": "#go"}, {"wait": 100}], "allow": ["sri"]}])
    assert plan[0]["viewport"] == (392, 848) and plan[0]["label"] == "/a.html" and plan[0]["hold"] == 1200
    assert plan[0]["allow"] == ["sri"]
    for bad in (["no-bars"], ["a|/x|12by8"]):
        with pytest.raises(ValueError):
            eg.check_plan([eg.parse_shot(s) for s in bad])
    with pytest.raises(ValueError):
        eg.check_plan([{"url": "/a.html", "steps": [{"hover": "#x"}]}])
    with pytest.raises(ValueError):
        eg.check_plan([])
    with pytest.raises(ValueError):
        eg.resolve("/a.html", None)
    with pytest.raises(ValueError):
        eg.parse_map("cdn.example.test=/")
    assert eg.resolve("https://example.test/", None) == "https://example.test/"


def test_pointer_step_validation(tmp_path, monkeypatch):
    assert eg.check_step({"pointer": "#save"}) == {"pointer": {"selector": "#save", "preset": "arrow"}}
    callout = {"selector": "#save", "preset": "callout", "label": "👆" * 40}
    assert eg.check_step({"pointer": callout}) == {"pointer": callout}
    for value in ("  ", 1, {"selector": 123}, {"selector": "#save", "preset": []},
                  {"selector": "#save", "preset": "image"}, {"selector": "#save", "x": 0.5},
                  {"selector": "#save", "preset": "finger", "label": "ここ"}):
        with pytest.raises(ValueError, match="pointer"):
            eg.check_step({"pointer": value})
    for label in (None, " ", "あ" * 41, "x\ny", "\x01", "\ud800"):
        with pytest.raises(ValueError, match="callout label"):
            eg.check_step({"pointer": {**callout, "label": label}})
    shots = eg.check_plan([{"url": "/index.html", "steps": [{"pointer": "#save"}]}])
    monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)
    with pytest.raises(RuntimeError, match="pointer steps"):
        eg.record(tmp_path / "test.gif", shots, stills=tmp_path / "stills")


def test_cli_usage_errors_exit_2(capsys):
    with pytest.raises(SystemExit) as exit_info:
        eg.main(["out.gif"])
    assert exit_info.value.code == 2 and "no shots" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exit_info:
        eg.main(["out.gif", "--browser", "chromum"])
    err = capsys.readouterr().err
    assert exit_info.value.code == 2 and "chromium" in err
    assert ("maybe you meant 'chromium'" in err) == (sys.version_info >= (3, 14))       # 🤔 argparse's own suggestion


def test_guide_builds_the_pages_workflow_guide_and_the_plan_defaults_to_a_tour_or_the_last_receipt(tmp_path, monkeypatch):
    """📘 --guide: PySaiyanWeBoo's guide_inputs + guide_site in a temporary folder (the repository from git); 🧾 / 🧭 the default plan."""
    html = ('<label class="ui-tab" for="ui-tabs-guide-0">🎞 GIF</label><label class="ui-tab" for="ui-tabs-guide-1"><b>🧩</b> 機能</label>'
            '<label class="ui-tab" for="ui-tabs-inner-0">x</label>')
    tour = eg.guide_tour(html, "/g/index.html")
    assert [s["label"] for s in tour] == ["🖥️ 🎞 GIF", "🖥️ 🧩 機能", "📱 🎞 GIF"] and tour[1]["steps"][0] == {"click": "label[for='ui-tabs-guide-1']"}
    assert [s["viewport"] for s in eg.guide_tour("<h1>no tabs</h1>")] == ["1280x800", "392x848"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:o/r.git"], check=True)   # 🔗 cli_args reads it
    built = {}

    def guide_site(**words):
        built.update(words)
        (Path(words["site"]) / "g").mkdir()
        (Path(words["site"]) / "g/index.html").write_text(html, encoding="utf-8")
    pswb = pytest.importorskip("pysaiyanweboo")
    monkeypatch.setattr(pswb, "guide_inputs", lambda root: {"page": "docs/g.json", "dir": "g"}, raising=False)
    monkeypatch.setattr(pswb, "guide_site", guide_site, raising=False)
    monkeypatch.chdir(tmp_path)
    with eg.guide() as (site, url):
        assert url == "/g/index.html" and (site / "g/index.html").is_file()
    assert built["repository"] == "o/r" and built["page"] == "docs/g.json" and not site.exists()     # the temporary site is gone
    seen = []

    def record(out, shots, **options):
        seen.append(([s["label"] for s in shots], options["serve_dir"]))
        raise RuntimeError("recorded")
    monkeypatch.setattr(eg, "record", record)
    with pytest.raises(SystemExit):
        eg.main(["a.gif", "--guide"])
    assert seen[-1][0] == ["🖥️ 🎞 GIF", "🖥️ 🧩 機能", "📱 🎞 GIF"] and seen[-1][1].name.startswith("btk-guide-")
    (tmp_path / "a.json").write_text(json.dumps({"plan": [{"label": "🧾", "url": "/g/index.html"}]}), encoding="utf-8")
    with pytest.raises(SystemExit):
        eg.main(["a.gif", "--guide"])                                                  # the last receipt is the recipe
    assert seen[-1][0] == ["🧾"]
    with pytest.raises(SystemExit) as exit_info:
        eg.main(["a.gif", "--guide", "--serve", "."])
    assert exit_info.value.code == 2 and len(seen) == 2


def test_a_shell_run_fetches_what_a_gif_lacks_once(monkeypatch):
    """⬇️ Without Playwright or PySaiyanWeBoo a shell run starts again under uv run --with both; stills need no PySaiyanWeBoo."""
    asked = []

    def ls_remote(repository, ref="HEAD", **options):                                    # only o/pysaiyanweboo exists
        asked.append(repository)
        return "0" * 40 if repository == "o/pysaiyanweboo" else None
    monkeypatch.setattr(eg.cli_args, "remote_repository", lambda root=".", remote="origin": "o/r")
    monkeypatch.setattr(eg.cli_args, "ls_remote", ls_remote)
    assert eg.link("pysaiyanweboo") == "git+https://github.com/o/pysaiyanweboo" and eg.link("playwright") == "playwright"
    assert asked == ["o/pysaiyanweboo", "o/playwright"]                                  # one owner, asked once; links by cli_args
    monkeypatch.undo()
    monkeypatch.setattr(eg, "link", lambda module: f"<{module}>")
    monkeypatch.setattr(eg.shutil, "which", lambda name: "/usr/bin/uv")
    monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)
    gif, stills = eg.argparse.Namespace(stills=None), eg.argparse.Namespace(stills=Path("s"))
    command = eg.fetch_command(gif, ["a.gif", "--guide"])
    assert command[:7] == ["uv", "run", "--no-project", "--with", "<playwright>", "--with", "<pysaiyanweboo>"]
    assert command[-2:] == ["a.gif", "--guide"] and "btk-fetched" in command and Path(command[-3]) == eg.PACKAGE.parent and "from btklib.evidence_gif import main" in command[-4]
    assert command[4:4 + 2 * len(eg.NEEDS):2] == ["<playwright>", "<pysaiyanweboo>"]      # what the ⬇️ line prints
    if importlib.util.find_spec("playwright"):
        assert eg.fetch_command(stills, []) is None                                     # 🪶 stills only
    monkeypatch.setattr(eg.sys, "_xoptions", {"btk-fetched": True})
    assert eg.fetch_command(gif, []) is None                                  …21098 tokens truncated…       str(events_path),
            "-q",
        ],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_session_start(events_path, timeout=10)
        os.kill(proc.pid, signal.SIGINT)
        proc.communicate(timeout=15)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    events = _read_events(events_path)
    summaries = [event for event in events if event["event"] == "session_summary"]
    assert len(summaries) == 1
    assert summaries[0]["status"] == "interrupted"
    assert summaries[0]["returncode"] == 2


# ═══ · browser test kit image diff ═══════════════════════════════════════════════════════════════════════

FIXTURES = ROOT / "tests" / "fixtures" / "image_diff"
GOLDEN = json.loads((FIXTURES / "golden.json").read_text(encoding="utf-8"))
BROWSER_TEST_KIT_IMAGE_DIFF_SCRIPT = ROOT / "btklib" / "image_diff.py"
PILLOW_MIN = ROOT / "vendor" / "pillow_min" / "pillow_min.py"
spec_browser_test_kit_image_diff = importlib.util.spec_from_file_location("image_diff", BROWSER_TEST_KIT_IMAGE_DIFF_SCRIPT)
image_diff = importlib.util.module_from_spec(spec_browser_test_kit_image_diff)
assert spec_browser_test_kit_image_diff.loader
spec_browser_test_kit_image_diff.loader.exec_module(image_diff)

pm_spec = importlib.util.spec_from_file_location("pillow_min", PILLOW_MIN)
pillow_min = importlib.util.module_from_spec(pm_spec)
assert pm_spec.loader
pm_spec.loader.exec_module(pillow_min)


def run_image_diff(*argv: str) -> cli_args.CliResult:
    return cli_args.run_cli(BROWSER_TEST_KIT_IMAGE_DIFF_SCRIPT, *argv, cwd=ROOT)


def test_identical_images_exit_zero() -> None:
    left, right = FIXTURES / "identical_a.png", FIXTURES / "identical_b.png"
    proc = run_image_diff(str(left), str(right))
    expected = GOLDEN["identical"]
    assert proc.returncode == expected["returncode"]
    assert proc.stdout.strip() == expected["stdout"]
    assert "changed=0" in proc.stdout
    assert "differs=False" in proc.stdout


def test_red_rect_diff_metrics() -> None:
    left, right = FIXTURES / "red_rect_a.png", FIXTURES / "red_rect_b.png"
    proc = run_image_diff(str(left), str(right))
    expected = GOLDEN["red_rect"]
    assert proc.returncode == expected["returncode"]
    assert proc.stdout.strip() == expected["stdout"]
    assert "changed=50" in proc.stdout
    assert "bbox=(20, 10, 30, 15)" in proc.stdout


def test_clip_excluding_rect_exit_zero() -> None:
    left, right = FIXTURES / "red_rect_a.png", FIXTURES / "red_rect_b.png"
    proc = run_image_diff(str(left), str(right), "--clip", "0,0,20,50")
    expected = GOLDEN["clip_exclude"]
    assert proc.returncode == expected["returncode"]
    assert proc.stdout.strip() == expected["stdout"]
    assert "changed=0" in proc.stdout


def test_viewport_width_scales_clip() -> None:
    left, right = FIXTURES / "viewport_a.png", FIXTURES / "viewport_b.png"
    proc = run_image_diff(
        str(left),
        str(right),
        "--clip",
        "0,0,390,60",
        "--viewport-width",
        "390",
    )
    expected = GOLDEN["viewport"]
    assert proc.returncode == expected["returncode"]
    assert proc.stdout.strip() == expected["stdout"]
    assert "changed=0" in proc.stdout


def test_tolerance_boundary() -> None:
    left, right = FIXTURES / "tolerance_a.png", FIXTURES / "tolerance_b.png"
    assert run_image_diff(str(left), str(right), "--tolerance", "5").returncode == GOLDEN["tol5"]["returncode"]
    assert run_image_diff(str(left), str(right), "--tolerance", "4").returncode == GOLDEN["tol4"]["returncode"]


def test_different_sizes_exit_one(tmp_path: Path) -> None:
    left, right = FIXTURES / "small_a.png", FIXTURES / "small_b.png"
    proc = run_image_diff(str(left), str(right))
    expected = GOLDEN["diff_size"]
    assert proc.returncode == expected["returncode"]
    assert proc.stdout.strip() == expected["stdout"]
    assert "same_size=False" in proc.stdout
    assert "size_a=(10, 10)" in proc.stdout
    assert "size_b=(11, 10)" in proc.stdout


def test_zip_member_success_and_missing(tmp_path: Path) -> None:
    archive = tmp_path / "evidence.zip"
    header_bytes = (FIXTURES / "zip_header.png").read_bytes()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("t/header.png", header_bytes)
    proc = run_image_diff(f"{archive}::t/header.png", f"{archive}::t/header.png")
    assert proc.returncode == 0
    missing = run_image_diff(f"{archive}::t/nope.png", f"{archive}::t/header.png")
    assert missing.returncode == 2
    assert "image_diff:" in missing.stderr


def test_nonexistent_file_exit_two(tmp_path: Path) -> None:
    proc = run_image_diff(str(tmp_path / "missing.png"), str(tmp_path / "also-missing.png"))
    assert proc.returncode == 2


def test_bad_zip_exit_two(tmp_path: Path) -> None:
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    proc = run_image_diff(f"{bad}::member.png", f"{bad}::member.png")
    assert proc.returncode == 2


@pytest.mark.parametrize(
    "clip",
    [
        "1,2,3",
        "a,b,c,d",
        "0,0,0,10",
        "0,0,10,-1",
    ],
)
def test_invalid_clip_exit_two(clip: str) -> None:
    left = FIXTURES / "square_20.png"
    proc = run_image_diff(str(left), str(left), "--clip", clip)
    assert proc.returncode == 2


def test_clip_out_of_bounds_exit_two() -> None:
    left = FIXTURES / "square_10.png"
    proc = run_image_diff(str(left), str(left), "--clip", "0,0,20,20")
    assert proc.returncode == 2
    assert "outside image bounds" in proc.stderr


def test_viewport_width_non_positive_exit_two() -> None:
    left = FIXTURES / "square_10.png"
    proc = run_image_diff(str(left), str(left), "--viewport-width", "0")
    assert proc.returncode == 2


def test_tolerance_out_of_range_exit_two() -> None:
    left = FIXTURES / "square_4.png"
    assert run_image_diff(str(left), str(left), "--tolerance", "256").returncode == 2
    assert run_image_diff(str(left), str(left), "--tolerance", "-1").returncode == 2


def test_missing_pillow_min_exit_two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    left = FIXTURES / "square_4.png"
    missing = tmp_path / "missing_pillow_min.py"
    monkeypatch.setattr(image_diff, "_PILLOW_MIN", missing)
    monkeypatch.setattr(image_diff, "_IMAGE_BACKEND", None)
    with pytest.raises(SystemExit) as error:
        image_diff.load(str(left))
    assert error.value.code == 2


def test_missing_pillow_min_cli_exit_two() -> None:
    left = FIXTURES / "square_4.png"
    code = textwrap.dedent(
        f"""
        import importlib.util
        import sys
        from pathlib import Path
        spec = importlib.util.spec_from_file_location("image_diff", {repr(str(BROWSER_TEST_KIT_IMAGE_DIFF_SCRIPT))})
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(mod)
        mod._PILLOW_MIN = Path({repr(str(ROOT / "missing-pillow-min.py"))})
        mod._IMAGE_BACKEND = None
        raise SystemExit(mod.main([{repr(str(left))}, {repr(str(left))}]))
        """
    )
    proc = cli_args.run_command(cli_args.Command((sys.executable, "-c", code)), cwd=ROOT)
    assert proc.returncode == 2
    assert "pillow_min" in proc.stderr


@pytest.mark.parametrize("flag,value", [
    ("--viewport-width", "nan"), ("--viewport-width", "inf"),
    ("--viewport-width", "-inf"), ("--clip", "nan,0,1,1"),
    ("--clip", "0,inf,1,1"), ("--clip", "0,0,inf,1"),
    ("--clip", "0,0,1,nan"), ("--clip", "1e308,0,1e308,1"),
])
def test_nonfinite_and_overflow_input_exit_two(flag, value):
    path = FIXTURES / "square_10.png"
    proc = run_image_diff(str(path), str(path), flag, value)
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr


def test_regular_file_over_limit_exit_two(monkeypatch):
    path = FIXTURES / "square_10.png"
    monkeypatch.setattr(image_diff, "MAX_INPUT_BYTES", 16)
    with pytest.raises(ValueError, match="size limit"):
        image_diff.load(str(path))


def test_compressed_zip_member_over_limit_exit_two(tmp_path, monkeypatch):
    archive = tmp_path / "compressed.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("huge.png", b"0" * 8192)
    monkeypatch.setattr(image_diff, "MAX_INPUT_BYTES", 1024)
    with pytest.raises(ValueError, match="size limit"):
        image_diff.load(f"{archive}::huge.png")


def test_normal_zip_and_file_within_limit(tmp_path):
    path = FIXTURES / "tiny.png"
    archive = tmp_path / "ok.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(path, "ok.png")
    assert run_image_diff(str(path), f"{archive}::ok.png").returncode == 0


def test_negative_clip_coordinate_exit_two():
    path = FIXTURES / "square_10.png"
    proc = run_image_diff(str(path), str(path), "--clip", "-1,0,5,5")
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize("channel", range(4), ids=["red", "green", "blue", "alpha"])
@pytest.mark.parametrize("tolerance,changed", [(4, 1), (5, 0), (6, 0)])
def test_each_rgba_channel_tolerance_metrics(channel, tolerance, changed):
    base = pillow_min.Image.new("RGBA", (2, 1), (100, 100, 100, 100))
    altered = base.copy()
    pixel = [100, 100, 100, 100]
    pixel[channel] += 5
    altered.putpixel((1, 0), tuple(pixel))
    result = image_diff.compare(base, altered, tolerance=tolerance)
    assert result["changed"] == changed
    assert result["ratio"] == changed / 2
    assert result["bbox"] == ((1, 0, 2, 1) if changed else None)
    assert result["max_delta"] == 5
    assert result["differs"] is bool(changed)


@pytest.mark.parametrize("in_zip", [False, True], ids=["file", "zip"])
def test_invalid_image_bytes_exit_two(tmp_path, in_zip):
    path = FIXTURES / "invalid.png"
    source = str(path)
    if in_zip:
        archive = tmp_path / "invalid.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(path, "invalid.png")
        source = f"{archive}::invalid.png"
    proc = run_image_diff(source, source)
    assert proc.returncode == 2
    assert "image_diff:" in proc.stderr
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize("version", [(3, 9), (3, 10)])
def test_unsupported_python_fails_before_backend(monkeypatch, capsys, version):
    monkeypatch.setattr(image_diff.sys, "version_info", version)
    with pytest.raises(SystemExit) as error:
        image_diff.load("does-not-exist.png")
    assert error.value.code == 2
    assert "Python >=3.11 is required" in capsys.readouterr().err


def test_vendored_pillow_min_matches_lock() -> None:
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    entry = next(
        e for e in lock["files"]
        if e["destination"] == "vendor/pillow_min/pillow_min.py"
    )
    data = PILLOW_MIN.read_bytes()
    import hashlib
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert entry["ref"] == "main"  # 🔁 own sources follow main

def _tiny_png(width, height, color):
    return pillow_min.Image.new("RGBA", (width, height), color)


def test_side_by_side_svg_puts_the_same_labels_on_both_panels():
    left = _tiny_png(200, 80, (255, 0, 0, 255))
    right = _tiny_png(200, 80, (0, 0, 255, 255))
    svg = image_diff.side_by_side_svg(left, right)
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="80"')
    assert svg.count("<image href=\"data:image/png;base64,") == 2
    assert 'x="0" y="0" width="200" height="80"/>' in svg
    assert 'x="200" y="0" width="200" height="80"/>' in svg
    assert ">前</text>" in svg and ">後</text>" in svg
    left_box = image_diff._panel_label_box(0, 0, 200, 80, "前", "top-left")
    right_box = image_diff._panel_label_box(200, 0, 200, 80, "後", "top-left")
    assert left_box[0] == right_box[0] - 200 and left_box[1] == right_box[1]
    assert f'x="{image_diff._svg_number(left_box[0])}" y="{image_diff._svg_number(left_box[1])}"' in svg
    for place in ("top-right", "bottom-left"):
        placed = image_diff.side_by_side_svg(left, right, position=place)
        box = image_diff._panel_label_box(0, 0, 200, 80, "前", place)
        assert f'x="{image_diff._svg_number(box[0])}" y="{image_diff._svg_number(box[1])}"' in placed
    english = image_diff.side_by_side_svg(left, right, left_label="on", right_label="off", position="bottom-right")
    assert ">on</text>" in english and ">off</text>" in english
    on_box = image_diff._panel_label_box(0, 0, 200, 80, "on", "bottom-right")
    off_box = image_diff._panel_label_box(200, 0, 200, 80, "off", "bottom-right")
    assert on_box[1] == off_box[1]
    assert 0 <= on_box[0] and on_box[0] + on_box[2] <= 200
    assert 200 <= off_box[0] and off_box[0] + off_box[2] <= 400
    assert f'x="{image_diff._svg_number(on_box[0])}" y="{image_diff._svg_number(on_box[1])}"' in english
    taller = image_diff.side_by_side_svg(_tiny_png(80, 64, (0, 0, 0, 255)), _tiny_png(96, 48, (255, 255, 255, 255)))
    assert 'width="176" height="64"' in taller
    assert 'x="0" y="0" width="80" height="64"/>' in taller
    assert 'x="80" y="0" width="96" height="48"/>' in taller
    hostile = image_diff.side_by_side_svg(left, right, left_label="a <b>", right_label="c")
    assert ">a &lt;b&gt;</text>" in hostile
    for kwargs in ({"left_label": ""}, {"left_label": " "}, {"left_label": "x" * 81}, {"left_label": 1},
                   {"left_label": "abc"},
                   {"right_label": ""}, {"right_label": None}, {"right_label": "x"},
                   {"position": "centre"}, {"position": "top"}):
        try:
            image_diff.side_by_side_svg(left, right, **kwargs)
        except ValueError:
            continue
        raise AssertionError(kwargs)
    for kwargs in ({"left_label": "a" + chr(10) + "b"}, {"left_label": "a" + chr(9) + "b"},
                   {"left_label": "ab\ufffe"}, {"left_label": "ab\uffff"}, {"left_label": "a\ud800b"}):
        try:
            image_diff.side_by_side_svg(left, right, **kwargs)
        except ValueError:
            continue
        raise AssertionError(kwargs)
    assert image_diff.check_label("\uF900") == "\uF900"
    assert image_diff.check_label("\U0001F600") == "\U0001F600"
    assert image_diff._char_em("W") == 1.13 and image_diff._char_em("m") == 1.13
    assert image_diff._char_em("w") == 1.13 and image_diff._char_em("M") == 1.13
    assert image_diff._char_em("I") == 0.4 and image_diff._char_em("i") == 0.4
    assert image_diff._char_em("l") == 0.4 and image_diff._char_em("j") == 0.4
    assert image_diff._char_em(".") == 0.4
    assert image_diff._char_em("f") == 0.5 and image_diff._char_em("t") == 0.5
    assert image_diff._char_em("r") == 0.5
    assert image_diff._char_em("b") == 0.72 and image_diff._char_em("o") == 0.72
    assert image_diff._char_em("A") == 0.85 and image_diff._char_em("H") == 0.85
    assert image_diff._char_em("J") == 0.62 and image_diff._char_em("*") == 0.62
    assert image_diff._char_em("\\") == 0.62 and image_diff._char_em("|") == 0.62
    assert image_diff._char_em("`") == 0.63
    assert image_diff._char_em("0") == 0.70 and image_diff._char_em("#") == 1.1
    assert image_diff._char_em("%") == 1.1
    assert image_diff._char_em(" ") == 0.4 and image_diff._char_em("\u00a0") == 0.4
    assert image_diff._char_em("-") == 0.42 and image_diff._char_em("/") == 0.42
    assert image_diff._char_em("(") == 0.46
    assert image_diff._char_em("✅") == 1.3 and image_diff._char_em("前") == 1.1
    assert image_diff._char_em("😀") == 1.3
    assert image_diff._char_em("ﾛ") == 0.6
    assert image_diff._char_em("\u0301") == 0.0 and image_diff._char_em("\u20dd") == 0.0
    assert image_diff._char_em("\u200b") == 0.0 and image_diff._char_em("\u200d") == 0.0
    assert image_diff._char_em("\ufe0f") == 0.0
    assert abs(image_diff._text_width("WWWWWWWWWW") - 16 * 1.13 * 10) < 1e-9
    assert abs(image_diff._text_width("mmmm") - 16 * 1.13 * 4) < 1e-9
    assert abs(image_diff._text_width("ill") - 16 * 0.4 * 3) < 1e-9
    assert abs(image_diff._text_width("off") - 16 * (0.72 + 0.5 + 0.5)) < 1e-9
    assert abs(image_diff._text_width("DARK MODE") - 16 * (0.85 * 7 + 0.4 + 1.13)) < 1e-9
    assert abs(image_diff._text_width("100%") - 16 * (0.70 * 3 + 1.1)) < 1e-9
    assert abs(image_diff._text_width("UI") - 16 * (0.85 + 0.4)) < 1e-9
    assert abs(image_diff._text_width("ID") - 16 * (0.4 + 0.85)) < 1e-9
    assert abs(image_diff._text_width("C:\\tmp") - 16 * (0.85 + 0.4 + 0.62 + 0.5 + 1.13 + 0.72)) < 1e-9
    assert abs(image_diff._text_width("Wi-Fi") - 16 * (1.13 + 0.4 + 0.42 + 0.85 + 0.4)) < 1e-9
    assert abs(image_diff._text_width("on/off") - 16 * (0.72 * 2 + 0.42 + 0.72 + 0.5 + 0.5)) < 1e-9
    assert abs(image_diff._text_width("`ok`") - 16 * (0.63 + 0.72 + 0.72 + 0.63)) < 1e-9
    assert abs(image_diff._text_width("ﾛｸﾞｲﾝ") - 16 * 0.6 * 5) < 1e-9
    assert image_diff._text_width("e\u0301") == image_diff._text_width("e")
    assert image_diff._text_width("A\u20dd") == image_diff._text_width("A")
    assert image_diff._text_width("a\u200bb") == image_diff._text_width("ab")
    assert image_diff._text_width("\u200b前") == image_diff._text_width("前")
    assert image_diff._text_width("✅\ufe0f") == 16 * 1.3
    family = "👨‍👩‍👧"
    # widest case: three people, ZWJ is not collapsed
    assert image_diff._text_width(family) == 16 * 1.3 * 3
    assert image_diff._text_width("A\u200d") == image_diff._text_width("A")
    assert image_diff._text_width("👍🏽") == 16 * 1.3 * 2
    assert image_diff._text_width("🇯🇵") == 16 * 1.3 * 2
    assert image_diff._text_width("1️⃣") == 16 * 1.3
    # 24-letter English labels fit a 390 px phone panel (pill stays inside).
    phone = _tiny_png(390, 80, (0, 128, 0, 255))
    phone_svg = image_diff.side_by_side_svg(
        phone, phone, left_label="Before redesign (mobile)", right_label="After: new checkout flow"
    )
    before_box = image_diff._panel_label_box(0, 0, 390, 80, "Before redesign (mobile)", "top-left")
    after_box = image_diff._panel_label_box(390, 0, 390, 80, "After: new checkout flow", "top-left")
    assert before_box[2] <= 390 and after_box[2] <= 390
    assert ">Before redesign (mobile)</text>" in phone_svg
    assert ">After: new checkout flow</text>" in phone_svg
    wide_panels = _tiny_png(400, 80, (255, 0, 0, 255))
    fitted = image_diff.side_by_side_svg(wide_panels, wide_panels, left_label="DARK MODE", right_label="✅")
    assert "lengthAdjust" not in fitted and "textLength" not in fitted
    assert 'text-anchor="middle"' in fitted
    assert ">DARK MODE</text>" in fitted and ">✅</text>" in fitted
    dark_box = image_diff._panel_label_box(0, 0, 400, 80, "DARK MODE", "top-left")
    assert f'x="{image_diff._svg_number(dark_box[0] + dark_box[2] / 2)}"' in fitted
    for size in ((0, 10), (10, 0)):
        try:
            image_diff._panel_label_box(0, 0, *size, "前", "top-left")
        except ValueError:
            continue
        raise AssertionError(size)
    try:
        image_diff._panel_label_box(0, 0, 8, 8, "前", "bottom-right")
    except ValueError as err:
        assert "does not fit the panel" in str(err)
    else:
        raise AssertionError("cramped panel")
    # 30 wide CJK letters are 544 px at 1.1 em: they would overlap the other panel on a 390 px screenshot.
    wide = _tiny_png(390, 80, (0, 128, 0, 255))
    try:
        image_diff.side_by_side_svg(wide, wide, left_label="あ" * 30)
    except ValueError as err:
        assert "does not fit the panel" in str(err)
    else:
        raise AssertionError("wide label")
    try:
        image_diff._panel_label_box(0, 0, 40, 20, "前", "top-left")
    except ValueError as err:
        assert "does not fit the panel" in str(err)
    else:
        raise AssertionError("short panel")
    class Fake:
        size = (0, 10)
        def to_base64(self, data_uri=True):
            raise AssertionError("should not encode")
    try:
        image_diff.side_by_side_svg(Fake(), _tiny_png(80, 48, (0, 0, 0, 255)))
    except ValueError:
        pass
    else:
        raise AssertionError("zero-size image")


def test_help_is_the_first_paragraph(capsys):
    try:
        image_diff.main(["--help"])
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("help")
    out = capsys.readouterr().out
    # argparse wraps the first paragraph; later docstring sections must stay out of --help.
    assert "Compare two images (files or zip members) and print one line: size, changed" in out
    assert "pixels, bbox, max delta." in out
    assert "Needs Python" not in out
    assert "Source forms:" not in out


def test_compose_cli_writes_the_labeled_still_and_skips_the_numeric_diff(tmp_path: Path, capsys) -> None:
    left, right = FIXTURES / "identical_a.png", FIXTURES / "identical_b.png"
    out = tmp_path / "before-after.svg"
    assert image_diff.main([str(left), str(right), "--compose", str(out)]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    svg = out.read_text(encoding="utf-8")
    assert ">前</text>" in svg and ">後</text>" in svg
    custom = tmp_path / "on-off.svg"
    assert image_diff.main([str(left), str(right), "--compose", str(custom),
                            "--left-label", "on", "--right-label", "off", "--label-at", "top-right"]) == 0
    assert ">on</text>" in custom.read_text(encoding="utf-8") and ">off</text>" in custom.read_text(encoding="utf-8")
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "x.svg"), "--clip", "0,0,1,1"]) == 2
    assert "does not take a clip" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "y.svg"), "--left-label", ""]) == 2
    assert "left-label" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "z.svg"), "--tolerance", "1"]) == 2
    assert "does not take a clip" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "w.svg"), "--viewport-width", "390"]) == 2
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path)]) == 2
    capsys.readouterr()
    assert image_diff.main([str(left), str(right), "--tolerance", "256"]) == 2
    assert "tolerance must be between 0 and 255" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right)]) == 0
    assert "changed=0" in capsys.readouterr().out
    proc = run_image_diff(str(left), str(right), "--compose", str(tmp_path / "cli.svg"))
    assert proc.returncode == 0, proc.stderr
    assert ">前</text>" in (tmp_path / "cli.svg").read_text(encoding="utf-8")
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "ctrl.svg"),
                            "--left-label", "ab" + chr(1) + "c"]) == 2
    assert "left-label" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "wide.svg"),
                            "--left-label", "あ" * 30]) == 2
    assert "does not fit the panel" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "nonchar.svg"),
                            "--left-label", "ab\ufffe"]) == 2
    assert "left-label" in capsys.readouterr().err
    assert image_diff.main([str(left), str(right), "--compose", str(tmp_path / "surrogate.svg"),
                            "--left-label", "a\ud800b"]) == 2
    assert "left-label" in capsys.readouterr().err


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_compose_label_ink_stays_inside_the_pill(browser_name):
    from playwright.sync_api import sync_playwright

    left = _tiny_png(400, 80, (200, 0, 0, 255))
    right = _tiny_png(400, 80, (0, 0, 200, 255))
    samples = (
        "OFF",
        "BEFORE",
        "ﾛｸﾞｲﾝ",
        "100%",
        "DARK MODE",
        "✅",
        "日本語",
        "ill",
        "Wi-Fi",
        "off",
        "After",
        "mmmm",
        "WWWW",
        "Before redesign (mobile)",
        "After: new checkout flow",
        "UI",
        "ID",
        "C:\\tmp",
        "v1.2.0",
        "on/off",
        "`ok`",
        "👍🏽",
        "🇯🇵",
        "1️⃣",
        "👨‍👩‍👧",
    )
    latin = {
        "ill",
        "Wi-Fi",
        "off",
        "After",
        "DARK MODE",
        "mmmm",
        "WWWW",
        "Before redesign (mobile)",
        "After: new checkout flow",
        "OFF",
        "BEFORE",
        "100%",
        "UI",
        "ID",
        "C:\\tmp",
        "v1.2.0",
        "on/off",
        "`ok`",
    }
    parts = []
    for label in samples:
        parts.append(image_diff.side_by_side_svg(left, right, left_label=label, right_label="後"))
    html = "<!doctype html><meta charset=utf-8><body style='margin:0;background:#fff'>" + "".join(parts) + "</body>"
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        page = browser.new_page(viewport={"width": 900, "height": 2200})
        page.set_content(html, wait_until="load")
        page.evaluate("() => document.fonts && document.fonts.ready")
        measured = page.evaluate(
            """() => [...document.querySelectorAll('svg')].flatMap((svg) => {
                const rects = [...svg.querySelectorAll('rect')];
                const texts = [...svg.querySelectorAll('text')];
                return texts.map((text, i) => {
                    const tb = text.getBBox();
                    const pb = rects[i].getBBox();
                    const advance = text.getComputedTextLength();
                    return {
                        label: text.textContent,
                        left: tb.x - pb.x,
                        right: pb.x + pb.width - (tb.x + tb.width),
                        top: tb.y - pb.y,
                        bottom: pb.y + pb.height - (tb.y + tb.height),
                        measured: Math.max(tb.width, advance),
                    };
                });
            })"""
        )
        browser.close()
    assert measured, "no labels"
    unmeasurable = []
    for row in measured:
        for side in ("left", "right", "top", "bottom"):
            assert row[side] >= -0.05, (browser_name, row)
        assert abs(row["left"] - row["right"]) <= 3, (browser_name, row)
        if row["label"] == "後":
            continue
        if row["measured"] <= 0:
            unmeasurable.append(row["label"])
            continue
        estimated = image_diff._text_width(row["label"])
        assert estimated >= row["measured"] - 0.05, (browser_name, row, estimated)
        if row["label"] in latin:
            assert estimated <= row["measured"] * 1.5 + 0.05, (browser_name, row, estimated)
    if unmeasurable:
        pytest.skip("could not measure ink width for: " + ", ".join(unmeasurable))


@pytest.mark.browser
def test_layout_checkpoint_reports_and_marks_the_overlap(tmp_path):
    demo = Path(os.environ.get("BTK_LAYOUT_DEMO_DIR", tmp_path)).resolve()
    demo.mkdir(parents=True, exist_ok=True)
    (demo / "index.html").write_text(
        '<style>button{position:fixed;top:30px;width:80px;height:40px}#a{left:20px}#b{left:80px}</style>'
        '<button id=a>A</button><button id=b>B</button>', encoding="utf-8")
    steps = [{"layout": ["#a", "#b", "#missing", "button"]},
             {"eval": """() => {
                 if (document.querySelector('[data-btk-frame=once]')) throw Error('stale intersection');
                 document.querySelector('#b').style.left = '100px';
             }"""}, {"layout": ["#a", "#b"]}]
    out = demo / "layout.gif"
    assert eg.main([str(out), "--serve", str(demo), "--plan",
                    str(_plan(demo, [{"url": "/index.html", "steps": steps}]))]) == 1
    shot, = json.loads(out.with_suffix(".json").read_text())["shots"]
    failed, passed = shot["layout_checks"]
    assert failed["overlaps"] == [{"selectors": ["#a", "#b"], "x": 80, "y": 30, "width": 20, "height": 40}]
    assert failed["unmatched"] == [{"selector": "#missing", "count": 0}, {"selector": "button", "count": 2}]
    assert passed["step"] == 3 and passed["ok"] and shot["status"] == "fail"
    assert len(gif_blocks(out.read_bytes())["frames"]) >= 3


@pytest.mark.browser
@pytest.mark.parametrize("with_pswb", [False, True], ids=["stills-only", "gif-and-stills"])
def test_layout_stills_keep_diagnostics_and_frame_step_order(tmp_path, monkeypatch, with_pswb):
    if with_pswb:
        pytest.importorskip("pysaiyanweboo")
    else:
        monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)
    (tmp_path / "index.html").write_text(
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>button{position:fixed;top:32px;width:96px;height:48px}#a{left:16px}#b{left:64px}</style>'
        '<button id=a>A</button><button id=b>B</button>', encoding="utf-8")
    steps = [{"layout": ["#a", "#b"]}, {"frame": "#b"},
             {"eval": "() => { document.querySelector('#b').style.left = '200px'; }"},
             {"layout": {"selectors": ["#a", "#b"], "duration_ms": 64}}]
    plan = _plan(tmp_path, [{"label": "Layout", "url": "/index.html", "viewport": "392x320", "steps": steps}])
    out, stills = tmp_path / "layout.gif", tmp_path / "stills"
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan),
                    "--stills", str(stills), "--sha", "e" * 40]) == 1
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert (receipt["gif"] is not None) == with_pswb and out.is_file() == with_pswb
    measured, recovered = receipt["shots"][0]["layout_checks"]
    assert "occluded:#a" in measured["failed"] and recovered["ok"]
    assert receipt["stills"]["stage"] == "failed"
    saved = receipt["stills"]["files"]
    assert [row["what"] for row in saved] == ["page", "layout", "#b", "layout"]
    assert [row["file"] for row in saved] == [
        "01-layout-392x320-00-page.png", "01-layout-392x320-01-layout.png",
        "01-layout-392x320-02-b.png", "01-layout-392x320-03-layout.png"]
    pngs = [(stills / row["file"]).read_bytes() for row in saved]
    assert all(png.startswith(b"\x89PNG\r\n\x1a\n") for png in pngs)
    assert pngs[0] != pngs[1]  # The stored checkpoint contains the diagnostic marks.
    assert pngs[1] != pngs[2]  # A following frame step has its own image and name.


@pytest.mark.browser
def test_layout_evidence_clears_old_marks_and_retains_cleanup_failure(monkeypatch):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 392, "height": 320})
        page.set_content(
            '<svg id=target width=96 height=48 style="position:fixed;top:32px;left:16px">'
            '<rect width=96 height=48 fill="#ddd"/></svg>'
            '<div id=blocker style="position:fixed;top:32px;left:16px;width:20px;height:48px;background:#aaa"></div>')
        eg.draw_frame(page, eg.check_step({"frame": {"selector": "#target", "keep": True}})["frame"])
        selector = "svg:not([data-btk-frame=keep])"  # A stale one-shot mark would make this ambiguous.
        failed, _ = eg.layout_evidence(page, [selector], duration_ms=64)
        assert "occluded:" + selector in failed["failed"]
        assert page.locator("[data-btk-frame=once]").count() == 1
        assert page.locator("[data-btk-frame=keep]").count() == 1
        page.evaluate("() => { document.querySelector('#blocker').style.left = '200px'; }")
        recovered, _ = eg.layout_evidence(page, [selector], duration_ms=64)
        assert recovered["ok"]
        assert page.locator("[data-btk-frame=once]").count() == 0
        assert page.locator("[data-btk-frame=keep]").count() == 1

        def cleanup_failure(*args, **kwargs):
            raise RuntimeError("diagnostic cleanup failed")

        monkeypatch.setattr(eg, "clear_frame", cleanup_failure)
        page.evaluate("() => { document.querySelector('#blocker').style.left = '16px'; }")
        measured, caption = eg.layout_evidence(page, [selector], duration_ms=64)
        assert measured["complete"] and measured["frames"] > 0
        assert "occluded:" + selector in measured["failed"] and "annotation_failed" in measured["failed"]
        assert measured["events"][0]["occlusions"] and not measured["ok"]
        assert measured["annotation"] == "failed" and "cleanup failed" in measured["annotation_error"]
        assert caption.startswith("layout: annotation_failed")
        browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("failure_hook", ["draw_marks", "clear_frame"])
def test_layout_keeps_measured_failures_when_annotations_fail_and_marks_unrun_steps(tmp_path, monkeypatch, failure_hook):
    (tmp_path / "index.html").write_text(
        '<button id=a>A</button><button id=b style="position:absolute;left:12px;top:8px">B</button>',
        encoding="utf-8")

    def detached(*args, **kwargs):
        raise RuntimeError("annotation context detached")

    monkeypatch.setattr(eg, failure_hook, detached)
    out = tmp_path / "annotation-failure.gif"
    plan = [{"url": "/index.html", "steps": [{"layout": ["#a", "#b"]}]},
            {"url": "/index.html", "steps": [{"eval": "() => { throw Error('stop before layout'); }"},
                                               {"layout": {"selectors": ["#a"], "duration_ms": 32}}]}]
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(_plan(tmp_path, plan)),
                    "--stills", str(tmp_path / "stills")]) == 1
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    measured, unrun = [shot["layout_checks"][0] for shot in receipt["shots"]]
    assert measured["complete"] and measured["frames"] > 0
    assert "overlap:#a:#b" in measured["failed"] and "annotation_failed" in measured["failed"]
    assert measured["overlaps"] and measured["events"] and "not_run" not in measured["failed"]
    assert measured["annotation"] == "failed" and "context detached" in measured["annotation_error"]
    assert unrun["failed"] == ["not_run"] and unrun["selectors"] == ["#a"]
    assert unrun["frames"] == 0 and not unrun["complete"]
    assert receipt["summary"] == {"pass": 0, "fail": 2} and out.is_file()
    assert [row["what"] for row in receipt["stills"]["files"]] == ["page", "layout", "page"]


@pytest.mark.browser
def test_layout_records_recovered_100ms_overlap(tmp_path):
    # A saved HTML + plan must reproduce the negative case without monkeypatching
    # the runner. Keep it with the CI evidence so the receipt can be replayed.
    demo = Path(os.environ.get("BTK_LAYOUT_DEMO_DIR", tmp_path)).resolve() / "pulse"
    demo.mkdir(parents=True, exist_ok=True)
    for name in ("layout-pulse.html", "layout-pulse-plan.json"):
        (demo / name).write_bytes((ROOT / "fixtures" / name).read_bytes())
    out = demo / "pulse.gif"
    assert eg.main([str(out), "--serve", str(demo), "--plan", str(demo / "layout-pulse-plan.json"),
                    "--width", "392", "--height", "848", "--max-frames", "1"]) == 1
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    shot, = receipt["shots"]
    pulse, recovered = shot["layout_checks"]
    events = {event["reason"]: event for event in pulse["events"]}
    assert set(events) == {"shift:#b", "occluded:#a", "overlap:#a:#b"}
    blocked = events["occluded:#a"]["occlusions"][0]["blocked"]
    assert len(blocked) == 2 and all(p["blocker"] == "#b" for p in blocked)
    assert all(1 < e["frame"] <= e["last_frame"] < pulse["frames"] for e in events.values())
    assert all(0 < e["elapsed_ms"] <= e["last_elapsed_ms"] < pulse["elapsed_ms"] for e in events.values())
    assert all(0 < e["affected_frames"] <= e["last_frame"] - e["frame"] + 1 for e in events.values())
    assert pulse["complete"] and pulse["sampled_ms"] >= 350 and pulse["max_frame_gap_ms"] < 100
    assert recovered["ok"] and shot["status"] == "fail"
    assert len(shot["errors"]) == 3 and all(error.startswith("layout step 2:") for error in shot["errors"])
    assert shot["viewport"] == "390x844" and receipt["canvas"] == "392x880"
    assert receipt["encoder"]["module"] == "PySaiyanWeBoo gif.js"
    gif = gif_blocks(out.read_bytes())
    assert gif["size"] == (392, 880) and all(n % 8 == 0 for n in gif["size"])
    assert len(gif["frames"]) == receipt["frames"] == 5  # diagnostic checkpoints survive the burst-frame budget

    # Read the actual encoded GIF with Chromium's native decoder. The historical
    # red marks must be present at the recorded blocked points, absent initially.
    # This tests the shared PSWB composition path without adding Pillow.
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        executable = receipt["executable"]["path"]
        browser = pw.chromium.launch(**({"executable_path": executable} if executable else {}))
        page = browser.new_page()
        page.route("https://localhost/**", lambda route: route.fulfill(body="<!doctype html>"))
        page.goto("https://localhost/")
        red = page.evaluate("""async ({gif, blocked}) => {
            const bytes = Uint8Array.from(atob(gif), c => c.charCodeAt(0));
            const decoder = new ImageDecoder({data: bytes, type: 'image/gif'});
            const counts = [];
            const scale = Math.min(392 / 390, 848 / 844);
            for (const frameIndex of [0, 2]) {
                const {image} = await decoder.decode({frameIndex});
                const canvas = document.createElement('canvas');
                canvas.width = 392; canvas.height = 880;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(image, 0, 0);
                counts.push(blocked.map(point => {
                    const x = (392 - Math.round(390 * scale)) / 2 + point.x * scale;
                    const y = 32 + (848 - Math.round(844 * scale)) / 2 + point.y * scale;
                    const data = ctx.getImageData(Math.floor(x) - 8, Math.floor(y) - 8, 16, 16).data;
                    let found = 0;
                    for (let n = 0; n < data.length; n += 4)
                        if (data[n] > 150 && data[n + 1] < 120 && data[n + 2] < 120) found++;
                    return found;
                }));
                image.close();
            }
            decoder.close();
            return counts;
        }""", {"gif": __import__("base64").b64encode(out.read_bytes()).decode(), "blocked": blocked})
        browser.close()
    assert red[0] == [0, 0] and all(count > 8 for count in red[1]), red


@pytest.mark.parametrize("width,height", [(0, 480), (-8, 480), (390, 480), (65536, 480),
                                         (720, 0), (720, -8), (720, 481), (720, 65504),
                                         (True, 480), (720.0, 480)])
def test_record_rejects_invalid_gif_dimensions_before_browser_use(tmp_path, width, height):
    with pytest.raises(ValueError):
        eg.record(tmp_path / "invalid.gif", [], width=width, height=height)
    assert not (tmp_path / "invalid.gif").exists()


@pytest.mark.parametrize("width,height", [(0, 480), (-8, 480), (390, 480), (65536, 480), (720, 65504)])
def test_cli_rejects_invalid_gif_dimensions(tmp_path, width, height):
    with pytest.raises(SystemExit, match="2"):
        eg.main([str(tmp_path / "invalid.gif"), "--shot", "layout|/index.html|390x844",
                 "--width", str(width), "--height", str(height)])
    assert not (tmp_path / "invalid.gif").exists()
