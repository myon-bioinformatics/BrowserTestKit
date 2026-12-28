"""Evidence: btk events and evidence commands, the board, GIFs, JSONL digests, the pytest plugin and image diffs."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import struct
import subprocess
import sys
import textwrap
import zipfile
import zlib
from pathlib import Path

import pytest

from btk import serve_static
from btklib.vendor_sources import cli_args
from btklib import btk_events
from btklib import evidence_board
from btklib.json_structure import parse_toon
from btklib.xml_structure import parse_xml_element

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
    assert btk.png_dimensions(png(390, 844)) == (390, 844)

def test_rejects_non_png() -> None:
    with pytest.raises(ValueError):
        btk.png_dimensions(b"not an image")

def test_rejects_wrong_ihdr_length() -> None:
    data = btk.PNG_SIGNATURE + struct.pack(">I", 12) + b"IHDR" + b"x" * 32 + b"IEND" + b"xxxx"
    with pytest.raises(ValueError, match="IHDR"):
        btk.png_dimensions(data)

def test_rejects_missing_iend() -> None:
    with pytest.raises(ValueError, match="IEND"):
        btk.png_dimensions(png()[:-12])


@pytest.mark.parametrize("mutation,reason", [
    ("crc-ihdr", "CRC"), ("crc-idat", "CRC"), ("crc-iend", "CRC"),
    ("missing-idat", "IDAT"), ("duplicate-ihdr", "IHDR"),
    ("trailing", "IEND"), ("truncated", "truncated"),
])
def test_png_structure_rejects_corruption(mutation, reason):
    data = png()
    if mutation.startswith("crc-"):
        index = {"crc-ihdr": 29, "crc-idat": -13, "crc-iend": -1}[mutation]
        damaged = bytearray(data)
        damaged[index] ^= 1
        damaged = bytes(damaged)
    elif mutation == "missing-idat":
        damaged = data[:33] + data[-12:]
    elif mutation == "duplicate-ihdr":
        damaged = data[:33] + data[8:]
    elif mutation == "trailing":
        damaged = data + b"trailing"
    else:
        damaged = data[:-1]
    with pytest.raises(ValueError, match=reason):
        btk.png_dimensions(damaged)
    assert btk.png_dimensions(data) == (1, 1)


@pytest.mark.parametrize("engine", ["playwright", "stagehand"])
def test_record_screenshot_preserves_existing_consumer_contract(tmp_path, engine):
    image = tmp_path / "nested" / "capture.png"
    image.parent.mkdir()
    data = png()
    image.write_bytes(data)
    expected = {
        "schema": "browser-screenshot-evidence/1", "engine": engine,
        "run_id": "123", "head_sha": "a" * 40, "screenshot": "nested/capture.png",
        "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
    }
    assert btk.record_screenshot(engine, image, tmp_path, run_id="123", head_sha="a" * 40) == expected
    assert image.read_bytes() == data
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")) == ["nested", "nested/capture.png"]


@pytest.mark.parametrize("changes", [
    {"engine": "unknown"}, {"run_id": ""}, {"run_id": " "},
    {"head_sha": "a" * 39}, {"head_sha": "A" * 40},
])
def test_record_screenshot_rejects_invalid_identity(tmp_path, changes):
    image = tmp_path / "capture.png"
    image.write_bytes(png())
    args = {"engine": "playwright", "run_id": "123", "head_sha": "a" * 40}
    args.update(changes)
    with pytest.raises(ValueError):
        btk.record_screenshot(screenshot=image, root=tmp_path, **args)


def test_record_screenshot_rejects_corrupt_and_outside_files(tmp_path):
    root = tmp_path / "evidence"
    root.mkdir()
    original = png()
    outside = tmp_path / "outside.png"
    outside.write_bytes(original)
    alias = root / "alias.png"
    alias.symlink_to(outside)
    wrong = root / "wrong.txt"
    wrong.write_bytes(original)
    bad = root / "damaged.png"
    damaged = original[:29] + bytes([original[29] ^ 1]) + original[30:]
    bad.write_bytes(damaged)
    for path in (outside, alias, wrong):
        with pytest.raises(ValueError, match="within the evidence root"):
            btk.record_screenshot("playwright", path, root, run_id="123", head_sha="a" * 40)
    with pytest.raises(ValueError, match="CRC"):
        btk.record_screenshot("playwright", bad, root, run_id="123", head_sha="a" * 40)
    assert outside.read_bytes() == original
    assert bad.read_bytes() == damaged


def test_check_png_cli_prints_dimensions(tmp_path):
    data = png(390, 844)
    (tmp_path / "a.png").write_bytes(data)
    done = cli_args.run_cli(BTK, "check-png", tmp_path / "a.png", python_options=("-S",))
    assert done.returncode == 0 and done.stdout.strip().endswith(f": png 390x844 {len(data)} bytes")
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


def node_evidence(root: Path, project: str, *, attempt: str = "", image_bytes: bytes | None = None, **extra) -> Path:
    directory = root / f"smoke-shared-fixture-{project}{attempt}"
    directory.mkdir(parents=True)
    (directory / "evidence.png").write_bytes(png(390, 844) if image_bytes is None else image_bytes)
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
    node_evidence(tmp_path, "chromium", attempt="-retry2", image_bytes=b"not a png")
    _, _, problems = run(tmp_path, "**/evidence.json", ["chromium"])
    assert len(problems) == 1 and "retry2" in problems[0] and "not a valid PNG header" in problems[0]


def test_complete_record_without_its_png_fails(tmp_path: Path) -> None:
    directory = node_evidence(tmp_path, "firefox")
    (directory / "evidence.png").unlink()
    _, _, problems = run(tmp_path, "**/evidence.json", ["firefox"])
    assert "evidence.png for firefox" in problems[0]
    assert problems[1] == "missing complete evidence for project(s): firefox"


def test_python_layout_failure_records_do_not_count(tmp_path: Path) -> None:
    (tmp_path / "webkit-desktop.png").write_bytes(png(1280, 720))
    (tmp_path / "webkit-desktop.json").write_text(json.dumps({
        "runtime": "python", "project": "webkit-desktop", "stage": "complete", "artifact": "webkit-desktop.png",
        "width": 1280, "height": 720}), encoding="utf-8")
    (tmp_path / "firefox-mobile.json").write_text(json.dumps({
        "runtime": "python", "project": "firefox-mobile", "stage": "navigate", "error": "TimeoutError"}),
        encoding="utf-8")
    (tmp_path / "firefox-mobile-failure.png").write_bytes(png(390, 844))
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
            + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff\0\0\xff" * width) * height))
            + chunk(b"IEND", b""))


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


@pytest.mark.parametrize("change", ["missing", "duplicate", "hash", "size", "bool-size", "width", "corrupt", "zero", "crc", "missing-idat", "trailing", "escape", "absolute", "symlink"])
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
    elif change in {"corrupt", "zero", "crc", "missing-idat", "trailing"}:
        original = (directory / FILES[0]).read_bytes()
        data = {
            "corrupt": b"broken", "zero": png(width=0),
            "crc": original[:29] + bytes([original[29] ^ 1]) + original[30:],
            "missing-idat": original[:33] + original[-12:],
            "trailing": original + b"trailing",
        }[change]
        (directory / FILES[0]).write_bytes(data)
        # A matching hash describes these bytes, but cannot certify PNG structure.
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
    monkeypatch.setitem(sys.modules, "pswlib.gif", None)
    with pytest.raises(RuntimeError, match="pointer steps"):
        eg.record(tmp_path / "test.gif", shots, stills=tmp_path / "stills")


def test_pointer_action_validation():
    for action, preset in (("hover", "auto"), ("click", "finger"), ("tap", "finger")):
        assert eg.check_step({"pointer": {"selector": "#save", "action": action}}) == {
            "pointer": {"selector": "#save", "action": action, "preset": preset}}
    with pytest.raises(ValueError, match="auto requires"):
        eg.check_step({"pointer": {"selector": "#save", "preset": "auto"}})
    for action in ("hover", "click", "tap"):
        for preset in ("auto", "arrow", "finger"):
            pointer = {"selector": "#save", "action": action, "preset": preset}
            assert eg.check_step({"pointer": pointer}) == {"pointer": pointer}
    for action in ("", "eval", "drag", True, None, [], {}):
        with pytest.raises(ValueError, match="pointer: action"):
            eg.check_step({"pointer": {"selector": "#save", "action": action}})


@pytest.mark.parametrize(("cursor", "keyword"), [
    ("help", "help"), ("pointer", "pointer"), ("text", "text"), ("not-allowed", "not-allowed"),
    ("auto", "auto"), ("crosshair", "crosshair"), ('url("secret.png"), help', "help"),
    ('url("data:image/png;base64,abc=="),  pointer', "pointer"), (None, "unknown"),
    ("not a keyword", "unknown"),
])
def test_observed_pointer_asset(cursor, keyword):
    event = {"cursor": cursor, "position": {"x": 0.25, "y": 0.5}}
    pointer = {"selector": "#save", "action": "hover", "preset": "auto"}
    assert eg.observed_pointer_asset(pointer, event) == {
        "preset": "callout", "label": f"hover: {keyword}", "x": 0.25, "y": 0.5}
    assert eg.observed_pointer_asset({**pointer, "preset": "arrow"}, event) == {
        "preset": "arrow", "x": 0.25, "y": 0.5}


def _mounted_hud_states(monkeypatch):
    """Inspect the exact arguments passed to the real renderer, without repeating input."""
    states = []
    mount = eg.input_hud.hud_mount_js

    def capture(state):
        states.append(state)
        return mount(state)

    monkeypatch.setattr(eg.input_hud, "hud_mount_js", capture)
    return states


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_native_pointer_action_observes_real_button_reaction(tmp_path, browser_name, monkeypatch):
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text(
        """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
        <style>body{margin:0}button{margin:60px;width:100px;height:48px;cursor:pointer}
        button:hover{background:lime}button:active{background:orange}
        button[aria-pressed=true]{background:blue;color:white}</style>
        <button id=save aria-pressed=false>保存</button><output id=result>0</output>
        <script>save.addEventListener('click', e => {
            if (e.isTrusted) { save.setAttribute('aria-pressed', 'true'); result.textContent = '1'; }
        });</script>""", encoding="utf-8")
    # The capture pipeline keeps the unmodified screenshot; only GIF metadata
    # contains the actual pointer position and preset.
    original_send = eg.send
    def inspect(kernel, items, transfer):
        assert items[1]["pointer"]["preset"] == "arrow"
        assert items[2]["pointer"]["preset"] == "finger"
        assert "pointer" not in items[3]
        original_send(kernel, items, transfer)
    monkeypatch.setattr(eg, "send", inspect)
    states = _mounted_hud_states(monkeypatch)
    for width, height, action in ((1280, 800, "click"), (320, 640, "tap")):
        if action == "tap" and browser_name == "firefox":
            # Firefox Playwright mobile emulation is not supported by the recorder.
            continue
        states.clear()
        steps = [
            {"pointer": "#save"},
            {"pointer": {"selector": "#save", "action": action}},
            {"eval": "(() => {if (result.textContent !== '1' || save.getAttribute('aria-pressed') !== 'true') throw Error('button did not react');})()"},
        ]
        out = tmp_path / f"{width}.gif"
        raw = [{"url": "/index.html", "viewport": f"{width}x{height}", "steps": steps}]
        assert eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path),
                        "--input-hud", "--width", "480", "--height", "480", "--plan", str(_plan(tmp_path, raw))]) == 0
        receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        (observed,) = receipt["shots"][0]["pointer_actions"]
        assert observed["step"] == 2 and observed["action"] == action and observed["status"] == "observed"
        assert observed["marker"]["preset"] == "finger"
        down = next(e for e in observed["events"] if e["event"] == "pointerdown")
        click = next(e for e in observed["events"] if e["event"] == "click")
        assert down["input"] == ("touch" if action == "tap" else "mouse")
        assert click["target"] == "button" and click["cursor"] == "pointer"
        assert 0 < click["position"]["x"] < 1 and 0 < click["position"]["y"] < 1
        annotation, contact, reaction = states
        assert [s["hit_test"]["status"] for s in states] == [None, "hit", None]
        assert annotation["mouse"]["cursor"] == reaction["mouse"]["cursor"] == "unknown"
        assert contact["hit_test"]["actual"] == click["target"]
        assert contact["toast"]["status"] == reaction["toast"]["status"] == "ok"
        if action == "tap":
            assert [e["event"] for e in observed["events"]] == ["pointerdown", "pointerup", "click"]
            up = observed["events"][1]
            assert up["input"] == "touch" and up["pointer_id"] == down["pointer_id"]
            assert up["same_target"] and up["target"] == "button" and up["cursor"] == "pointer"
            assert contact["touch"]["points"] == [{"id": up["pointer_id"], "norm_x": up["position"]["x"],
                                                   "norm_y": up["position"]["y"]}]
            assert contact["mouse"]["cursor"] == "unknown"
        else:
            assert contact["mouse"]["cursor"] == click["cursor"]
            assert contact["mouse"]["x"] == click["client"]["x"]
        assert receipt["plan"] == raw


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_native_pointer_hover_and_navigation_are_distinguished(tmp_path, browser_name, monkeypatch):
    pswb = pytest.importorskip("pysaiyanweboo")
    monkeypatch.delattr(pswb, "gif_recorder_document", raising=False)
    (tmp_path / "index.html").write_text(
        """<!doctype html><meta charset=utf-8><style>a{display:block;margin:80px;width:100px;height:48px;cursor:default}
        a:hover{background:lime;cursor:help}</style><a id=next href="/next.html">next</a>""", encoding="utf-8")
    (tmp_path / "next.html").write_text("<!doctype html><p>next document</p>", encoding="utf-8")
    original_send = eg.send
    def inspect(kernel, items, transfer):
        assert items[1]["pointer"]["preset"] == "arrow"
        marker = items[2]["pointer"]
        assert marker["preset"] == "callout" and marker["label"] == "hover: help"
        assert marker["x"] == pytest.approx(items[1]["pointer"]["x"], abs=0.002)
        assert marker["y"] == pytest.approx(items[1]["pointer"]["y"], abs=0.002)
        assert "pointer" not in items[3] and "pointer" not in items[4]
        original_send(kernel, items, transfer)
    monkeypatch.setattr(eg, "send", inspect)
    steps = [{"pointer": "#next"}, {"pointer": {"selector": "#next", "action": "hover"}},
             {"eval": "(() => {if (!document.querySelector(\'#next\').matches(\':hover\')) throw Error(\'hover did not react\');})()"},
             {"pointer": {"selector": "#next", "action": "click"}}]
    states = _mounted_hud_states(monkeypatch)
    out = tmp_path / "navigation.gif"
    raw = [{"url": "/index.html", "steps": steps, "allow": ["document_changed"]}]
    assert eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path),
                    "--input-hud", "--width", "480", "--height", "480", "--plan", str(_plan(tmp_path, raw))]) == 1
    shot = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["shots"][0]
    hover, navigation = shot["pointer_actions"]
    assert hover["status"] == "observed"
    assert hover["events"][-1]["event"] == "pointermove"
    assert hover["events"][-1]["cursor"] == "help"
    assert hover["marker"]["label"] == "hover: help"
    assert [s["mouse"]["cursor"] for s in states] == ["unknown", "help", "unknown", "unknown"]
    assert states[-1]["hit_test"]["status"] is None and states[-1]["toast"]["status"] == "fail"
    assert "marker" not in navigation and navigation["status"] == "document_changed"
    assert "pointer step 4: document_changed" in shot["errors"]
    assert not shot["allowed"]
    assert shot["status"] == "fail"


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_pointer_action_not_completed_cannot_be_waived(tmp_path, browser_name):
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text("<!doctype html><button id=save>Save</button>", encoding="utf-8")
    steps = [{"eval": "() => {throw Error('fixture stops');}"},
             {"pointer": {"selector": "#save", "action": "hover"}}]
    raw = [{"url": "/index.html", "steps": steps, "allow": ["fixture stops", "not_completed"]}]
    out = tmp_path / "incomplete.gif"
    assert eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path),
                    "--width", "480", "--height", "480", "--plan", str(_plan(tmp_path, raw))]) == 1
    shot = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["shots"][0]
    assert shot["pointer_actions"] == [{"step": 2, "action": "hover", "selector": "#save",
                                        "events": [], "status": "not_completed"}]
    assert "pointer step 2: not_completed" in shot["errors"]



@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_native_pointer_departure_and_occlusion(tmp_path, browser_name, monkeypatch):
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text(
        """<!doctype html><meta charset=utf-8><style>
        button{position:absolute;top:60px;width:100px;height:48px}
        #save{left:40px;cursor:help}#away{left:180px;cursor:crosshair}
        #cover{position:fixed;inset:0;background:#ddd;z-index:1}
        </style><button id=save>Save</button><button id=away>Away</button>
        <output id=result>0</output><div id=cover hidden></div>
        <script>document.addEventListener('click', e => {
            if (e.isTrusted) document.querySelector('#result').textContent = '1';
        });</script>""", encoding="utf-8")
    original_send = eg.send
    def inspect(kernel, items, transfer):
        markers = [item["pointer"] for item in items if "pointer" in item]
        assert [m["label"] for m in markers] == ["hover: help", "hover: crosshair", "hover: help"]
        assert markers[0]["x"] < markers[1]["x"]
        assert "pointer" not in items[-1]
        original_send(kernel, items, transfer)
    monkeypatch.setattr(eg, "send", inspect)
    original_observe = eg.observe_pointer
    after_attempt = []
    def observe(page, pointer):
        if pointer["action"] != "click":
            result = original_observe(page, pointer)
            if pointer["selector"] == "#away":
                assert page.locator("#away:hover").count() and not page.locator("#save:hover").count()
            return result
        # Bound the real Playwright actionability wait; do not force input.
        page.set_default_timeout(1000)
        try:
            return original_observe(page, pointer)
        finally:
            after_attempt.append(page.locator("#result").text_content())
    monkeypatch.setattr(eg, "observe_pointer", observe)
    steps = [
        {"pointer": {"selector": "#save", "action": "hover"}},
        {"eval": "() => {if (!document.querySelector('#save').matches(':hover')) throw Error('no contact');}"},
        {"pointer": {"selector": "#away", "action": "hover"}},
        {"pointer": {"selector": "#save", "action": "hover"}},
        {"eval": """() => {
            const save = document.querySelector('#save');
            document.querySelector('#cover').hidden = false;
            const r = save.getBoundingClientRect();
            if (document.elementFromPoint(r.x+r.width/2, r.y+r.height/2).id !== 'cover')
                throw Error('fixture is not occluded');
        }"""},
        {"pointer": {"selector": "#save", "action": "click"}},
    ]
    raw = [{"url": "/index.html", "steps": steps, "allow": ["TimeoutError", "not_completed"]}]
    states = _mounted_hud_states(monkeypatch)
    out = tmp_path / "occluded.gif"
    assert eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path),
                    "--input-hud", "--width", "480", "--height", "480", "--plan", str(_plan(tmp_path, raw))]) == 1
    shot = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["shots"][0]
    first, away, back, blocked = shot["pointer_actions"]
    assert first["status"] == away["status"] == back["status"] == "observed"
    assert blocked == {"step": 6, "action": "click", "selector": "#save",
                       "events": [], "status": "not_completed"}
    assert "pointer step 6: not_completed" in shot["errors"]
    assert after_attempt == ["0"]
    assert [s["mouse"]["cursor"] for s in states] == ["help", "unknown", "crosshair", "help", "unknown", "unknown"]
    assert [s["hit_test"]["status"] for s in states] == ["hit", None, "hit", "hit", None, None]
    origin = away["events"][-1]["position"]
    assert [s["mouse"]["move_from"] for s in states] == [None, None, None, [origin["x"], origin["y"]], None, None]
    assert states[-1]["toast"]["status"] == "fail" and not states[-1]["mouse"]["buttons"]
    assert states[-1]["toast"]["label"] == "TimeoutError"
    assert any(error.startswith("TimeoutError: ") for error in shot["allowed"])
    assert shot["status"] == "fail"


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_native_pointer_viewport_change_keeps_input_but_rejects_marker(browser_name, monkeypatch):
    """A real click can succeed without a valid marker for the later viewport."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            page = browser.new_page(viewport={"width": 480, "height": 480})
            page.set_content("""<!doctype html><button id=save>Save</button>
                <output id=result>0</output><script>
                document.querySelector('#save').addEventListener('click', e => {
                    if (e.isTrusted) document.querySelector('#result').textContent = '1';
                });</script>""")
            wait = page.wait_for_timeout

            def resize_then_wait(ms):
                # Resize after native locator input, before the receipt's
                # viewport comparison. The trusted event itself is not mocked.
                page.set_viewport_size({"width": 320, "height": 480})
                wait(ms)

            monkeypatch.setattr(page, "wait_for_timeout", resize_then_wait)
            _, marker, record = eg.observe_pointer(
                page, {"selector": "#save", "action": "click", "preset": "finger"})
            assert page.locator("#result").text_content() == "1"
            assert page.evaluate("visualViewport.width") == 320
            click = next(e for e in record["events"] if e["event"] == "click")
            assert click["viewport"]["width"] == 480
            assert click["position"] is not None
            assert record["status"] == "viewport_changed"
            assert marker is None and "marker" not in record
        finally:
            browser.close()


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
    for foot in ('<footer class="ui-door-foot">', '<div class="ui-door-foot">'):                # 🦶 the door foot, either markup
        assert all(s["steps"][-1] == {"layout": [".ui-door-foot select", ".ui-door-foot [data-page-size]"]} for s in eg.guide_tour(html + foot))
    assert not any("layout" in step for s in tour for step in s.get("steps", []))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:o/r.git"], check=True)   # 🔗 cli_args reads it
    built = {}

    def guide_site(**words):
        built.update(words)
        (Path(words["site"]) / "g").mkdir()
        (Path(words["site"]) / "g/index.html").write_text(html, encoding="utf-8")
    pswb = pytest.importorskip("pysaiyanweboo")
    from pswlib import guide as guidelib

    for name in ("guide_inputs", "guide_site"):
        monkeypatch.delattr(pswb, name, raising=False)
    monkeypatch.setattr(guidelib, "guide_inputs", lambda root: {"page": "docs/g.json", "dir": "g"})
    monkeypatch.setattr(guidelib, "guide_site", guide_site)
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
    assert eg.fetch_command(gif, []) is None                                            # once


def gif_blocks(data: bytes) -> dict:
    """The GIF's structure, read here with the standard library (independent of the encoder): screen, loop, comment, frames."""
    assert data[:6] == b"GIF89a" and data[-1:] == b";"
    width, height, packed = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little"), data[10]
    pos, frames, gce, loop, comment = 13 + (3 * (2 << (packed & 7)) if packed & 0x80 else 0), [], None, None, b""
    while data[pos] != 0x3B:
        kind = data[pos]
        if kind == 0x21:
            label, pos, blocks = data[pos + 1], pos + 2, []
            while data[pos]:
                blocks.append(data[pos + 1:pos + 1 + data[pos]])
                pos += 1 + data[pos]
            pos += 1
            if label == 0xF9:
                gce = {"delay": int.from_bytes(blocks[0][1:3], "little"), "transparent": bool(blocks[0][0] & 1), "disposal": (blocks[0][0] >> 2) & 7}
            elif label == 0xFF and blocks[0] == b"NETSCAPE2.0":
                loop = int.from_bytes(blocks[1][1:3], "little")
            elif label == 0xFE:
                comment = b"".join(blocks)
            continue
        assert kind == 0x2C, hex(kind)
        x, y, w, h = (int.from_bytes(data[pos + 1 + 2 * i:pos + 3 + 2 * i], "little") for i in range(4))
        assert x + w <= width and y + h <= height and data[pos + 9] & 0xC0 == 0
        pos += 11
        while data[pos]:
            pos += 1 + data[pos]
        pos += 1
        frames.append({"rect": (x, y, w, h), **(gce or {})})
        gce = None
    return {"size": (width, height), "loop": loop, "comment": comment.decode("latin1"), "frames": frames}


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_pointer_steps_draw_on_gif_only(tmp_path, monkeypatch, browser_name):
    pytest.importorskip("pysaiyanweboo")
    fixture = ("<!doctype html><meta charset=utf-8>{meta}<style>"
               "body{{margin:0;background:#fff}}button{{position:fixed;left:45%;top:48%;width:48px;"
               "height:28px;transform:translate(-50%,-50%)}}</style><button id=save>保存</button>")
    for name, meta in (("index", '<meta name="viewport" content="width=device-width,initial-scale=1">'), ("bare", "")):
        (tmp_path / f"{name}.html").write_text(fixture.format(meta=meta), encoding="utf-8")

    send = eg.send

    def send_with_fixed_caption(kernel, items, transfer):
        # Delta rectangles reflect changes in the picture instead of the step captions.
        assert "png" in items[0] and all("png" not in item for item in items[1:])
        assert [item["pointer"]["preset"] for item in items[1:4]] == ["arrow", "finger", "callout"]
        assert "pointer" not in items[-1]
        send(kernel, [{**item, "caption": "Same page"} for item in items], transfer)

    monkeypatch.setattr(eg, "send", send_with_fixed_caption)
    steps = [{"pointer": "#save"}, {"pointer": {"selector": "#save", "preset": "finger"}},
             {"pointer": {"selector": "#save", "preset": "callout", "label": "保存する"}}, {"wait": 0}]
    for name, w, h in (("index", 390, 844), ("bare", 390, 844), ("index", 1440, 900)):
        out = tmp_path / f"{name}-{w}.gif"
        stills = out.with_suffix("")
        raw = [{"url": f"/{name}.html", "viewport": f"{w}x{h}", "steps": steps}]
        assert eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path), "--stills", str(stills),
                        "--width", "480", "--height", "480", "--sha", "a" * 40, "--plan", str(_plan(tmp_path, raw))]) == 0
        receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        assert receipt["plan"] == raw and receipt["shots"][0]["steps"] == ["↖ #save", "👆 #save", "💬 #save", "wait 0"]
        assert receipt["encoder"]["images"] == 1 and receipt["transfer"]["identical"] == 4
        (still,) = receipt["stills"]["files"]
        assert still["what"] == "page" and (stills / still["file"]).read_bytes().startswith(b"\x89PNG")
        frames = gif_blocks(out.read_bytes())["frames"]
        assert len(frames) == 5
        scale = min(480 / w, 480 / h)
        dw, dh = round(w * scale), round(h * scale)
        target_x = (480 - dw) // 2 + 0.45 * dw
        target_y = eg.CAPTION + (480 - dh) // 2 + 0.48 * dh
        for frame in frames[1:]:
            left, top, width, height = frame["rect"]
            assert eg.CAPTION <= top
            assert left - 8 <= target_x <= left + width + 8 and top - 12 <= target_y <= top + height + 12


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_records_frames_and_receipt(tmp_path, browser_name):
    pytest.importorskip("pysaiyanweboo")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<meta name=generator content='web_ui " + "a" * 40 + "'><h1>ok</h1><button id=b onclick=\"this.textContent='done'\">go</button><select id=s><option>a<option>b</select><img src='https://example.invalid/x.png'><link rel=stylesheet href='https://cdn.example.test/pin/site.css'>"
                                     "<div id=bar style='width:10px;height:16px;background:#c62828'></div><script>let w=10;setInterval(()=>{w=(w+23)%300;bar.style.width=w+'px'},60)</script>", encoding="utf-8")
    (site / "broken.html").write_text("<script>throw new Error('boom')</script>", encoding="utf-8")
    cdn = tmp_path / "cdn"
    cdn.mkdir()
    (cdn / "site.css").write_text("h1{color:rgb(1,2,3)}", encoding="utf-8")
    out = tmp_path / "evidence" / "browser.gif"
    code = eg.main([str(out), "--browser", browser_name, "--serve", str(site), "--sha", "0" * 40, "--map", f"https://cdn.example.test/pin={cdn}",
                    "--shot", "🏠 Top|/index.html|392x848",
                    "--plan", str(_plan(tmp_path, [{"label": "🖱️ click", "url": "/index.html", "steps": [
                        {"click": "#b"}, {"select": ["#s", "b"]}, {"record": {"every": 100, "for": 600, "clip": "#bar"}},
                        {"zoom": {"selector": "#b", "steps": 4, "ms": 400, "hold": 600}}]},
                        {"label": "💥", "url": "/broken.html", "steps": [{"wait": 100}]}, {"label": "🚫", "url": "/missing.html"}]))])
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert code == 1 and receipt["summary"] == {"pass": 2, "fail": 2} and receipt["schema"] == "btk-evidence-gif/2"
    assert [s["status"] for s in receipt["shots"]] == ["pass", "pass", "fail", "fail"] and receipt["browser"].startswith(browser_name)
    assert any("boom" in e for e in receipt["shots"][2]["errors"]) and "http 404" in receipt["shots"][3]["errors"]
    steps = receipt["shots"][1]["steps"]
    assert steps[:2] == ["click #b", "select #s → b"] and steps[2].startswith("⏺ #bar 100 ms ×") and steps[3] == "🔍 #b"
    assert receipt["shots"][0]["external"] == ["https://example.invalid/x.png"]       # refused, listed, not a failure
    assert receipt["shots"][0]["generator"] == "web_ui " + "a" * 40 and receipt["shots"][2]["generator"] is None
    assert receipt["mapped"] == ["https://cdn.example.test/pin/"] and receipt["commit"] == "0" * 40
    x, e = receipt["transfer"], receipt["encoder"]
    assert x["patches"] >= 3 and x["identical"] >= 1                                  # the clip and the quiet wait cost no full screenshot
    assert x["gif_bytes"] == receipt["bytes"] == out.stat().st_size and x["calls"] >= 4
    assert x["sent_bytes"] < x["png_bytes"] * 4 / 3 + 4 * x["calls"]                  # each screenshot went over at most once
    assert e["synthesized"] == 3 and e["colors"] <= 255 and not e["overBudget"]
    gif = gif_blocks(out.read_bytes())                                                 # the GIF, read without the encoder
    assert gif["size"] == (720, 512) and gif["loop"] == 0 and gif["comment"] == "BrowserTestKit evidence_gif " + "0" * 40
    assert len(gif["frames"]) == receipt["frames"] and gif["frames"][0]["rect"] == (0, 0, 720, 512)
    assert all(f["delay"] >= 2 and f["disposal"] == 1 for f in gif["frames"]) and any(f["transparent"] for f in gif["frames"])
    assert gif["frames"][-1]["delay"] >= 200                                           # the last frame holds before the loop
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:                                                      # the same engine opens it
        browser = getattr(pw, browser_name).launch()
        page = browser.new_page()
        size = page.evaluate("async s => { const i = new Image(); i.src = s; await i.decode(); return [i.naturalWidth, i.naturalHeight]; }",
                             "data:image/gif;base64," + __import__("base64").b64encode(out.read_bytes()).decode())
        browser.close()
    assert size == [720, 512]
    try:
        from PIL import Image                                                          # and Pillow, where it is installed
    except ImportError:
        pass
    else:
        assert Image.open(out).n_frames == receipt["frames"]
    assert receipt["plan"][0]["url"] == "/index.html" and len(receipt["plan"]) == 4
    small = tmp_path / "small.gif"                       # the receipt is the recipe; a budget trades colours, then ⏺ frames
    assert eg.main([str(small), "--browser", browser_name, "--serve", str(site), "--plan", str(out.with_suffix(".json")), "--max-bytes", "20K"]) == 1
    tight = json.loads(small.with_suffix(".json").read_text(encoding="utf-8"))
    assert tight["summary"] == receipt["summary"] and tight["limits"]["max_bytes"] == 20480
    assert tight["encoder"]["colors"] < e["colors"] and (tight["bytes"] <= 20480 or tight["encoder"]["overBudget"])


def test_step_and_budget_checks():
    assert eg.check_step({"record": {"every": 50}}) == {"record": {"every": 50, "for": 2000, "clip": None}}
    assert eg.check_step({"zoom": "#x"})["zoom"] == {"selector": "#x", "ms": 900, "steps": 6, "hold": 1200, "pad": 16, "scale": 2.0}
    for bad in ({"record": {"every": 10}}, {"record": {"for": 0}}, {"record": {"fps": 3}}, {"zoom": {"ms": 1}}, {"zoom": {"selector": "#x", "steps": 99}}):
        with pytest.raises(ValueError):
            eg.check_step(bad)
    assert [eg.parse_bytes(v) for v in ("800K", "2M", "1000", None, "0")] == [819200, 2097152, 1000, None, None]
    with pytest.raises(ValueError):
        eg.parse_bytes("lots")
    shots = eg.check_plan([{"url": "/a", "steps": [{"click": "#a"}, {"zoom": "#a"}, {"record": {}}]}], hold=900)
    assert shots[0]["hold"] == 900 and eg.static_frames(shots) == 1 + 1 + 6 + 1


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_action_frames_mark_their_own_target(browser_name):
    """🔲 A click / fill / select frame marks its target where it is after the step; a target that is gone is not marked."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        page = browser.new_page(viewport={"width": 400, "height": 300})
        page.set_content("<button id=b style='position:absolute;left:40px;top:50px;width:120px;height:30px'>go</button>"
                         "<input id=i style='position:absolute;left:40px;top:120px'><select id=s style='position:absolute;left:40px;top:180px'>"
                         "<option>a<option>b</select><button id=gone onclick='this.remove()'>x</button><p id=hid hidden>h</p>")
        marks = "() => [...document.querySelectorAll('svg[data-btk-frame=once]')].map(e => e.outerHTML)"
        for step, selector in (({"click": "#b"}, "#b"), ({"fill": ["#i", "abc"]}, "#i"), ({"select": ["#s", "b"]}, "#s")):
            eg.clear_frame(page)
            eg.run_step(page, step)
            assert eg.mark_action(page, step) is True
            drawn, box = page.evaluate(marks), page.locator(selector).bounding_box()
            assert len(drawn) == 1 and "#e53935" in drawn[0] and "<rect" in drawn[0]             # the 🔲 default: one red rect
            rect = page.evaluate("() => { const r = document.querySelector('svg[data-btk-frame] rect').getBoundingClientRect();"
                                 " return [r.left, r.top, r.right, r.bottom] }")
            assert rect[0] <= box["x"] and rect[1] <= box["y"] and rect[2] >= box["x"] + box["width"] and rect[3] >= box["y"] + box["height"]
            assert page.evaluate("() => getComputedStyle(document.querySelector('svg[data-btk-frame]')).pointerEvents") == "none"
        eg.clear_frame(page)
        assert page.evaluate(marks) == []                                  # the next step starts without it
        eg.run_step(page, {"click": "#gone"})
        assert eg.mark_action(page, {"click": "#gone"}) is False and page.evaluate(marks) == []      # gone: nothing to mark
        assert eg.mark_action(page, {"click": "#hid"}) is False and page.evaluate(marks) == []       # hidden: unknown place, no mark
        for other in ({"scroll": 0}, {"wait": 1}, {"press": "Tab"}, {"eval": "1"}):
            assert eg.mark_action(page, other) is False and page.evaluate(marks) == []
        browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_frame_viewport_is_independent_of_page_svg_sizing(browser_name):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        page = browser.new_page()
        for width in (320, 392, 1280):
            page.set_viewport_size({"width": width, "height": 600})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for css in (
                    "", "svg{min-width:34rem}", "svg{min-width:34rem!important;max-height:100px!important}",
                    "svg{border:4px solid blue;padding:8px;margin:12px;box-sizing:content-box}",
                    "svg{border:4px solid blue!important;padding:8px!important;margin:12px!important;box-sizing:border-box!important}",
                    "svg{position:relative!important;left:20px!important}", "svg{pointer-events:auto!important}",
                    "svg rect{pointer-events:all!important}", "svg *{pointer-events:all!important}",
                ):
                    page.set_content(f'<style>{css}</style><svg id="original" width="80" height="50"><rect width="20" height="20"/></svg>'
                                     '<button id="b" style="position:fixed;left:40px;top:50px;width:120px;height:30px">go</button>')
                    original = page.locator("#original").bounding_box()
                    original_hit = page.locator("#original rect").evaluate("(e) => getComputedStyle(e).pointerEvents")
                    size = page.evaluate("() => [document.documentElement.clientWidth, document.documentElement.clientHeight]")
                    eg.draw_frame(page, eg.check_step({"frame": "#b"})["frame"])
                    mark, geometry, painted = page.evaluate("""() => {
                        const svg = document.querySelector('svg[data-btk-frame]');
                        const rect = svg.querySelector('rect');
                        const bounds = node => {
                            const r = node.getBoundingClientRect();
                            return [r.x, r.y, r.width, r.height];
                        };
                        const b = rect.getBBox(), m = rect.getScreenCTM();
                        const p = new DOMPoint(b.x, b.y).matrixTransform(m);
                        const q = new DOMPoint(b.x + b.width, b.y + b.height).matrixTransform(m);
                        return [bounds(svg), [p.x, p.y, q.x - p.x, q.y - p.y], bounds(rect)];
                    }""")
                    assert mark == pytest.approx([0, 0, *size], abs=0.1), (width, theme, css)
                    assert geometry == pytest.approx([32, 42, 136, 46], abs=0.1), (width, theme, css)
                    # Firefox includes the stroke in client bounds; compare painted
                    # bounds against the same engine's no-CSS control.
                    if not css:
                        baseline = painted
                    assert painted == pytest.approx(baseline, abs=0.1), (width, theme, css)
                    assert page.locator("#original").bounding_box() == original
                    assert page.locator("#original rect").evaluate("(e) => getComputedStyle(e).pointerEvents") == original_hit
                    # A screenshot annotation must not capture an actual product click.
                    page.locator("#b").evaluate("(b) => b.addEventListener('click', () => b.dataset.clicked = 'yes')")
                    page.mouse.click(100, 65)
                    assert page.locator("#b").get_attribute("data-clicked") == "yes", (width, theme, css)
                    eg.clear_frame(page)
                    assert page.locator("[data-btk-frame]").count() == 0
        browser.close()


def test_frame_step_checks_marks():
    mark = {"selector": "#x", "shape": "rect", "color": "#e53935", "width": 4, "pad": 8, "label": None, "number": None, "spotlight": False}
    assert eg.check_step({"frame": "#x"})["frame"] == {"marks": [mark], "keep": False}
    two = eg.check_step({"frame": ["#a", {"selector": "#b", "label": "ここ", "spotlight": True, "keep": True, "number": 7}]})["frame"]
    assert two["keep"] and [m["number"] for m in two["marks"]] == [1, 7] and two["marks"][1]["label"] == "ここ"
    for bad in ({"frame": {"shape": "rect"}}, {"frame": {"selector": "#x", "shape": "star"}}, {"frame": {"selector": "#x", "color": "red"}},
                {"frame": {"selector": "#x", "color": "#12345g"}}, {"frame": {"selector": "#x", "width": 0}}, {"frame": {"selector": "#x", "keep": "yes"}},
                {"frame": {"selector": "#x", "fill": "#fff"}}, {"frame": {"selector": "#x", "label": "x" * 81}}, {"frame": []}, {"frame": ["#a"] * 9},
                {"frame": {"selector": "#x", "spotlight": 1}}, {"frame": {"selector": "#x", "number": True}},
                {"frame": {"selector": "#x", "label": "ここ", "label_style": "band"}},
                {"frame": {"selector": "#x", "label_style": "pill"}},
                {"frame": {"selector": "#x", "label_style": "cushion"}}):
        with pytest.raises(ValueError):
            eg.check_step(bad)
    assert "label_style" not in eg.overlay.MARK_KEYS
    from btklib import element_overlay
    assert eg.overlay.mark_svg is element_overlay.mark_svg               # one drawer
    assert eg.static_frames(eg.check_plan([{"url": "/a", "steps": [{"frame": "#a"}, {"click": "#a"}]}])) == 3


def test_output_names_follow_pysaiyanweboo_rules(tmp_path, monkeypatch):
    assert eg.still_stem(1, "🏠 Top", (1280, 800), 0, "page") == "01-top-1280x800-00-page"
    assert eg.still_stem(12, "📱 トップ/画面", (392, 848), 3, "💾 保存ボタン #save") == "12-トップ-画面-392x848-03-保存ボタン-save"
    assert eg.slug("🔲🔲") == "x" and len(eg.still_stem(1, "a" * 80, (8192, 8192), 99, "b" * 80)) <= 64
    shots = eg.check_plan([{"label": "🏠 Top", "url": "/a", "viewport": "392x320", "steps": [{"frame": {"selector": "#s", "label": "保存"}}, {"click": "#s"}]}])
    gif, stills = eg.output_names(tmp_path / "browser.gif", shots, stills=tmp_path / "s", stills_prefix="p-", stills_suffix="-dark")
    assert gif == tmp_path / "browser.gif" and [p.name for p in stills.values()] == ["p-01-top-392x320-00-page-dark.png", "p-01-top-392x320-01-保存-dark.png"]
    from datetime import datetime, timezone
    run = datetime(2026, 11, 13, 2, 15, tzinfo=timezone.utc)
    gif, stills = eg.output_names(tmp_path / "browser.gif", shots, stills=tmp_path / "s", run_details=("timestamp",), now=run)
    assert gif.name == "browser-20261113T021500Z.gif" and all(p.name.endswith("-20261113T021500Z.png") for p in stills.values())
    (tmp_path / "browser.gif").write_bytes(b"x")                                      # a rerun without --timestamp is refused …
    with pytest.raises(FileExistsError, match="--force"):
        eg.output_names(tmp_path / "browser.gif", shots)
    assert eg.output_names(tmp_path / "browser.gif", shots, force=True)[0] == tmp_path / "browser.gif"   # … unless --force
    assert eg.output_names(tmp_path / "browser.gif", shots, run_details=("timestamp",), now=run)[0] == gif   # --timestamp: its own file
    with pytest.raises(Exception, match="letters, digits"):                            # PySaiyanWeBoo's name-part check
        eg.output_names(tmp_path / "b.gif", shots, stills=tmp_path / "s", stills_prefix="a b", force=True)
    monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)                            # 🪶 without PySaiyanWeBoo: btklib.gif_recorder owns naming
    assert [p.name for p in eg.output_names(tmp_path / "b.gif", shots, stills=tmp_path / "n")[1].values()] == ["01-top-392x320-00-page.png", "01-top-392x320-01-保存.png"]
    gif_no_pswb, stills_no_pswb = eg.output_names(tmp_path / "b.gif", shots, stills=tmp_path / "n", run_details=("timestamp",), now=run)
    assert gif_no_pswb.name == "b-20261113T021500Z.gif" and all(p.name.endswith("-20261113T021500Z.png") for p in stills_no_pswb.values())


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_frame_marks_one_frame_and_takes_no_clicks(tmp_path, browser_name):
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "page.js").write_text("b.onclick = () => { b.textContent = document.querySelectorAll('[data-btk-frame]').length; };\n"
                                      "addEventListener('click', e => { document.title = e.target.id; });", encoding="utf-8")
    (tmp_path / "index.html").write_text("<meta http-equiv=Content-Security-Policy content=\"default-src 'self'; style-src 'self'\">"   # no inline style
                                         "<button id=b>go</button><p id=n></p><script src=page.js></script>", encoding="utf-8")
    marks = "n.textContent += document.querySelectorAll('[data-btk-frame]').length"
    out = tmp_path / "frame.gif"
    code = eg.main([str(out), "--browser", browser_name, "--serve", str(tmp_path), "--plan", str(_plan(tmp_path, [{"url": "/index.html",
        "allow": ["Refused to apply a stylesheet"],     # WebKit: the caret-hiding <style> Playwright adds for a screenshot, refused by this CSP
        "steps": [
        {"frame": {"selector": "#b", "shape": "ellipse", "color": "#1565c0"}}, {"click": "#b"},     # the mark is gone when the click lands
        {"frame": {"selector": "#b", "keep": True}}, {"click": "#b"},                              # a kept mark covers the button and lets the click through
        {"eval": "const m = document.querySelector('[data-btk-frame]'); if (document.title !== 'b' || getComputedStyle(m).position !== 'fixed') throw new Error('mark')"},
        {"frame": {"selector": "#b", "keep": True}}, {"eval": marks}, {"frame": {"selector": "#n", "shape": "arrow"}}, {"eval": marks},
        {"eval": "if (b.textContent !== '1' || n.textContent !== '10') throw new Error(b.textContent + '/' + n.textContent)"},
        {"frame": "#missing"}]}]))])
    shot = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["shots"][0]
    assert code == 1 and shot["steps"][:3] == ["🔲 #b", "click #b", "🔲 #b"] and len(shot["steps"]) == 10      # only the missing selector failed
    assert len(shot["errors"]) == 1 and "TimeoutError" in shot["errors"][0]
    assert len(gif_blocks(out.read_bytes())["frames"]) >= 4                             # the marked frames differ from their neighbours


@pytest.mark.browser
def test_stills_are_written_and_a_nano_run_needs_no_pysaiyanweboo(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1 id=t>ok</h1><button id=b>go</button>", encoding="utf-8")
    plan = _plan(tmp_path, [{"label": "🏠 Top", "url": "/index.html", "viewport": "392x320", "steps": [
        {"frame": [{"selector": "#t", "label": "見出し", "spotlight": True}, {"selector": "#b", "shape": "arrow"}]}, {"click": "#b"}]}])
    out = tmp_path / "frame.gif"
    monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)                                  # 🪶 PySaiyanWeBoo is not installed
    monkeypatch.setitem(sys.modules, "pswlib.gif", None)
    with pytest.raises(SystemExit, match="2"):                                         # a GIF needs it …
        eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan)])
    stills = tmp_path / "stills"
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan), "--stills", str(stills), "--stills-prefix", "p-"]) == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))         # … the stills do not
    assert not out.exists() and receipt["gif"] is None and "stills only" in receipt["encoder"]["skipped"]
    files = [f["file"] for f in receipt["stills"]["files"]]
    assert files == ["p-01-top-392x320-00-page.png", "p-01-top-392x320-01-見出し-b.png"]
    assert receipt["executable"]["source"] in ("playwright", "revision", "system")
    for name in files:
        data = (stills / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[16:24] == (392).to_bytes(4, "big") + (320).to_bytes(4, "big")
    assert (stills / files[0]).read_bytes() != (stills / files[1]).read_bytes()          # the marks are in the still
    bundle = json.loads((stills / "evidence-chromium.json").read_text(encoding="utf-8"))
    assert bundle["stage"] == "failed" and "--sha" in bundle["error"] and receipt["stills"]["stage"] == "failed"   # no --sha: not checkable
    sha = "c" * 40
    with pytest.raises(SystemExit, match="2"):                                         # the stills exist now: refused …
        eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan), "--stills", str(stills), "--stills-prefix", "p-", "--sha", sha])
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan), "--stills", str(stills), "--stills-prefix", "p-", "--sha", sha, "--force"]) == 0
    bundle = json.loads((stills / "evidence-chromium.json").read_text(encoding="utf-8"))
    assert bundle["stage"] == "complete" and bundle["project"] == "chromium" and [c["file"] for c in bundle["captures"]] == files
    assert bundle["captures"][0]["width"] == 392 and bundle["captures"][0]["height"] == 320
    check = ["check-capture-evidence", str(stills), "--pattern", "evidence-*.json", "--expect", "chromium", "--captures", ",".join(files), "--sha", sha]
    assert eg.btk.main(check) == 0                                         # the kit's own validator accepts the stills
    (stills / files[1]).write_bytes((stills / files[0]).read_bytes())                   # a swapped picture is caught
    assert eg.btk.main(check) == 1


def test_overlay_step_checks_what_it_shows():
    """🎬 {"overlay": "hide"} or {"overlay": {seed, detection, live, label, grid}}: checked before any browser starts."""
    assert eg.check_step({"overlay": "hide"}) == {"overlay": "hide"}
    assert eg.check_step({"overlay": {}}) == {"overlay": {"seed": None, "detection": None, "live": True, "label": "BrowserTestKit", "grid": None}}
    view = {"caption": "🖥️ dark", "viewport": (1440, 900), "url": "/b.html", "eval": "x()", "color_scheme": "dark"}
    assert eg.check_step({"overlay": {"seed": 2**31 - 1, "detection": "missing", "live": False, "label": "Demo", "grid": [
        {"caption": "📱", "viewport": "390x844"}, {"caption": "🖥️ dark", "viewport": "1440x900", "url": "/b.html", "eval": "x()", "color_scheme": "dark"},
        {"caption": "light", "color_scheme": "light", "url": "", "eval": ""}]}}) == {"overlay": {
            "seed": 2**31 - 1, "detection": "missing", "live": False, "label": "Demo", "grid": [
                {"caption": "📱", "viewport": (390, 844), "url": None, "eval": None, "color_scheme": None}, view,
                {"caption": "light", "viewport": (1280, 800), "url": None, "eval": None, "color_scheme": "light"}]}}
    assert eg.check_step({"overlay": {"seed": 0, "detection": "found"}})["overlay"]["seed"] == 0
    for bad in ("show", None, [], {"step": 1}, {"seed": -1}, {"seed": 2**31}, {"seed": 1.0}, {"seed": True}, {"seed": "7"},
                {"detection": "seen"}, {"live": 1}, {"label": " "}, {"label": 3}, {"grid": []}, {"grid": [{"caption": "a"}] * 5},
                {"grid": {"caption": "a"}}, {"grid": ["390x844"]}, {"grid": [{"viewport": "390x844"}]}, {"grid": [{"caption": " "}]},
                {"grid": [{"caption": 1}]}, {"grid": [{"caption": "a", "url": 1}]}, {"grid": [{"caption": "a", "eval": 1}]},
                {"grid": [{"caption": "a", "color_scheme": "sepia"}]}, {"grid": [{"caption": "a", "theme": "red"}]},
                {"grid": [{"caption": "a", "viewport": "big"}]}):
        with pytest.raises(ValueError):
            eg.check_step({"overlay": bad})
    for bad in ({"caption": "a"}, "abcd", 3):                                         # not a list of views: said so
        with pytest.raises(ValueError, match="grid takes 1-4 views"):
            eg.check_step({"overlay": {"grid": bad}})
    shots = eg.check_plan([{"url": "/a", "steps": [{"overlay": {}}, {"click": "#a"}, {"overlay": "hide"}]}])
    assert eg.static_frames(shots) == 4                                                # each 🎬 step is a frame of its own


class _Frame:
    """A stand-in for the overlay's frame: what the runner sends through ui-capture, and whether it ever started."""

    def __init__(self, starts=True, breaks=None, detaches=True):
        self.sent, self.starts, self.detached, self.breaks, self.detaches = [], starts, False, breaks, detaches

    def is_detached(self):
        return self.detached

    def evaluate(self, script, detail):
        assert script == eg.CaptureOverlay.SEND
        if self.breaks is not None and len(self.sent) >= self.breaks:          # the page moves on while it is sent (or a plain error)
            self.detached = self.detaches
            raise RuntimeError("Frame.evaluate: Frame was detached" if self.detaches else "boom")
        self.sent.append(detail)

    def wait_for_selector(self, selector, state, timeout):
        assert (selector, state, timeout) == ("[data-ui-capture-bound]", "attached", 5000)
        if not self.starts:
            raise TimeoutError("never bound")


class _Page:
    def __init__(self, frame):
        self.frame_, self.mounted, self.shots, self.next, self.loads = frame, [], 0, [], []

    def evaluate(self, script, args):
        assert script == eg.CaptureOverlay.MOUNT and args[0] == "btk-capture"
        self.mounted.append(args[1])
        if self.next:                                                                  # the new document's iframe
            self.frame_ = self.next.pop(0)

    def wait_for_load_state(self, state):
        self.loads.append(state)

    def frame(self, name):
        assert name == "btk-capture"
        return self.frame_

    def screenshot(self, type):
        assert type == "png" and self.frame_.sent[-1] == {"action": "hide"}             # hidden right before the still
        self.shots += 1
        return b"clean"


def test_the_runner_feeds_the_overlay_steps_time_detection_and_seed(monkeypatch):
    """🎬 CaptureOverlay without a browser: what goes into PySaiyanWeBoo's document and through its ui-capture event, and when it mounts again."""
    pswb = pytest.importorskip("pysaiyanweboo")
    from pswlib.overlays import capture_overlay_document
    for name in ("capture_overlay_document", "capture_elapsed"):
        monkeypatch.delattr(pswb, name, raising=False)
    now = [100.0]
    monkeypatch.setattr(eg.time, "monotonic", lambda: now[0])
    frame = _Frame()
    page = _Page(frame)
    shot = []
    show = eg.CaptureOverlay(page, 0, lambda view: shot.append(view) or (f"data:image/png;base64,{len(shot)}A==", view["caption"]))
    assert (show.steps, show.started, show.shown, show.frame) == (1, 100.0, False, None)
    assert show.apply("hide") == "🎬 hide" and frame.sent == [] and page.mounted == []      # nothing to hide yet
    show = eg.CaptureOverlay(page, 3, lambda view: shot.append(view) or (f"data:image/png;base64,{len(shot)}A==", view["caption"]))
    now[0] = 101.2346                                                                  # 1234.6 ms: rounded, not cut
    show.after({"click": "#a"})                                                        # a step done before the overlay shows
    assert (show.done, show.detection) == (1, "found") and frame.sent == []
    grid = eg.check_overlay({"seed": 7, "label": "Demo", "grid": [{"caption": "📱", "viewport": "390x844"}, {"caption": "🖥️"}]}, {})
    assert show.apply(grid) == "🎬 1/3 · 0:01.2 · found"
    assert [v["caption"] for v in shot] == ["📱", "🖥️"] and len(page.mounted) == 1
    html = capture_overlay_document("", title="Demo", step=1, steps=3, elapsed_ms=1234, detection="found", live=True, seed=True,
                                         maximum=99, images=[("data:image/png;base64,1A==", "📱"), ("data:image/png;base64,2A==", "🖥️")], label="Demo")
    assert page.mounted[0] == html.replace("</head>", eg.CaptureOverlay.CLEAR, 1) and "background:transparent" in page.mounted[0]
    assert frame.sent == [{"step": 1, "steps": 3, "elapsed": 1235, "detection": "found", "live": True, "seed": 7}, {"action": "show"}]
    assert show.shown and show.maximum == 99
    frame.sent.clear()
    for at, step, ok in ((102.0, {"wait": 5}, True),                                    # no element looked for: detection stays
                         (102.25, {"click": "#gone"}, False),                           # a failed step: not done, missing
                         (102.5, {"wait": 5}, True),                                    # still missing after a step that finds nothing
                         (103.0, {"record": {"every": 50, "for": 100, "clip": "#a"}}, True),
                         (103.5, {"record": {"every": 50, "for": 100, "clip": None}}, True)):   # n never passes m
        now[0] = at
        show.after(step, ok)
    show.after({"overlay": "hide"})
    assert frame.sent == [{"step": 2, "steps": 3, "elapsed": 2000, "detection": "found", "live": True},
                          {"step": 2, "steps": 3, "elapsed": 2250, "detection": "missing", "live": True},
                          {"step": 3, "steps": 3, "elapsed": 2500, "detection": "missing", "live": True},
                          {"step": 3, "steps": 3, "elapsed": 3000, "detection": "found", "live": True},
                          {"step": 3, "steps": 3, "elapsed": 3500, "detection": "found", "live": True}]
    assert show.clean(page) == b"clean" and frame.sent[-2:] == [{"action": "hide"}, {"action": "show"}] and show.shown
    frame.sent.clear()
    now[0] = 104.0
    assert show.apply(eg.check_overlay({"live": False, "detection": "waiting", "label": "Demo"}, {})) == "🎬 3/3 · 0:04.0 · waiting"
    assert len(page.mounted) == 1 and frame.sent[0] == {"step": 3, "steps": 3, "elapsed": 4000, "detection": "waiting", "live": False, "seed": 7}
    assert show.apply(eg.check_overlay({"seed": 150, "label": "Demo"}, {})).startswith("🎬 3/3")   # past the dial: a new one
    assert len(page.mounted) == 2 and show.maximum == 150 and 'max="150"' in page.mounted[1] and "● LIVE" in page.mounted[1]
    assert show.apply(eg.check_overlay({"label": "Demo"}, {})) and len(page.mounted) == 2         # same label, seed and views: updated in place
    assert show.apply(eg.check_overlay({"label": "Other"}, {})) and len(page.mounted) == 3        # a new label: mounted again, views kept
    assert page.mounted[2].count("data:image/png;base64,") == 2 and 'aria-label="Other"' in page.mounted[2]
    assert show.apply(eg.check_overlay({"label": "Other", "grid": [{"caption": "🆕"}]}, {})) and len(page.mounted) == 4   # new views: again
    assert page.mounted[3].count("data:image/png;base64,") == 1 and ">🆕</figcaption>" in page.mounted[3]
    for step, ok, seen in (({"click": "#x"}, False, "missing"), ({"fill": ["#f", "x"]}, True, "found"), ({"click": "#x"}, False, "missing"),
                           ({"zoom": {"selector": "#z"}}, True, "found"), ({"select": ["#s", "a"]}, False, "missing"),
                           ({"frame": {"marks": []}}, True, "found")):
        show.after(step, ok)
        assert frame.sent[-1]["detection"] == seen, step
    assert show.apply("hide") == "🎬 hide" and frame.sent[-1] == {"action": "hide"} and not show.shown
    show.after({"click": "#a"})                                                        # hidden: counted, nothing sent
    assert frame.sent[-1] == {"action": "hide"} and show.done == 9
    plain = eg.CaptureOverlay(_Page(_Frame()), 2, None)
    plain.apply(eg.check_overlay({}, {}))
    assert "data-ui-seed aria-label" not in plain.page.mounted[0] and "seed" not in plain.frame.sent[0]
    plain.apply(eg.check_overlay({"seed": 3}, {}))                                     # a seed now: the dial comes
    assert len(plain.page.mounted) == 2 and "data-ui-seed aria-label" in plain.page.mounted[1] and plain.frame.sent[-2]["seed"] == 3
    with pytest.raises(RuntimeError, match="did not start"):
        eg.CaptureOverlay(_Page(_Frame(starts=False)), 1, None).apply(eg.check_overlay({}, {}))


def test_the_overlay_comes_back_when_the_page_moves_on(monkeypatch):
    """🎬 A link or a reload takes the overlay's iframe with the old document: mounted again (shown, its values and seed) before
    anything is sent; a hidden one stays gone until shown; a page that moves while a value is sent gets it after the remount."""
    pytest.importorskip("pysaiyanweboo")
    monkeypatch.setattr(eg.time, "monotonic", lambda: 50.0)
    old, new, newer, third, fourth = _Frame(), _Frame(), _Frame(), _Frame(breaks=0), _Frame()
    page = _Page(old)
    show = eg.CaptureOverlay(page, 3, None)
    show.apply(eg.check_overlay({"seed": 4, "label": "Demo"}, {}))
    assert len(page.mounted) == 1 and show.remounts == 0 and not show.gone()
    old.detached, page.next = True, [new]                                              # 🔗 a link to another page
    show.after({"click": "#go"})
    assert (len(page.mounted), show.remounts, page.loads, show.frame) == (2, 1, ["load"], new) and old.sent[-1] == {"action": "show"}
    assert 'aria-label="Demo"' in page.mounted[1] and "data-ui-seed aria-label" in page.mounted[1]
    state = {"step": 1, "steps": 3, "elapsed": 0, "detection": "found", "live": True}
    assert new.sent == [{**state, "seed": 4}, state]                                   # the state and seed it had, then the step's
    assert show.apply("hide") == "🎬 hide" and new.sent[-1] == {"action": "hide"}
    new.detached = True                                                                # 🔄 a reload while hidden
    assert show.apply("hide") == "🎬 hide" and len(new.sent) == 3                      # nothing left to hide, nothing mounted
    show.after({"click": "#b"})
    assert len(page.mounted) == 2 and show.remounts == 1                               # hidden: not brought back by a step
    page.next = [newer]
    show.apply(eg.check_overlay({"seed": 4, "label": "Demo"}, {}))                     # shown again: on the new document
    assert (len(page.mounted), show.frame, show.remounts) == (3, newer, 1) and newer.sent[-1] == {"action": "show"}
    show.frame, page.next = third, [fourth]                                            # the page moves while a value is sent
    show.after({"wait": 1})
    assert third.detached and show.remounts == 2 and show.frame is fourth and len(page.mounted) == 4
    state = {**state, "step": 3}
    assert fourth.sent == [{**state, "seed": 4}, state]                                # remounted, then the value sent again
    show.frame, page.next = _Frame(breaks=0), [_Frame(breaks=1)]                       # moves again while the remounted one is sent to
    with pytest.raises(RuntimeError, match="detached"):                                 # moving again and again: the error is the evidence
        show.after({"wait": 1})
    sixth = _Frame(breaks=0, detaches=False)
    show.frame = sixth
    with pytest.raises(RuntimeError, match="boom"):                                     # any other error is not swallowed
        show.after({"wait": 1})
    assert show.remounts == 3


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_overlay_over_a_page_on_a_phone_and_a_pc(tmp_path, browser_name):
    """🎬 PySaiyanWeBoo's capture overlay over a page at 390x844 and 1440x900: the runner's values in it, clicks through it, 2x2 views shot
    here, gone (byte for byte) for a clean still and when hidden, also over a dark page; nothing moves; a strict CSP is reported."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    page_html = ("<!doctype html><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\"><style>body{margin:0;font:16px sans-serif}#low{position:fixed;bottom:8px;left:8px}"
                 "#high{position:fixed;top:24px;right:24px}</style><h1 id=t>Under capture</h1><button id=low>low</button><button id=high>high</button>"
                 "<script>addEventListener('click', e => { (window.clicks ||= []).push(e.target.id) })</script>")
    (tmp_path / "index.html").write_text(page_html, encoding="utf-8")
    (tmp_path / "dark.html").write_text(page_html.replace("<style>", "<style>:root{color-scheme:dark;background:#111;color:#eee}"), encoding="utf-8")
    (tmp_path / "views.html").write_text("<meta name=viewport content=\"width=device-width,initial-scale=1\"><style>body{margin:0;background:#fff}"
                                         "@media (prefers-color-scheme: dark){body{background:#000}}</style><p>view</p>"
                                         "<script>if ('ontouchstart' in window || navigator.maxTouchPoints > 0) document.body.style.background = '#00aa00'</script>", encoding="utf-8")
    (tmp_path / "csp.html").write_text("<meta http-equiv=Content-Security-Policy content=\"default-src 'self'\"><h1>strict</h1>", encoding="utf-8")
    state = """() => { const q = s => document.querySelector(s), box = q('[data-ui-capture]');
        return {hidden: box.hidden, step: q('[data-ui-capture-step]').textContent, elapsed: q('[data-ui-capture-elapsed]').textContent,
                detect: q('[data-ui-capture-detect]').dataset.state, live: q('[data-ui-capture-live]').hidden, label: box.getAttribute('aria-label'),
                seed: q('[data-ui-seed]') && [q('[data-ui-seed]').value, q('[data-ui-seed]').max, q('[data-ui-seed-out]').textContent],
                cells: [...document.querySelectorAll('.ui-capture-cell')].map(f => [f.querySelector('figcaption').textContent,
                        f.querySelector('img').complete && f.querySelector('img').naturalWidth > 0, f.querySelector('img').src.slice(0, 23)]),
                motion: document.getAnimations().length} }"""
    with serve_static(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in ((390, 844), (1440, 900)):
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=w < 600, is_mobile=w < 600 and browser_name != "firefox")
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(origin + "/index.html")
                base = page.screenshot(type="png")
                external = []
                show = eg.CaptureOverlay(page, 3, lambda view: eg.shoot_view(browser, browser_name, view, "/index.html", origin, [], external))
                note = show.apply(eg.check_overlay({"seed": 7, "label": "Demo", "grid": [                # each view in its own context
                    {"caption": "📱", "viewport": "390x844", "url": "/views.html"}, {"caption": "🖥️", "viewport": "1440x900", "url": "/views.html"},
                    {"caption": "🌙", "viewport": "1440x900", "url": "/views.html", "color_scheme": "dark"},
                    {"caption": "🎨", "viewport": "1440x900", "url": origin + "/views.html", "eval": "document.body.style.background = '#123456'"}]}, {}))
                assert re.fullmatch(r"🎬 0/3 · 0:0\d\.\d · waiting", note), note
                frame = page.frame(name="btk-capture")
                got = frame.evaluate(state)
                assert {k: got[k] for k in ("hidden", "step", "detect", "live", "label", "seed", "motion")} == {
                    "hidden": False, "step": "0/3", "detect": "waiting", "live": False, "label": "Demo", "seed": ["7", "99", "7"], "motion": 0}
                assert got["cells"] == [[c, True, "data:image/jpeg;base64,"] for c in ("📱", "🖥️", "🌙", "🎨")] and external == []
                views = frame.evaluate("""() => [...document.querySelectorAll('.ui-capture-cell img')].map(img => {
                    const c = Object.assign(document.createElement('canvas'), {width: img.naturalWidth, height: img.naturalHeight}), g = c.getContext('2d');
                    g.drawImage(img, 0, 0); return [img.src.slice(23, 27), img.naturalWidth, img.naturalHeight, ...g.getImageData(4, img.naturalHeight - 4, 1, 1).data.slice(0, 3)] })""")
                assert [v[:3] for v in views] == [["/9j/", 390, 844], ["/9j/", 1440, 900], ["/9j/", 1440, 900], ["/9j/", 1440, 900]]   # JPEG, view-sized
                touch = [(0, 170, 0)] if browser_name == "chromium" else [(0, 170, 0), (255, 255, 255)]    # how a touch screen shows varies by engine
                for (_, _, _, *rgb), wants in zip(views, (touch, [(255, 255, 255)], [(0, 0, 0)], [(18, 52, 86)])):   # touch · plain · dark · eval
                    assert any(all(abs(a - b) <= 12 for a, b in zip(rgb, want)) for want in wants), (rgb, wants)
                iframe = page.evaluate("""() => { const f = document.querySelector('iframe[name=btk-capture]'), s = getComputedStyle(f), r = f.getBoundingClientRect();
                    return [f.getAttribute('sandbox'), s.pointerEvents, s.position, r.width, r.height, document.documentElement.scrollWidth - innerWidth] }""")
                assert iframe == ["allow-scripts", "none", "fixed", w, h, 0]
                page.click("#low")                                                     # under the phone's sheet: the click goes through
                page.click("#high")                                                    # under the PC's box too
                assert page.evaluate("window.clicks") == ["low", "high"]
                page.evaluate("document.activeElement.blur()")
                page.mouse.move(w / 2, 4)                                              # off the buttons: no hover state in the stills
                show.after({"click": "#low"})
                show.after({"click": "#missing"}, ok=False)
                got = frame.evaluate(state)
                assert (got["step"], got["detect"], got["hidden"]) == ("1/3", "missing", False) and got["elapsed"] != "0:00.0"
                assert show.clean(page) == base and frame.evaluate(state)["hidden"] is False   # 📸 a clean still, then the overlay again
                assert page.screenshot(type="png") != base
                show.apply(eg.check_overlay({"seed": 1234, "live": False, "detection": "found"}, {}))
                got = page.frame(name="btk-capture").evaluate(state)
                assert (got["seed"], got["live"], got["detect"], len(got["cells"])) == (["1234", "1234", "1234"], True, "found", 4)
                assert show.apply("hide") == "🎬 hide" and page.screenshot(type="png") == base
                page.goto(origin + "/dark.html")                                       # a dark page: the frame paints nothing of its own
                dark = page.screenshot(type="png")
                hidden = eg.CaptureOverlay(page, 1, None)
                hidden.apply(eg.check_overlay({}, {}))
                assert hidden.clean(page) == dark
                page.goto(origin + "/csp.html")
                with pytest.raises(RuntimeError, match="did not start"):
                    eg.CaptureOverlay(page, 1, None).apply(eg.check_overlay({}, {}))
                assert [e for e in errors if "Content-Security-Policy" not in e] == []
                context.close()
        finally:
            browser.close()


OVERLAY_STATE = """() => { const q = s => document.querySelector(s), box = q('[data-ui-capture]'), r = box.getBoundingClientRect();
    return {hidden: box.hidden, step: q('[data-ui-capture-step]').textContent, label: box.getAttribute('aria-label'),
            seed: q('[data-ui-seed]') && q('[data-ui-seed]').value, size: [innerWidth, innerHeight],
            box: [r.x, r.y, r.width, r.height].map(Math.round)} }"""


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_overlay_comes_back_after_a_link_and_a_reload(tmp_path, browser_name):
    """🎬 A same-origin link and a reload at 390x844 and 1440x900: the overlay is on the new page as it was (values, seed, label),
    once; hidden it stays hidden across a reload until a 🎬 shows it; a clean still on the new page is still the page alone."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    meta = "<!doctype html><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\"><style>body{margin:0}</style>"
    (tmp_path / "index.html").write_text(meta + "<h1>one</h1><a id=go href=page2.html>next</a>", encoding="utf-8")
    (tmp_path / "page2.html").write_text(meta + "<h1 id=t2>two</h1><button id=b2>b2</button>", encoding="utf-8")
    with serve_static(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in ((390, 844), (1440, 900)):
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=w < 600, is_mobile=w < 600 and browser_name != "firefox")
                page = context.new_page()
                page.goto(origin + "/index.html")
                show = eg.CaptureOverlay(page, 4, None)
                show.apply(eg.check_overlay({"seed": 3, "label": "Demo"}, {}))
                first = page.frame(name="btk-capture").evaluate(OVERLAY_STATE)
                page.click("#go")                                                      # 🔗 the iframe goes with the old document
                show.after({"click": "#go"})
                got = page.frame(name="btk-capture").evaluate(OVERLAY_STATE)
                assert page.url == origin + "/page2.html" and show.remounts == 1
                assert {**got, "step": "0/4"} == first and got["step"] == "1/4" and got["seed"] == "3" and got["size"] == [w, h]
                page.click("#b2")
                show.after({"click": "#b2"})
                assert page.frame(name="btk-capture").evaluate(OVERLAY_STATE)["step"] == "2/4" and show.remounts == 1
                page.reload()                                                          # 🔄 a reload: the same again
                show.after({"wait": 0})
                got = page.frame(name="btk-capture").evaluate(OVERLAY_STATE)
                assert (got["step"], got["hidden"], show.remounts, page.locator("iframe[name=btk-capture]").count()) == ("3/4", False, 2, 1)
                show.apply("hide")
                page.reload()                                                          # hidden: it stays gone
                base = page.screenshot(type="png")
                show.after({"wait": 0})
                assert page.frame(name="btk-capture") is None and show.remounts == 2 and show.apply("hide") == "🎬 hide"
                show.apply(eg.check_overlay({"seed": 3, "label": "Demo"}, {}))           # shown again by a 🎬 step
                got = page.frame(name="btk-capture").evaluate(OVERLAY_STATE)
                assert (got["step"], got["hidden"], got["seed"]) == ("4/4", False, "3")
                assert show.clean(page) == base and page.screenshot(type="png") != base
                context.close()
        finally:
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ["chromium", "firefox", "webkit"])
def test_overlay_keeps_its_phone_layout_on_a_page_without_a_viewport_meta(tmp_path, browser_name):
    """🎬 On a phone a page without a viewport meta is laid out 980px wide and zoomed out: the overlay's iframe is the screen's size
    (scaled back up), so its layout and box are the ones it has over a page with the meta; on a PC nothing changes."""
    pytest.importorskip("pysaiyanweboo")
    from playwright.sync_api import sync_playwright
    body = "<style>body{margin:0}</style><h1>no viewport meta</h1><p>text</p>"
    (tmp_path / "meta.html").write_text("<meta name=viewport content=\"width=device-width,initial-scale=1\">" + body, encoding="utf-8")
    (tmp_path / "bare.html").write_text(body, encoding="utf-8")
    box = """() => { const f = document.querySelector('iframe[name=btk-capture]'), r = f.getBoundingClientRect();
        return [innerWidth, Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height), getComputedStyle(f).transform !== 'none'] }"""
    with serve_static(tmp_path) as origin, sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            for w, h in ((390, 844), (1440, 900)):
                context = browser.new_context(viewport={"width": w, "height": h}, has_touch=w < 600, is_mobile=w < 600 and browser_name != "firefox")
                page = context.new_page()
                seen = {}
                for name in ("meta", "bare"):
                    page.goto(f"{origin}/{name}.html")
                    eg.CaptureOverlay(page, 1, None).apply(eg.check_overlay({"label": "Demo"}, {}))
                    seen[name] = (page.frame(name="btk-capture").evaluate(OVERLAY_STATE), page.evaluate(box))
                assert seen["bare"][0] == seen["meta"][0] and seen["bare"][0]["size"] == [w, h], seen      # the same layout, the screen's size
                width = page.evaluate("innerWidth")
                scaled = width > w                                                     # a mobile browser lays it out wider and zooms out
                assert seen["meta"][1] == [w, 0, 0, w, h, False] and scaled == (w < 600 and browser_name == "chromium" or scaled and w < 600)
                assert seen["bare"][1] == ([width, 0, 0, width, round(h * width / w), True] if scaled else [w, 0, 0, w, h, False]), seen
                context.close()
        finally:
            browser.close()


@pytest.mark.browser
def test_overlay_survives_navigation_in_a_recording(tmp_path):
    """🎬 Ren's plan — 🎬, a link to page 2, a click there, 🔲, a reload — passes at 390x844 and 1440x900; the receipt counts the remounts."""
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text("<h1>one</h1><a id=go href=page2.html>next</a>", encoding="utf-8")
    (tmp_path / "page2.html").write_text("<h1 id=t2>two</h1><button id=b2>b2</button>", encoding="utf-8")
    steps = [{"overlay": {}}, {"click": "#go"}, {"click": "#b2"}, {"frame": "#t2"}, {"eval": "setTimeout(() => location.reload(), 0)"}, {"wait": 300}]
    shots = [{"label": v, "url": "/index.html", "viewport": v, "steps": steps} for v in ("390x844", "1440x900")]
    out = tmp_path / "nav.gif"
    assert eg.main([str(out), "--serve", str(tmp_path), "--stills", str(tmp_path / "s"), "--plan", str(_plan(tmp_path, shots))]) == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    for shot in receipt["shots"]:
        assert (shot["status"], shot["errors"], shot["overlay"]["remounts"], shot["overlay"]["step"]) == ("pass", [], 2, 5), shot
        assert shot["steps"][1:4] == ["click #go", "click #b2", "🔲 #t2"]


@pytest.mark.browser
def test_gif_only_mark_does_not_capture_an_unused_clean_still(tmp_path, monkeypatch):
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text("<h1 id=t>ok</h1>", encoding="utf-8")

    def forbidden_clean(self, page):
        pytest.fail("GIF-only recording must not capture an unrequested still")

    monkeypatch.setattr(eg.CaptureOverlay, "clean", forbidden_clean)
    out = tmp_path / "only.gif"
    plan = _plan(tmp_path, [{"url": "/index.html", "viewport": "392x320",
                            "steps": [{"overlay": {}}, {"frame": "#t"}]}])
    assert eg.main([str(out), "--serve", str(tmp_path), "--plan", str(plan)]) == 0
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert receipt["summary"] == {"pass": 1, "fail": 0}
    assert receipt["shots"][0]["steps"][-1] == "🔲 #t"
    assert receipt["stills"]["dir"] is None and receipt["stills"]["files"] == []
    assert receipt["transfer"]["screenshots"] == 3
    assert receipt["frames"] == len(gif_blocks(out.read_bytes())["frames"]) >= 2


@pytest.mark.browser
def test_overlay_steps_in_a_recording_and_clean_stills(tmp_path, monkeypatch):
    """🎬 Overlay steps in a plan: notes in the receipt, the overlay in the GIF, the 📸 stills identical to a run without it, missing on a failure."""
    pytest.importorskip("pysaiyanweboo")
    (tmp_path / "index.html").write_text("<h1 id=t>ok</h1><button id=b>go</button>", encoding="utf-8")
    steps = [{"overlay": {"seed": 5, "grid": [{"caption": "📱", "viewport": "390x844"}]}}, {"click": "#b"}, {"frame": "#t"},
             {"overlay": "hide"}, {"overlay": {}}, {"zoom": {"selector": "#b", "steps": 2, "ms": 100, "hold": 100}}, {"overlay": {}},
             {"fill": ["#t", "x"]}]   # a heading is no field: fails
    plain = [s for s in steps if "overlay" not in s]
    out, bare = tmp_path / "with.gif", tmp_path / "without.gif"
    shots = [{"label": "📱", "url": "/index.html", "viewport": "390x844"}, {"label": "🖥️", "url": "/index.html", "viewport": "1440x900"}]
    clock = {"label": "⏱", "url": "/index.html", "viewport": "390x844"}             # the clock starts when the page has loaded
    with monkeypatch.context() as hud:
        states = _mounted_hud_states(hud)
        capture_step = eg.capture_step

        def capture(page, step, *args):
            assert states[-1]["step"]["action"] == "zoom"
            assert states[-1]["toast"]["status"] == "pending"
            return capture_step(page, step, *args)

        hud.setattr(eg, "capture_step", capture)
        assert eg.main([str(out), "--input-hud", "--serve", str(tmp_path), "--stills", str(tmp_path / "a"), "--plan",
                        str(_plan(tmp_path, [{**s, "steps": steps} for s in shots] + [{**clock, "steps": [{"overlay": {}}]}]))]) == 1
    assert eg.main([str(bare), "--serve", str(tmp_path), "--stills", str(tmp_path / "b"), "--plan",
                    str(_plan(tmp_path, [{**s, "steps": plain} for s in shots] + [{**clock, "steps": []}]))]) == 1
    receipt, without = (json.loads(p.with_suffix(".json").read_text(encoding="utf-8")) for p in (out, bare))
    for shot in receipt["shots"][:2]:
        assert re.fullmatch(r"🎬 0/4 · 0:0\d\.\d · waiting", shot["steps"][0]) and shot["steps"][1:4] == ["click #b", "🔲 #t", "🎬 hide"]
        assert re.fullmatch(r"🎬 2/4 · 0:0\d\.\d · found", shot["steps"][4]) and shot["steps"][5] == "🔍 #b"
        assert re.fullmatch(r"🎬 3/4 · 0:0\d\.\d · found", shot["steps"][6]) and len(shot["steps"]) == 7      # the 🔍 counted and found
        assert shot["status"] == "fail" and len(shot["errors"]) == 1 and "fill" in shot["errors"][0]
        assert {k: shot["overlay"][k] for k in ("step", "steps", "detection", "live")} == {"step": 3, "steps": 4, "detection": "missing", "live": True}
    assert re.fullmatch(r"🎬 0/1 · 0:00\.[0-4] · waiting", receipt["shots"][2]["steps"][0]), receipt["shots"][2]["steps"]
    assert [s["overlay"] for s in without["shots"]] == [None] * 3
    files = [f["file"] for f in receipt["stills"]["files"]]
    assert files == [f["file"] for f in without["stills"]["files"]] and len(files) == 5
    assert all((tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes() for f in files)   # 📸 stills never show the overlay
    assert receipt["frames"] > without["frames"]                                       # the GIF does
    monkeypatch.setitem(sys.modules, "pswlib.gif", None)                            # 🪶 the overlay is PySaiyanWeBoo's: a nano run refuses it
    with pytest.raises(RuntimeError, match="overlay"):
        eg.record(tmp_path / "n.gif", eg.check_plan([{**shots[0], "steps": steps}]), serve_dir=tmp_path, stills=tmp_path / "n")


def _plan(tmp_path, shots):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(shots), encoding="utf-8")
    return path


def test_plan_reads_toon_and_json_receipts(tmp_path, monkeypatch):
    """📜 --plan takes a hand-written TOON plan; a JSON plan or receipt (CI passes receipts back) reads the same."""
    from btklib import mechanical_evidence as me
    toon = ROOT / "fixtures" / "layout-pulse-plan.toon"
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"schema": "btk-evidence-gif/2", "plan": me.parse_json_or_toon(toon.read_text("utf-8"))}), encoding="utf-8")
    seen = []

    def record(out, shots, **options):
        seen.append((shots, options.get("plan")))
        raise RuntimeError("recorded")
    monkeypatch.setattr(eg, "record", record)
    monkeypatch.setattr(me, "record", record)
    for plan in (toon, _plan(tmp_path, json.loads(receipt.read_text("utf-8"))["plan"]), receipt):
        with pytest.raises(SystemExit):
            eg.main([str(tmp_path / "a.gif"), "--plan", str(plan)])
        assert me.main([str(tmp_path / "m.gif"), "--plan", str(plan)]) == 1
    assert len(seen) == 6 and all(raw == seen[0][1] for _, raw in seen[2::2])
    assert seen[0][1][0]["steps"][1] == {"layout": {"selectors": ["#a", "#b"], "duration_ms": 350}}
    assert all(shots[0]["label"] == "100 ms partial cover" and shots[0]["url"] == "/layout-pulse.html" for shots, _ in seen)


# ═══ · jsonl digest ══════════════════════════════════════════════════════════════════════════════════════

SCRIPT = ROOT / "btklib" / "jsonl_digest.py"
spec_jsonl_digest = importlib.util.spec_from_file_location("jsonl_digest", SCRIPT)
jsonl_digest = importlib.util.module_from_spec(spec_jsonl_digest)
assert spec_jsonl_digest.loader
spec_jsonl_digest.loader.exec_module(jsonl_digest)

EVENTS = [
    {"source": "terminal-browser", "time": "2026-09-26T01:00:00Z", "event": "terminal_browser_found"},
    {"source": "terminal-browser", "time": "2026-09-26T01:00:01Z", "event": "terminal_browser_start", "argv": ["x"]},
    {"time": "2026-09-26T01:00:05Z", "event": "tool_call", "status": "failed", "detail": "y" * 300},
    {"time": "2026-09-26T01:00:09Z", "event": "terminal_browser_exit", "returncode": 130, "interrupted": True},
]

# A mixed MCP/JSON-RPC log: a request/response pair nested under "message" (inspector/proxy style,
# id 1), two direct top-level pairs (an MCP tool error via result.isError, id 2; a JSON-RPC error
# object, id 3), an unanswered request (id 4), and two notification methods.
RPC_EVENTS = [
    {"time": "2026-09-26T02:00:00Z", "direction": "send",
     "message": {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "search_web", "arguments": {"q": "llm"}}}},
    {"time": "2026-09-26T02:00:01Z", "direction": "recv",
     "message": {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "ok"}]}}},
    {"time": "2026-09-26T02:00:02Z", "jsonrpc": "2.0", "id": 2, "method": "tools/call",
     "params": {"name": "broken_tool", "arguments": {}}},
    {"time": "2026-09-26T02:00:02Z", "jsonrpc": "2.0", "id": 2,
     "result": {"isError": True, "content": [{"type": "text", "text": "boom"}]}},
    {"time": "2026-09-26T02:00:03Z", "jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "erroring_tool", "arguments": {}}},
    {"time": "2026-09-26T02:00:03Z", "jsonrpc": "2.0", "id": 3, "error": {"code": -32000, "message": "boom"}},
    {"time": "2026-09-26T02:00:04Z", "jsonrpc": "2.0", "id": 4, "method": "tools/call",
     "params": {"name": "slow_tool", "arguments": {}}},
    {"jsonrpc": "2.0", "method": "initialized", "params": {}},
    {"jsonrpc": "2.0", "method": "progress", "params": {"progress": 1}},
    {"jsonrpc": "2.0", "method": "progress", "params": {"progress": 2}},
]

# MAKIMONO MAKIMONO_LOG-shaped rows: "jev" judgment-model events plus real JSON-RPC
# traffic in the same file, "at" timestamps with a "+00:00" offset, a dotted "answer.*" path, one
# row missing "backend"/"kind", and one boolean "noul" that --num must ignore.
TRACE_EVENTS = [
    {"at": "2026-09-26T01:00:00.123456+00:00", "event": "jev/backend_answer", "backend": "fixture",
     "prob_source": "scenario", "name": "check_a", "kind": "noul", "answer": {"type": "noul", "noul": 0.92},
     "duration_ms": 12.5, "chat_id": "c1"},
    {"at": "2026-09-26T01:00:00.500000+00:00", "event": "jev/backend_answer", "backend": "fixture",
     "prob_source": "scenario", "name": "check_b", "kind": "choice", "answer": {"type": "choice", "choice": "yes"},
     "duration_ms": 8, "chat_id": "c1"},
    {"at": "2026-09-26T01:00:01.000000+00:00", "event": "jev/route_decision", "backend": "live",
     "prob_source": "model", "name": "check_c", "kind": "score", "answer": {"type": "score", "score": 0.5},
     "duration_ms": 20.25, "chat_id": "c1"},
    {"at": "2026-09-26T01:00:02.000000+00:00", "event": "jev/backend_answer", "backend": "fixture",
     "prob_source": "scenario", "name": "check_d", "kind": "noul", "answer": {"type": "noul", "noul": True},
     "duration_ms": 5, "chat_id": "c1"},
    {"at": "2026-09-26T01:00:03.000000+00:00", "event": "jev/backend_answer",
     "prob_source": "scenario", "name": "check_e", "answer": {"type": "noul"}, "duration_ms": 9.5, "chat_id": "c1"},
]


def lines(records, extra=()):
    return [json.dumps(record) for record in records] + list(extra)


def test_digest_counts_time_range_errors_and_last_lines() -> None:
    report, code = jsonl_digest.digest(lines(EVENTS, ["not json", ""]), source="run.jsonl", last=2, width=40)
    assert code == 0
    out = report.splitlines()
    assert out[0] == "run.jsonl: 4 record(s) (1 unparsable line(s))"
    assert out[1] == "time: 2026-09-26T01:00:00Z .. 2026-09-26T01:00:09Z"
    assert out[2].startswith("by kind: terminal_browser_found 1, terminal_browser_start 1, tool_call 1")
    assert out[3] == "errors: 1"
    assert out[4].startswith('  [2] 2026-09-26T01:00:05Z tool_call: {"status":"failed","detail":"yyy')
    assert len(out[4]) <= 2 + len("[2] 2026-09-26T01:00:05Z tool_call: ") + 40
    assert out[5] == "last 2:"
    assert out[7] == '  [3] 2026-09-26T01:00:09Z terminal_browser_exit: {"returncode":130,"interrupted":true}'


def test_key_option_show_and_errors_by_level() -> None:
    records = [{"type": "user", "level": "info"}, {"type": "assistant", "level": "error", "message": "boom"}]
    report, code = jsonl_digest.digest(lines(records), source="s.jsonl", key="type", last=0, show=(1,))
    assert code == 0
    assert "by type: user 1, assistant 1" in report
    assert "errors: 1\n  [1] assistant: " in report
    assert report.endswith('--- [1] ---\n{\n  "type": "assistant",\n  "level": "error",\n  "message": "boom"\n}')


def test_no_records_is_exit_1_and_bad_show_is_exit_2() -> None:
    assert jsonl_digest.digest(["", "nope"], source="x")[1] == 1
    assert jsonl_digest.digest(lines(EVENTS), source="x", show=(9,))[1] == 2


def test_cli_reads_stdin_without_site_packages() -> None:
    done = cli_args.run_cli(SCRIPT, "-", "--last", "1", python_options=("-S",), stdin="\n".join(lines(EVENTS)))
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("-: 4 record(s)\n")
    assert done.stdout.rstrip().endswith("terminal_browser_exit: {\"returncode\":130,\"interrupted\":true}")




def test_btk_never_passing_statuses_are_errors() -> None:
    records = [
        {"schema": "btk-event/1", "source": "x", "time": "2026-09-26T00:00:00Z",
         "event": "run_end", "status": status}
        for status in ("failed", "error", "interrupted", "blocked", "unavailable")
    ]
    report, code = jsonl_digest.digest(lines(records), source="btk.jsonl", last=0)
    assert code == 0
    assert "errors: 5" in report

# -- JSON-RPC / MCP awareness (default digest) -------------------------------------------------


def test_method_is_a_kind_key_in_the_default_digest() -> None:
    records = [{"time": "2026-09-26T02:00:00Z", "method": "tools/list", "id": 1, "params": {}}]
    report, code = jsonl_digest.digest(lines(records), source="m.jsonl", last=0)
    assert code == 0
    assert "by kind: tools/list 1" in report


def test_is_error_covers_rpc_error_object_and_mcp_tool_error() -> None:
    assert jsonl_digest.is_error({"error": {"code": -32000, "message": "boom"}}) is True
    assert jsonl_digest.is_error({"result": {"isError": True, "content": []}}) is True
    assert jsonl_digest.is_error({"result": {"isError": False, "content": []}}) is False
    assert jsonl_digest.is_error({"result": {"ok": True}}) is False


def test_default_digest_counts_mcp_tool_error_without_pairs() -> None:
    records = [
        {"time": "2026-09-26T02:00:00Z", "id": 2, "method": "tools/call", "params": {"name": "x"}},
        {"time": "2026-09-26T02:00:01Z", "id": 2, "result": {"isError": True, "content": []}},
    ]
    report, code = jsonl_digest.digest(lines(records), source="e.jsonl", last=0)
    assert code == 0
    assert "errors: 1" in report


# -- --pairs -------------------------------------------------------------------------------------


def test_pairs_matches_direct_and_message_nested_requests_to_responses() -> None:
    report, code = jsonl_digest.digest(lines(RPC_EVENTS), source="mcp.jsonl", pairs=True, last=0)
    assert code == 0
    out = report.splitlines()
    # id 1: request/response nested under "message" (inspector/proxy style).
    assert '  [0->1] tools/call name=search_web args={"q":"llm"} -> ok {"content":[{"type":"text","text":"ok"}]} (1s)' in out
    # id 2: direct top-level request/response.
    assert any(line.startswith("  [2->3] tools/call name=broken_tool") for line in out)


def test_pairs_reports_mcp_tool_error_and_json_rpc_error_object() -> None:
    report, code = jsonl_digest.digest(lines(RPC_EVENTS), source="mcp.jsonl", pairs=True, last=0)
    assert code == 0
    assert '[2->3] tools/call name=broken_tool args={} -> ERROR {"isError":true,"content":[{"type":"text","text":"boom"}]}' in report
    assert '[4->5] tools/call name=erroring_tool args={} -> ERROR {"code":-32000,"message":"boom"}' in report


def test_pairs_lists_unanswered_requests_and_counts_notifications() -> None:
    report, code = jsonl_digest.digest(lines(RPC_EVENTS), source="mcp.jsonl", pairs=True, last=0)
    assert code == 0
    assert "[6] tools/call name=slow_tool args={} -> no response" in report
    assert "calls: 4 (2 errors, 1 unanswered), notifications: initialized 1, progress 2" in report




def test_pairs_reused_id_matches_fifo_without_cross_pairing() -> None:
    records = [
        {"time": "2026-09-26T04:00:00Z", "id": 1, "method": "tools/call",
         "params": {"name": "first", "arguments": {}}},
        {"time": "2026-09-26T04:00:01Z", "id": 1, "result": {"value": "first-result"}},
        {"time": "2026-09-26T04:00:02Z", "id": 1, "method": "tools/call",
         "params": {"name": "second", "arguments": {}}},
        {"time": "2026-09-26T04:00:03Z", "id": 1,
         "result": {"isError": True, "content": [{"type": "text", "text": "boom"}]}},
    ]
    report, code = jsonl_digest.digest(lines(records), source="reuse.jsonl", pairs=True, last=0)
    assert code == 0
    assert '[0->1] tools/call name=first args={} -> ok {"value":"first-result"}' in report
    assert '[2->3] tools/call name=second args={} -> ERROR {"isError":true' in report
    assert "calls: 2 (1 errors, 0 unanswered)" in report


def test_pairs_response_before_request_is_not_reused() -> None:
    records = [
        {"time": "2026-09-26T04:10:00Z", "id": 7, "result": {"value": "orphan"}},
        {"time": "2026-09-26T04:10:01Z", "id": 7, "method": "ping", "params": {}},
    ]
    report, code = jsonl_digest.digest(lines(records), source="orphan.jsonl", pairs=True, last=0)
    assert code == 0
    assert "[1] ping -> no response" in report
    assert "calls: 1 (0 errors, 1 unanswered)" in report

def test_pairs_elapsed_time_needs_zone_aware_iso_timestamps_on_both_ends() -> None:
    with_zone = [
        {"time": "2026-09-26T00:00:00.250000+00:00", "method": "ping", "id": 5, "params": {}},
        {"time": "2026-09-26T00:00:00.750000+00:00", "id": 5, "result": {}},
    ]
    report, _ = jsonl_digest.digest(lines(with_zone), source="e.jsonl", pairs=True, last=0)
    assert "[0->1] ping -> ok {} (0.5s)" in report

    naive = [
        {"time": "2026-09-26 00:00:00", "method": "ping", "id": 6, "params": {}},
        {"time": "2026-09-26 00:00:01", "id": 6, "result": {}},
    ]
    report, _ = jsonl_digest.digest(lines(naive), source="n.jsonl", pairs=True, last=0)
    assert report.splitlines()[-1] == "  [0->1] ping -> ok {}"


def test_pairs_respects_width_for_previews() -> None:
    records = [
        {"time": "2026-09-26T03:00:00Z", "method": "tools/call", "id": 9,
         "params": {"name": "wide_tool", "arguments": {"payload": "x" * 100}}},
        {"time": "2026-09-26T03:00:00Z", "id": 9, "result": {"content": "y" * 100}},
    ]
    report, code = jsonl_digest.digest(lines(records), source="w.jsonl", pairs=True, width=20, last=0)
    assert code == 0
    assert "x" * 100 not in report and "y" * 100 not in report
    assert "…" in report
    call_line = next(line for line in report.splitlines() if line.startswith("  [0->1]"))
    assert len(call_line) < 120


def test_cli_pairs_on_stdin_without_site_packages() -> None:
    done = cli_args.run_cli(SCRIPT, "-", "--pairs", "--last", "0", python_options=("-S",),
                            stdin="\n".join(lines(RPC_EVENTS)))
    assert done.returncode == 0, done.stderr
    assert "calls: 4 (2 errors, 1 unanswered), notifications: initialized 1, progress 2" in done.stdout
    assert "[0->1] tools/call name=search_web" in done.stdout


# -- MAKIMONO trace format: "at", --where, --count, --num --------------------------------


def test_at_is_a_time_key() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0)
    assert code == 0
    assert "time: 2026-09-26T01:00:00.123456+00:00 .. 2026-09-26T01:00:03.000000+00:00" in report


def test_where_filters_records_before_digesting_including_dotted_path() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0,
                                       where=(("event", "jev/backend_answer"),))
    assert code == 0
    assert "t.jsonl: 4 record(s)" in report
    assert "by kind: jev/backend_answer 4" in report  # jev/route_decision (check_c) is filtered out

    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0,
                                       where=(("answer.type", "noul"),))
    assert code == 0
    assert "t.jsonl: 3 record(s)" in report  # check_a, check_d, check_e


def test_where_with_no_matches_is_exit_1() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", where=(("event", "nope"),))
    assert code == 1
    assert "0 record(s) match --where" in report


def test_count_reports_top_values_with_missing_bucket() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0, count_fields=("backend",))
    assert code == 0
    assert "count backend: fixture 3, live 1, (missing) 1" in report


def test_num_ignores_bool_and_handles_dotted_path_and_missing_values() -> None:
    # answer.noul: check_a=0.92 (float), check_d=True (bool, ignored), check_b/c/e have no "noul" key.
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0, num_fields=("answer.noul",))
    assert code == 0
    assert "num answer.noul: n=1 min=0.92 median=0.92 mean=0.92 max=0.92" in report


def test_num_computes_min_median_mean_max_over_a_field() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0, num_fields=("duration_ms",))
    assert code == 0
    # sorted durations: 5, 8, 9.5, 12.5, 20.25 -> median is the middle value (20.25 excluded by no --where
    # here, so all 5 rows count).
    assert "num duration_ms: n=5 min=5 median=9.5 mean=11.05 max=20.25" in report




def test_num_ignores_non_finite_values() -> None:
    records = [{"x": 1.5}, {"x": float("nan")}, {"x": float("inf")}, {"x": float("-inf")}]
    report, code = jsonl_digest.digest(lines(records), source="n.jsonl", last=0, num_fields=("x",))
    assert code == 0
    assert "num x: n=1 min=1.5 median=1.5 mean=1.5 max=1.5" in report

def test_num_with_no_numeric_values() -> None:
    report, code = jsonl_digest.digest(lines(TRACE_EVENTS), source="t.jsonl", last=0, num_fields=("chat_id",))
    assert code == 0
    assert "num chat_id: (no numeric values)" in report


def test_cli_where_bad_syntax_is_exit_2() -> None:
    done = cli_args.run_cli(SCRIPT, "-", "--where", "no-equals-sign", python_options=("-S",),
                            stdin="\n".join(lines(TRACE_EVENTS)))
    assert done.returncode == 2
    assert "error:" in done.stderr


# ═══ · pytest btk events ═════════════════════════════════════════════════════════════════════════════════
# Exercise btklib/pytest_btk_events.py the way a project actually loads it:
# as a real, separate `pytest -p pytest_btk_events` subprocess against a tiny
# temp test file. No pytester plugin is used or required.

FIXTURE_TESTS = '''
import pytest

def test_pass():
    assert True

def test_fail():
    assert False

def test_skip():
    pytest.skip("not relevant here")

@pytest.mark.skip(reason="marker skip, evaluated during setup")
def test_marker_skip():
    assert True

@pytest.fixture
def broken_fixture():
    raise RuntimeError("fixture setup boom")

def test_setup_error(broken_fixture):
    assert True
'''


def _env_with_scripts_on_path():
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
    return env


def _read_events(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_opt_in_writes_nothing_without_the_flag(tmp_path):
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text(FIXTURE_TESTS, encoding="utf-8")
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(
        cli_args.pytest_command([str(test_file)], quiet=True, extra=("-p", "btklib.pytest_btk_events")), env=env)

    # The plugin loaded (no import error) and ran the tests normally: no
    # --btk-events path was given, so it must not write anywhere on its own.
    assert result.returncode == 1, result.stdout + result.stderr  # test_fail + test_setup_error
    assert "Error" not in result.stderr
    assert not any(tmp_path.glob("*.jsonl"))


def test_records_one_event_per_test_with_the_right_status_and_phase(tmp_path):
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text(FIXTURE_TESTS, encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command(
        [str(test_file)], quiet=True, extra=("-p", "btklib.pytest_btk_events", "--btk-events", str(events_path))), env=env)

    assert result.returncode == 1, result.stdout + result.stderr  # test_fail + test_setup_error
    assert events_path.is_file()
    events = _read_events(events_path)
    assert all(event["schema"] == "btk-event/1" for event in events)
    assert all(event["source"] == "pytest-btk-events" for event in events)

    by_test = {
        event["test_id"].rsplit("::", 1)[-1]: event
        for event in events
        if event["event"] == "test_result"
    }
    # test_result events carry the pytest report phase in "phase", not
    # "stage": "stage" is reserved for btk_events.STAGES.
    assert all("stage" not in event for event in events)
    assert by_test["test_pass"]["status"] == "passed"
    assert by_test["test_pass"]["phase"] == "call"
    assert by_test["test_fail"]["status"] == "failed"
    assert by_test["test_fail"]["phase"] == "call"
    # A runtime pytest.skip() inside the test body is reported at the "call" phase.
    assert by_test["test_skip"]["status"] == "skipped"
    assert by_test["test_skip"]["phase"] == "call"
    # A skip marker is evaluated before the test body ever runs: "setup" phase.
    assert by_test["test_marker_skip"]["status"] == "skipped"
    assert by_test["test_marker_skip"]["phase"] == "setup"
    assert by_test["test_setup_error"]["status"] == "error"
    assert by_test["test_setup_error"]["phase"] == "setup"
    assert "boom" in by_test["test_setup_error"]["message"]

    events_by_name = [event["event"] for event in events]
    assert events_by_name[0] == "session_start"
    summary = next(event for event in events if event["event"] == "session_summary")
    assert summary["status"] == "failed"
    assert summary["returncode"] == 1
    assert summary["count_passed"] == 1
    assert summary["count_failed"] == 1
    assert summary["count_skipped"] == 2
    assert summary["count_error"] == 1


@pytest.mark.parametrize("raw", [b"<testsuite>", b"<!DOCTYPE testsuite><testsuite/>"])
def test_junit_bridge_rejects_invalid_xml_before_identity_import(raw):
    with pytest.raises(ValueError):
        parse_xml_element(raw)


def test_same_child_junit_xprobe_and_btk_bridge(tmp_path):
    """JUnit compact identity complements native phase evidence; neither is input."""
    vendor = ROOT / "tests" / "vendor" / "xprobe"
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    entries = {entry["destination"]: entry for entry in lock["files"]}
    xprobe = entries["tests/vendor/xprobe/xprobe.py"]
    assert xprobe["repository"] == "myon-bioinformatics/xprobe"
    for name in ("xprobe.py", "LICENSE"):
        entry = entries["tests/vendor/xprobe/" + name]
        data = (vendor / name).read_bytes()
        assert hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() == entry["blob_sha"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    xprobe = cli_args.load_vendored("btk_xprobe", vendor / "xprobe.py")

    # Synthetic sentinels prove raw diagnostics/parameter labels stay local.
    fixture = FIXTURE_TESTS.replace(
        "def test_fail():\n    assert False",
        '@pytest.mark.parametrize("value", ["PARAMETER_SENTINEL"], ids=["PARAMETER_SENTINEL"])\n'
        'def test_fail(value):\n    print("STDOUT_SENTINEL")\n    assert False, "ASSERTION_SENTINEL"',
    ).replace("fixture setup boom", "SETUP_SENTINEL")
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text(fixture, encoding="utf-8")
    evidence = Path(os.environ.get("FAILURE_EVIDENCE_DIR", tmp_path / "evidence")).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    events_path = evidence / "btk-events.jsonl"
    junit_path = evidence / "junit.xml"
    repository = "myon-bioinformatics/browser-test-kit"
    run_id = "controlled-bridge"
    env = _env_with_scripts_on_path()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_ADDOPTS="")
    plain = cli_args.run_command(cli_args.pytest_command(["test_fixture.py"], quiet=True, extra=(
        "--rootdir", str(tmp_path), "-p", "btklib.pytest_btk_events", "--btk-events", str(tmp_path / "plain-events.jsonl"),
        "--btk-events-project", repository, "--btk-events-run-id", run_id)), cwd=tmp_path, env=env, timeout=60)
    result = cli_args.run_command(cli_args.pytest_command(["test_fixture.py"], quiet=True, extra=(
        "--rootdir", str(tmp_path), "-p", "btklib.pytest_btk_events", "--btk-events", str(events_path),
        "--btk-events-project", repository, "--btk-events-run-id", run_id,
        "--junitxml", str(junit_path), "-o", "junit_logging=all")), cwd=tmp_path, env=env, timeout=60)
    (evidence / "exit.json").write_text(
        json.dumps({"without_junit": plain.returncode, "with_junit": result.returncode}),
        encoding="utf-8",
    )
    assert plain.returncode == result.returncode == 1, plain.stdout + plain.stderr + result.stdout + result.stderr
    events = _read_events(events_path)
    assert all(e["schema"] == "btk-event/1" and e["project"] == repository
               and e["run_id"] == run_id for e in events)
    summary = next(e for e in events if e["event"] == "session_summary")
    assert (summary["status"], summary["returncode"]) == ("failed", 1)
    results = {e["test_id"]: e for e in events if e["event"] == "test_result"}
    raw = junit_path.read_bytes()
    root = parse_xml_element(raw)
    imported = xprobe.cases_from_junit(root, repository=repository, report_id=run_id)
    assert imported["truncated"] is False
    # The old text entry must not silently survive the coordinated vendor update.
    with pytest.raises(TypeError, match="ElementTree root"):
        xprobe.cases_from_junit(raw.decode("utf-8"))
    cases = imported["cases"]
    assert len(cases) == 2
    expected = {"test_fail": ("failure", "failed", "call"),
                "test_setup_error": ("error", "error", "setup")}
    # Fixture-local, exact raw identity mapping; not a generic nodeid parser.
    junit_tests = {tc.attrib["name"]: tc for tc in root.iter("testcase")}
    for case in cases:
        value = case["value"]
        kind, status, phase = expected[value["test"]]
        raw_name = ("test_fail[PARAMETER_SENTINEL]" if value["test"] == "test_fail"
                    else "test_setup_error")
        tc = junit_tests[raw_name]
        assert tc.attrib["classname"] == value["class"] == "test_fixture"
        assert tc.find(kind) is not None
        assert value == {"test": value["test"], "class": "test_fixture", "kind": kind}
        event = results["test_fixture.py::" + raw_name]
        assert (event["status"], event["phase"]) == (status, phase)
        assert "stage" not in event  # pytest phase must not become a BTK stage
        assert case["context"] == {"repository": repository, "commit_sha": None,
                                   "report_id": run_id}
    assert {c["value"]["test"] for c in cases} == set(expected)
    assert sum(e["status"] == "skipped" for e in results.values()) == 2
    compact = xprobe.corpus_to_json(cases)
    (evidence / "compact.json").write_text(compact, encoding="utf-8")
    assert xprobe.corpus_from_json(compact) == cases
    for sentinel in ("PARAMETER_SENTINEL", "STDOUT_SENTINEL", "ASSERTION_SENTINEL", "SETUP_SENTINEL"):
        assert sentinel.encode("utf-8") in raw
        assert sentinel not in compact
    assert "Traceback" not in compact

    board = run_board( events_path, "--json", python_options=("-S",), timeout=60)
    (evidence / "board.json").write_text(board.stdout, encoding="utf-8")
    assert board.returncode == 1, board.stdout + board.stderr
    stats = json.loads(board.stdout)
    assert stats["exit_code"] == 1
    assert stats["blocking_statuses"] == ["error", "failed"]
    assert stats["counts_by_status"] == {"passed": 1, "failed": 1, "error": 1, "skipped": 2}
    assert stats["test_failures"]["test_fixture.py::test_fail[PARAMETER_SENTINEL]"]["status"] == "failed"
    assert stats["test_failures"]["test_fixture.py::test_setup_error"]["status"] == "error"
    assert stats["session_summaries"][0]["returncode"] == 1
    assert stats["first_failure_by_stage"] == {}  # phases remain in the source stream
    assert stats["malformed_lines"] == 0


def test_btk_events_path_is_truncated_by_default(tmp_path):
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text("def test_pass():\n    assert True\n", encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    events_path.write_text("stale content from a previous run\n", encoding="utf-8")
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command(
        [str(test_file)], quiet=True, extra=("-p", "btklib.pytest_btk_events", "--btk-events", str(events_path))), env=env)

    assert result.returncode == 0, result.stdout + result.stderr
    text = events_path.read_text(encoding="utf-8")
    assert "stale content from a previous run" not in text
    events = _read_events(events_path)
    assert events[0]["event"] == "session_start"


def test_btk_events_append_flag_keeps_appending(tmp_path):
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text("def test_pass():\n    assert True\n", encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    command = cli_args.pytest_command([str(test_file)], quiet=True, extra=(
        "-p", "btklib.pytest_btk_events", "--btk-events", str(events_path), "--btk-events-append"))
    first = cli_args.run_command(command, env=env)
    assert first.returncode == 0, first.stdout + first.stderr
    second = cli_args.run_command(command, env=env)
    assert second.returncode == 0, second.stdout + second.stderr

    events = _read_events(events_path)
    session_starts = [event for event in events if event["event"] == "session_start"]
    assert len(session_starts) == 2  # both runs' events are present, nothing truncated


def test_xfail_maps_to_skipped(tmp_path):
    test_file = tmp_path / "test_xfail.py"
    test_file.write_text(
        "import pytest\n\n@pytest.mark.xfail(reason='known issue')\ndef test_expected_to_fail():\n    assert False\n",
        encoding="utf-8",
    )
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command(
        [str(test_file)], quiet=True, extra=("-p", "btklib.pytest_btk_events", "--btk-events", str(events_path))), env=env)

    assert result.returncode == 0, result.stdout + result.stderr  # xfail does not fail the session
    events = _read_events(events_path)
    test_result = next(event for event in events if event["event"] == "test_result")
    assert test_result["status"] == "skipped"
    assert test_result["phase"] == "call"


def test_project_and_run_id_are_recorded_on_every_event(tmp_path):
    test_file = tmp_path / "test_fixture.py"
    test_file.write_text("def test_pass():\n    assert True\n", encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command([str(test_file)], quiet=True, extra=(
        "-p", "btklib.pytest_btk_events", "--btk-events", str(events_path),
        "--btk-events-project", "demo-project", "--btk-events-run-id", "run-123")), env=env)
    assert result.returncode == 0, result.stdout + result.stderr

    events = _read_events(events_path)
    assert all(event["project"] == "demo-project" for event in events)
    assert all(event["run_id"] == "run-123" for event in events)


def test_no_tests_collected_reports_session_summary_failed(tmp_path):
    test_file = tmp_path / "test_empty.py"
    test_file.write_text("# no tests here\n", encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command(
        [str(test_file)], quiet=True, extra=("-p", "btklib.pytest_btk_events", "--btk-events", str(events_path))), env=env)

    assert result.returncode == 5, result.stdout + result.stderr  # pytest: no tests collected
    events = _read_events(events_path)
    summary = next(event for event in events if event["event"] == "session_summary")
    assert summary["status"] == "failed"
    assert summary["returncode"] == 5


@pytest.mark.parametrize("interrupt", [
    pytest.param("raise KeyboardInterrupt", id="exception"),
    pytest.param(
        "import signal\n"
        "    signal.signal(signal.SIGINT, signal.default_int_handler)\n"
        "    signal.raise_signal(signal.SIGINT)",
        id="sigint",
    ),
])
def test_keyboard_interrupt_is_reported_as_interrupted_at_session_finish(tmp_path, interrupt):
    # Interrupt inside the running test, not from a racing parent after
    # session_start. This exercises pytest's actual hook and exit status.
    test_file = tmp_path / "test_interrupt.py"
    test_file.write_text("def test_interrupt():\n    " + interrupt + "\n", encoding="utf-8")
    events_path = tmp_path / "btk-events.jsonl"
    env = _env_with_scripts_on_path()

    result = cli_args.run_command(cli_args.pytest_command(
        [str(test_file)], quiet=True,
        extra=("-p", "btklib.pytest_btk_events", "--btk-events", str(events_path))),
        cwd=tmp_path, env=env, timeout=15)

    assert result.returncode == 2, result.stdout + result.stderr
    events = _read_events(events_path)
    assert events[0]["event"] == "session_start"
    summaries = [event for event in events if event["event"] == "session_summary"]
    assert len(summaries) == 1
    assert summaries[0]["status"] == "interrupted"
    assert summaries[0]["returncode"] == 2
    assert not any(event.get("status") == "passed" for event in events)


# ═══ · browser test kit image diff ═══════════════════════════════════════════════════════════════════════

FIXTURES = ROOT / "tests" / "fixtures" / "image_diff"
GOLDEN = parse_toon((FIXTURES / "golden.toon").read_text(encoding="utf-8"))
BROWSER_TEST_KIT_IMAGE_DIFF_SCRIPT = ROOT / "btklib" / "image_diff.py"
from btklib import image_backend, image_diff
png_module = image_backend.load_backend()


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



def test_dark_foreground_overlap_does_not_reward_white_page() -> None:
    Image = image_backend.load_backend().Image
    page = Image.new("RGBA", (100, 100), (255, 255, 255, 255))
    blank = page.copy()
    for x in range(10, 20):
        page.putpixel((x, 15), (0, 0, 0, 255))
    partial = page.copy()
    partial.putpixel((19, 15), (255, 255, 255, 255))
    partial.putpixel((20, 15), (0, 0, 0, 255))
    observed = image_diff.dark_foreground_overlap(page, partial)
    assert observed["iou"] == 9 / 11
    assert observed["reference_coverage"] == observed["candidate_coverage"] == 0.9
    assert observed["reference_bbox"] == (10, 15, 20, 16)
    assert observed["candidate_bbox"] == (10, 15, 21, 16)
    assert image_diff.compare(page, blank)["ratio"] == .001
    empty = image_diff.dark_foreground_overlap(page, blank)
    assert empty["status"] == "candidate_empty" and empty["iou"] == 0
    assert empty["candidate_coverage"] is None and empty["reference_coverage"] == 0
    assert image_diff.dark_foreground_overlap(blank, blank)["iou"] is None
    assert image_diff.dark_foreground_overlap(blank, page)["status"] == "reference_empty"
    assert image_diff.dark_foreground_overlap(page, Image.new("RGBA", (1, 1)))["status"] == "size_mismatch"



def test_dark_foreground_all_three_pixel_masks_match_set_algebra() -> None:
    Image = image_backend.load_backend().Image
    for ref_bits in range(8):
        for out_bits in range(8):
            a = Image.new("RGBA", (3, 1), (255, 255, 255, 255))
            b = a.copy()
            ref = {x for x in range(3) if ref_bits & (1 << x)}
            out = {x for x in range(3) if out_bits & (1 << x)}
            for im, marks in ((a, ref), (b, out)):
                for x in marks:
                    im.putpixel((x, 0), (0, 0, 0, 255))
            result = image_diff.dark_foreground_overlap(a, b)
            inter, union = len(ref & out), len(ref | out)
            assert result["intersection_pixels"] == inter and result["union_pixels"] == union
            assert result["iou"] == (inter / union if union else None)
            assert result["reference_coverage"] == (inter / len(ref) if ref else None)
            assert result["candidate_coverage"] == (inter / len(out) if out else None)

def test_dark_foreground_alpha_threshold_clip_and_cli(tmp_path: Path) -> None:
    Image = image_backend.load_backend().Image
    a = Image.new("RGBA", (5, 1), (255, 255, 255, 255))
    for i, rgba in enumerate(((0, 0, 0, 0), (0, 0, 0, 128), (127, 127, 127, 255),
                              (128, 128, 128, 255), (255, 255, 255, 255))):
        a.putpixel((i, 0), rgba)
    r = image_diff.dark_foreground_overlap(a, a, threshold=128)
    assert r["reference_pixels"] == 2 and r["reference_bbox"] == (1, 0, 3, 1)
    assert r["iou"] == 1
    assert image_diff.dark_foreground_overlap(a, a, clip=(2, 0, 2, 1))["reference_bbox"] == (0, 0, 1, 1)
    for threshold in (0, True, 256):
        with pytest.raises(ValueError, match="dark threshold"):
            image_diff.dark_foreground_overlap(a, a, threshold=threshold)
    b = a.copy()
    b.putpixel((1, 0), (255, 255, 255, 255))
    a_path, b_path = tmp_path / "a.png", tmp_path / "b.png"
    a.save(str(a_path))
    b.save(str(b_path))
    args = (str(a_path), str(b_path), "--dark-threshold", "128")
    assert run_image_diff(*args, "--min-iou", "0.5").returncode == 0
    proc = run_image_diff(*args, "--min-iou", "0.5001")
    assert proc.returncode == 1 and "iou=0.5" in proc.stdout
    assert run_image_diff(*args, "--tolerance", "1").returncode == 2
    assert run_image_diff(str(a_path), str(b_path), "--min-iou", "0.5").returncode == 2
    blank_path = tmp_path / "blank.png"
    Image.new("RGBA", (5, 1), (255, 255, 255, 255)).save(str(blank_path))
    assert run_image_diff(str(blank_path), str(blank_path), "--dark-threshold", "128", "--min-iou", "0").returncode == 1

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


def test_missing_png_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    left = FIXTURES / "square_4.png"
    missing = tmp_path / "missing_png.py"
    monkeypatch.setattr(image_backend, "_backend_path", lambda: missing)
    with pytest.raises(ValueError, match="vendored png.py is missing"):
        image_diff.load(str(left))


def test_locked_image_backend_rejects_a_different_source(tmp_path, monkeypatch):
    image_backend.load_backend()
    other = tmp_path / "png.py"
    other.write_text("raise AssertionError('must not execute the other source')")
    monkeypatch.setattr(image_backend, "_backend_path", lambda: other)
    with pytest.raises(ValueError, match="already bound to another source"):
        image_backend.load_backend()


def test_missing_png_cli_exit_two() -> None:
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
        from btklib import image_backend
        image_backend._backend_path = lambda: Path({repr(str(ROOT / "missing-png.py"))})
        raise SystemExit(mod.main([{repr(str(left))}, {repr(str(left))}]))
        """
    )
    proc = cli_args.run_command(cli_args.Command((sys.executable, "-c", code)), cwd=ROOT)
    assert proc.returncode == 2
    assert "png" in proc.stderr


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
    base = png_module.Image.new("RGBA", (2, 1), (100, 100, 100, 100))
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


@pytest.mark.parametrize("version", [(3, 10), (3, 11)])
def test_unsupported_python_fails_before_backend(monkeypatch, capsys, version):
    from btklib import browser_matrix
    from unittest.mock import Mock

    monkeypatch.setattr(image_backend.sys, "version_info", version)
    resolve = Mock(side_effect=AssertionError("must not resolve backend"))
    monkeypatch.setattr(image_backend, "_backend_path", resolve)
    with pytest.raises(ValueError, match="Python >=3.12 is required"):
        image_diff.load("does-not-exist.png")
    with pytest.raises(ValueError, match="Python >=3.12 is required"):
        browser_matrix.encode_png(1, 1, bytes(4))
    assert image_diff.main(["does-not-exist.png", "does-not-exist.png"]) == 2
    assert "Python >=3.12 is required" in capsys.readouterr().err
    resolve.assert_not_called()


def test_vendored_png_matches_lock() -> None:
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    entry = next(
        e for e in lock["files"]
        if e["destination"] == "vendor/png.py"
    )
    data = (ROOT / "vendor/png.py").read_bytes()
    import hashlib
    assert entry["sha256"] == hashlib.sha256(data).hexdigest()
    assert entry["ref"] == "main"  # 🔁 own sources follow main

def _tiny_png(width, height, color):
    return png_module.Image.new("RGBA", (width, height), color)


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
    regions = {"#a": [0, .5, 1, .5]}
    steps = [{"layout": ["#a", "#b", "#missing", "button"]},
             {"eval": """() => {
                 if (document.querySelector('[data-btk-frame=once]')) throw Error('stale intersection');
                 document.querySelector('#b').style.left = '100px';
             }"""}, {"layout": {"selectors": ["#a", "#b"], "hit_regions": regions}}]
    out = demo / "layout.gif"
    assert eg.main([str(out), "--serve", str(demo), "--plan",
                    str(_plan(demo, [{"url": "/index.html", "steps": steps}]))]) == 1
    shot, = json.loads(out.with_suffix(".json").read_text())["shots"]
    failed, passed = shot["layout_checks"]
    assert failed["overlaps"] == [{"selectors": ["#a", "#b"], "x": 80, "y": 30, "width": 20, "height": 40}]
    assert failed["unmatched"] == [{"selector": "#missing", "count": 0}, {"selector": "button", "count": 2}]
    assert passed["step"] == 3 and passed["ok"] and shot["status"] == "fail"
    assert passed["hit_regions"] == regions
    assert len(gif_blocks(out.read_bytes())["frames"]) >= 3


@pytest.mark.browser
@pytest.mark.parametrize("with_pswb", [False, True], ids=["stills-only", "gif-and-stills"])
def test_layout_stills_keep_diagnostics_and_frame_step_order(tmp_path, monkeypatch, with_pswb):
    if with_pswb:
        pytest.importorskip("pysaiyanweboo")
    else:
        monkeypatch.setitem(sys.modules, "pysaiyanweboo", None)
        monkeypatch.setitem(sys.modules, "pswlib.gif", None)
    (tmp_path / "index.html").write_text(
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<style>button{position:fixed;top:32px;width:96px;height:48px}#a{left:16px}#b{left:64px}</style>'
        '<button id=a>A</button><button id=b>B</button>', encoding="utf-8")
    steps = [{"layout": ["#a", "#b"]}, {"frame": "#b"},
             {"eval": "() => { document.querySelector('#b').style.left = '200px'; }"},
             {"layout": {"selectors": ["#a", "#b"], "duration_ms": 64}}]
    plan = _plan(tmp_path, [{"label": "Layout", "url": "/index.html", "viewport": "392x320", "steps": steps}])
    out, stills = tmp_path / "layout.gif", tmp_path / "stills"
    states = _mounted_hud_states(monkeypatch)
    assert eg.main([str(out), "--input-hud", "--serve", str(tmp_path), "--plan", str(plan),
                    "--stills", str(stills), "--sha", "e" * 40]) == 1
    receipt = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert (receipt["gif"] is not None) == with_pswb and out.is_file() == with_pswb
    measured, recovered = receipt["shots"][0]["layout_checks"]
    assert "occluded:#a" in measured["failed"] and recovered["ok"]
    assert [(s["toast"]["status"], s["hit_test"]["status"]) for s in states
            if s["step"]["action"] == "layout"] == [("fail", "occluded"), ("ok", "hit")]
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
    for name in ("layout-pulse.html", "layout-pulse-plan.toon"):
        (demo / name).write_bytes((ROOT / "fixtures" / name).read_bytes())
    out = demo / "pulse.gif"
    assert eg.main([str(out), "--serve", str(demo), "--plan", str(demo / "layout-pulse-plan.toon"),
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

@pytest.mark.parametrize("bg", [(0, 0, 0), (255, 255, 255), (17, 42, 93)])
def test_rgba_metrics_distinguishes_invisible_color_from_identical_bytes(bg):
    from btklib.rgba import metrics

    reference = (2, 1, bytearray((11, 22, 33, 0, 9, 8, 7, 255)))
    candidate = (2, 1, bytes((44, 55, 66, 0, 9, 8, 7, 255)))
    original = bytes(reference[2])
    assert metrics(reference, candidate, bg) == {
        'rgb_mae': 0.0, 'rgb_rmse': 0.0, 'alpha_mae': 0.0,
        'exact_rgba_pixels': 1, 'pixels': 2,
    }
    assert metrics(reference, reference, bg)['exact_rgba_pixels'] == 2
    assert bytes(reference[2]) == original


def test_rgba_metrics_does_not_skip_a_change_on_only_one_alpha():
    from btklib.rgba import metrics

    a = (1, 1, bytes((255, 0, 0, 0)))
    b = (1, 1, bytes((255, 0, 0, 255)))
    out = metrics(a, b, (0, 0, 0))
    assert out['rgb_mae'] == 85.0
    assert out['alpha_mae'] == 255.0
    assert out['exact_rgba_pixels'] == 0
