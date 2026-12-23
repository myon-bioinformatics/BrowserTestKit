"""Repository contracts: workflows, vendor CI, btk fetch/plan and python -m entry points (lock bytes, action and parent pins: test_fleet.py)."""

import ast
import base64
import hashlib
import importlib.util
import io
import json
import re
import shlex
import subprocess
import sys
import tarfile
import urllib.request
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import btk
from btklib.vendor_sources import cli_args
import fleet_check


def test_python_compatibility_lanes_keep_their_executable_support_checks():
    jobs = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())['jobs']
    assert jobs['stdlib']['strategy']['matrix']['python'] == ['3.12']
    commands = '\n'.join(step.get('run', '') for step in jobs['stdlib']['steps'])
    assert 'python -S -m unittest discover -s tests/stdlib' in commands
    assert 'uv pip install --no-deps .' in commands
    assert 'python -S -m btklib.image_diff --help' in commands
    floor = jobs['development-floor']['steps']
    assert next(step for step in floor if step.get('uses', '').startswith('astral-sh/setup-uv@'))['with']['python-version'] == '3.12'
    commands = [step['run'] for step in floor if 'run' in step]
    assert 'uv sync --locked' in commands
    # 3.12 is backing evidence: the floor inspects the built wheel; the browserless suite runs once, on 3.15.
    test_command = "uv run --no-sync python -m pytest tests/python/test_python_support.py -q"
    assert commands.index('uv build') < commands.index(test_command)
    assert not any("tests/python -q" in command for command in commands)
    assert any(step.get('run') == 'python -S -m btklib.image_diff --help' for step in floor)


# ═══ · browser pages dependencies ════════════════════════════════════════════════════════════════════════
# Keep render dependencies in the locked, no-dev browser lanes.

def _has_browser_mark(source):
    return any(isinstance(node, ast.Attribute) and node.attr == "browser"
               and isinstance(node.value, ast.Attribute) and node.value.attr == "mark"
               for node in ast.walk(ast.parse(source)))


SENTINEL_RUN = (
    "python -S build/sentinel-deps/erroroadrunner/erroroadrunner.py run --timeout 900 --summary"
    " --junit test-results/junit/python-browser-shard${{ matrix.shard }}-3.15.xml"
    " --report-json build/sentinel/sentinel.json --facts-json build/sentinel/sentinel-facts.json"
    ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
    ' --expect "keeps_talking=longest_silence_seconds < 300"')
SENTINEL_SOURCES = {
    "erroroadrunner": ("Err-o-RoadRunner", ["/erroroadrunner.py", "/errlib/", "/pyproject.toml"]),
    "nagoyaction": ("NagoyAction", ["/nagoyaction.py", "/nagoyalib/__init__.py", "/nagoyalib/role_tests.py",
                                    "/nagoyalib/parallel.py", "/vendor/cli_args.py"]),
    "onto": ("ONTO", ["/onto.py"]),
    "pythdragoras": ("PythDRagoras", ["/pythlib/conditions.py"]),
    "sakanalytics": ("SakAnalytics", ["/sakalib/metrics.py"])}


def _assert_sentinel(job):
    """The Chromium suite is watched by EoRR; NagoyAction gates the declared propositions right after it."""
    steps = job["steps"]
    run = _step(job, "Run Python browser tests with JUnit (Chromium only)")
    assert not run.get("timeout-minutes") and job["timeout-minutes"] == 30 and job["runs-on"] == "ubuntu-26.04"
    for key, (repository, files) in SENTINEL_SOURCES.items():
        fetch = [s for s in steps if s.get("with", {}).get("path") == f"build/sentinel-deps/{key}"]
        assert len(fetch) == 1, key
        fetch = fetch[0]
        assert fetch["uses"].startswith("actions/checkout@") and not fetch.get("if")
        assert fetch["with"]["repository"] == f"myon-bioinformatics/{repository}" and fetch["with"]["ref"] == "main"
        assert fetch["with"]["persist-credentials"] is False and fetch["with"]["sparse-checkout-cone-mode"] is False
        assert fetch["with"]["sparse-checkout"].split() == files
        assert steps.index(fetch) < steps.index(run)
    gate = _step(job, "Gate the suite observation on its declared propositions")
    observed = "${{ !cancelled() && hashFiles('build/sentinel/sentinel-facts.json') != '' }}"
    assert steps.index(gate) == steps.index(run) + 1
    assert gate["if"] == observed and not gate.get("continue-on-error")
    assert shlex.split(gate["run"]) == shlex.split(
        "python -S build/sentinel-deps/nagoyaction/nagoyaction.py role-report build/sentinel/sentinel-facts.json"
        " --observation run=build/sentinel/sentinel-facts.json"
        ' --scope "${{ github.run_id }}/attempt-${{ github.run_attempt }}/chromium-shard${{ matrix.shard }}-py3.15"'
        " --onto-source build/sentinel-deps/onto/onto.py"
        " --pyth-source build/sentinel-deps/pythdragoras/pythlib/conditions.py"
        " --saka-source build/sentinel-deps/sakanalytics/sakalib/metrics.py"
        " --report build/sentinel/role-report.json")
    kept = _upload(job, "sentinel-python-browser-shard${{ matrix.shard }}-3.15")
    assert steps.index(kept) == steps.index(gate) + 1
    assert kept["if"] == observed and not kept.get("continue-on-error")
    assert kept["with"]["path"] == "build/sentinel/" and kept["with"]["if-no-files-found"] == "error"
    # The JUnit keeps its name, path and always() upload after the watched step.
    junit = _upload(job, "junit-python-browser-shard${{ matrix.shard }}-3.15")
    assert steps.index(kept) < steps.index(junit) and junit["if"] == "always()"
    assert junit["with"]["path"] == "test-results/junit/python-browser-shard${{ matrix.shard }}-3.15.xml"
    assert junit["with"]["if-no-files-found"] == "error"


def _assert_browser_groups(workflow):
    for name in ("python-browser", "python-browser-optional"):
        job = workflow["jobs"][name]
        runs = [s["run"] for s in job["steps"] if "run" in s]
        commands = [line.strip() for run in runs for line in run.splitlines()
                    if "uv run " in line]
        assert commands, name
        for command in commands:
            assert "--locked --no-dev --group browser-test --group pages python" in command
        tests = [s for s in job["steps"] if "python -m pytest" in s.get("run", "")]
        assert len(tests) == 1
        step = tests[0]
        assert not job.get("continue-on-error") and not step.get("continue-on-error")
        assert not step.get("if")
        target = "${{ matrix.files }}"
        suffix = ('-m browser --junitxml=test-results/junit/python-browser-shard${{ matrix.shard }}-3.15.xml'
                  if name == "python-browser" else
                  '-m browser -k "firefox or webkit" --junitxml=test-results/junit/python-browser-${{ matrix.lane }}-3.15.xml')
        # 🐺 Only the Chromium shards are watched: the sentinel prefix wraps the same pytest command and keeps its exit code.
        prefix = (SENTINEL_RUN + " -- ") if name == "python-browser" else ""
        assert shlex.split(step["run"]) == shlex.split(
            prefix + "uv run --locked --no-dev --group browser-test --group pages python -m pytest " + target + " -q -n auto " + suffix)
    chromium = workflow["jobs"]["python-browser"]
    _assert_sentinel(chromium)
    assert chromium["strategy"]["fail-fast"] is False
    shards = chromium["strategy"]["matrix"]["include"]
    assert [entry["shard"] for entry in shards] == [1, 2]
    shard_files = [entry["files"].split() for entry in shards]
    assert all(len(files) == len(set(files)) for files in shard_files)
    assert not set(shard_files[0]) & set(shard_files[1])
    marked = {f"tests/python/{path.name}" for path in (ROOT / "tests/python").glob("test_*.py")
              if _has_browser_mark(path.read_text(encoding="utf-8"))}
    assert set(shard_files[0]) | set(shard_files[1]) == marked
    assert {"tests/python/test_smoke.py", "tests/python/test_chrome_cli.py"} <= set(shard_files[0])
    gate = workflow["jobs"]["python-browser-gate"]
    assert gate["name"] == "Python browser integration (Chromium)"
    assert gate["needs"] == "python-browser"
    assert gate["if"] == "${{ !cancelled() && needs.python-browser.result != 'skipped' }}"
    assert not gate.get("continue-on-error")
    failure = _step(gate, "Reject incomplete Chromium shard matrix")
    assert failure["if"] == "needs.python-browser.result != 'success'"
    assert failure["run"] == "exit 1" and not failure.get("continue-on-error")
    assert _step(gate, "Confirm both Chromium shards succeeded")["if"] == "needs.python-browser.result == 'success'"
    optional = workflow["jobs"]["python-browser-optional"]
    assert optional["strategy"]["fail-fast"] is False
    lanes = optional["strategy"]["matrix"]["include"]
    assert [(entry["engine"], entry["lane"]) for entry in lanes] == [
        ("firefox", "firefox"), ("firefox", "firefox-contracts"), ("webkit", "webkit")]
    # The two Firefox selections must be disjoint and exhaustive, including newly added files.
    excluded = [part.removeprefix("--ignore=") for part in lanes[0]["files"].split()[1:]]
    dedicated = lanes[1]["files"].split()
    assert lanes[0]["files"].split() == ["tests/python", *["--ignore=" + path for path in excluded]]
    assert set(excluded) == set(dedicated) == {"tests/python/test_evidence.py", "tests/python/test_ui_contracts.py"}
    assert len(excluded) == len(dedicated) == len(set(dedicated))
    assert set(dedicated) <= marked
    assert lanes[2]["files"] == "tests/python"
    assert "tests/python/test_smoke.py" not in dedicated
    assert optional["name"] == "Python browser integration (${{ matrix.lane }})"
    run = _step(optional, "Run optional browser tests with JUnit")
    assert run["env"]["BTK_BROWSER_ENGINES"] == "${{ matrix.engine }}"
    upload = _upload(optional, "junit-python-browser-${{ matrix.lane }}-3.15")
    assert optional["steps"].index(run) < optional["steps"].index(upload)
    assert upload["if"] == "always()" and not upload.get("continue-on-error")
    assert upload["with"]["path"] == "test-results/junit/python-browser-${{ matrix.lane }}-3.15.xml"
    assert upload["with"]["if-no-files-found"] == "error" and upload["with"]["retention-days"] == 14
    for engine, display in (("firefox", "Firefox"), ("webkit", "WebKit")):
        check = _step(optional, f"Validate Python API screenshots ({display})")
        selector = "lane" if engine == "firefox" else "engine"
        assert check["if"] == "${{ always() && matrix." + selector + " == '" + engine + "' }}"
        assert check["run"].endswith(f"--expect {engine}-desktop,{engine}-mobile")
        assert not check.get("continue-on-error")
    evidence = _upload(optional, "python-browser-${{ matrix.engine }}-evidence")
    assert evidence["if"] == "${{ always() && matrix.lane != 'firefox-contracts' }}"
    assert evidence["with"]["if-no-files-found"] == "error"
    assert "matrix.lane != 'firefox-contracts'" in _step(optional, "Save apt downloads (main only, when they changed)")["if"]
    for name in ("Python Playwright CLI screenshot (WebKit)", "Validate Python Playwright CLI screenshot (WebKit)"):
        assert _step(optional, name)["if"] == "matrix.engine == 'webkit'"
    gate = workflow["jobs"]["python-browser-optional-gate"]
    assert gate["name"] == "Python browser integration (Firefox and WebKit)"
    assert gate["needs"] == "python-browser-optional"
    assert gate["if"] == "${{ !cancelled() && needs.python-browser-optional.result != 'skipped' }}"
    assert not gate.get("continue-on-error")
    failure = _step(gate, "Reject incomplete optional browser matrix")
    assert failure["if"] == "needs.python-browser-optional.result != 'success'"
    assert failure["run"] == "exit 1" and not failure.get("continue-on-error")
    assert _step(gate, "Confirm all optional browser lanes succeeded")["if"] == "needs.python-browser-optional.result == 'success'"


def test_browser_lanes_include_pinned_page_renderer():
    _assert_browser_groups(yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text()))


def test_browser_contract_rejects_missing_pages_or_masked_tests():
    assert _has_browser_mark('@pytest.mark.browser\ndef test_example(): pass')
    assert not _has_browser_mark('# pytest.mark.browser\nvalue = "pytest.mark.browser"')
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    _assert_browser_groups(workflow)
    for name in ("python-browser", "python-browser-optional"):
        for mutation in ("missing-pages", "masked-failure", "skip"):
            broken = deepcopy(workflow)
            step = next(s for s in broken["jobs"][name]["steps"]
                        if "python -m pytest" in s.get("run", ""))
            if mutation == "missing-pages":
                step["run"] = step["run"].replace(" --group pages", "")
            elif mutation == "masked-failure":
                step["run"] += " || true"
            else:
                step["if"] = "false"
            with pytest.raises(AssertionError):
                _assert_browser_groups(broken)
    for mutation in ("drop required proposition", "signal exit mode", "mask sentinel gate", "gate reads another document",
                     "sentinel as junit artifact", "sentinel inside evidence", "provider off main", "drop sentinel timeout"):
        broken = deepcopy(workflow)
        job = broken["jobs"]["python-browser"]
        step = next(s for s in job["steps"] if "python -m pytest" in s.get("run", ""))
        gate = _step(job, "Gate the suite observation on its declared propositions")
        kept = _upload(job, "sentinel-python-browser-shard${{ matrix.shard }}-3.15")
        if mutation == "drop required proposition":
            step["run"] = step["run"].replace(' --require "not_hung=hung == false"', "")
        elif mutation == "signal exit mode":
            step["run"] = step["run"].replace(" --summary", " --summary --exit-mode signal")
        elif mutation == "mask sentinel gate":
            gate["continue-on-error"] = True
        elif mutation == "gate reads another document":
            gate["run"] = gate["run"].replace("--observation run=build/sentinel/sentinel-facts.json", "--observation run=other.json")
        elif mutation == "sentinel as junit artifact":
            kept["with"]["name"] = "junit-sentinel-shard${{ matrix.shard }}-3.15"
        elif mutation == "sentinel inside evidence":
            kept["with"]["path"] = "test-results/sentinel/"
        elif mutation == "provider off main":
            next(s for s in job["steps"] if s.get("with", {}).get("path") == "build/sentinel-deps/erroroadrunner")["with"]["ref"] = "v1"
        else:
            step["run"] = step["run"].replace(" --timeout 900", "")
        with pytest.raises(AssertionError):
            _assert_browser_groups(broken)
    for mutation in ("cancel shard sibling", "drop shard file", "mask shard gate"):
        broken = deepcopy(workflow)
        if mutation == "cancel shard sibling":
            broken["jobs"]["python-browser"]["strategy"]["fail-fast"] = True
        elif mutation == "drop shard file":
            entry = broken["jobs"]["python-browser"]["strategy"]["matrix"]["include"][1]
            entry["files"] = " ".join(entry["files"].split()[1:])
        else:
            _step(broken["jobs"]["python-browser-gate"], "Reject incomplete Chromium shard matrix")["run"] = "exit 0"
        with pytest.raises(AssertionError):
            _assert_browser_groups(broken)
    for mutation in ("cancel sibling", "drop engine", "drop shard", "overlap shard", "mask gate"):
        broken = deepcopy(workflow)
        if mutation == "cancel sibling":
            broken["jobs"]["python-browser-optional"]["strategy"]["fail-fast"] = True
        elif mutation == "drop engine":
            broken["jobs"]["python-browser-optional"]["strategy"]["matrix"]["include"].pop()
        elif mutation == "drop shard":
            broken["jobs"]["python-browser-optional"]["strategy"]["matrix"]["include"][1]["files"] = "tests/python/test_evidence.py"
        elif mutation == "overlap shard":
            broken["jobs"]["python-browser-optional"]["strategy"]["matrix"]["include"][0]["files"] = "tests/python"
        else:
            _step(broken["jobs"]["python-browser-optional-gate"], "Reject incomplete optional browser matrix")["run"] = "exit 0"
        with pytest.raises(AssertionError):
            _assert_browser_groups(broken)


# ═══ · browser test kit junit workflow contract ══════════════════════════════════════════════════════════
# Guard the real workflow's failure/evidence contract, using test-only PyYAML.

WORKFLOW = ROOT / ".github/workflows/ci.yml"
COLLECTOR = (
    "myon-bioinformatics/myon-bioinformatics/.github/workflows/"
    "reusable-junit-identity.yml@main"
)
COMMAND = (
    'uv run --locked python -m pytest tests/python -q -m "not browser" '
    "--junitxml=test-results/junit/python-3.15.xml"
)


def _step(job, name):
    matches = [step for step in job["steps"] if step.get("name") == name]
    assert len(matches) == 1, name
    return matches[0]


def _upload(job, name):
    matches = [step for step in job["steps"]
               if step.get("uses", "").startswith("actions/upload-artifact@")
               and step.get("with", {}).get("name") == name]
    assert len(matches) == 1, name
    return matches[0]


def _assert_contract(workflow):
    producer = workflow["jobs"]["python"]
    run = _step(producer, "Run Python tests with JUnit")
    assert producer.get("continue-on-error", False) is False
    assert run.get("continue-on-error", False) is False
    assert run.get("if") is None
    # The exact normalized command rejects || true, set +e and trailing exit 0.
    assert " ".join(run["run"].split()) == COMMAND
    assert run["env"]["FAILURE_EVIDENCE_DIR"] == "test-results/controlled-failure"
    for name, path in (
        ("junit-python-3.15", "test-results/junit/python-3.15.xml"),
        ("junit-controlled-python-3.15", "test-results/controlled-failure/"),
    ):
        upload = _upload(producer, name)
        assert producer["steps"].index(run) < producer["steps"].index(upload)
        assert upload.get("if") == "always()"
        assert upload.get("continue-on-error", False) is False
        assert upload["with"]["path"].strip() == path
        assert upload["with"]["if-no-files-found"] == "error"
        assert upload["with"]["retention-days"] == 14
    collector = workflow["jobs"]["failure-identity"]
    assert collector["needs"] == [
        "changes", "python", "node-browserless", "node", "vendor-locked",
        "python-browser", "python-browser-gate", "python-browser-optional", "python-browser-optional-gate", "python-result-parity", "actionlint",
        "stdlib", "development-floor", "follow-main",
    ]
    assert collector["if"] == "${{ !cancelled() && ((github.event_name == 'schedule' && needs.follow-main.result == 'success' && (needs.follow-main.outputs.result-commit-sha != github.sha || needs.follow-main.outputs.result-tree-sha == '')) || (github.event_name != 'schedule' && needs.changes.result == 'success' && needs.changes.outputs.product_changed == 'true') || (github.event_name == 'schedule' && needs.follow-main.outputs.tested-commit-sha != '') || contains(needs.*.result, 'failure')) }}"
    assert collector["with"]["log-only"] == "${{ !((github.event_name == 'schedule' && needs.follow-main.result == 'success' && (needs.follow-main.outputs.result-commit-sha != github.sha || needs.follow-main.outputs.result-tree-sha == '')) || (github.event_name != 'schedule' && needs.changes.result == 'success' && needs.changes.outputs.product_changed == 'true') || (github.event_name == 'schedule' && needs.follow-main.outputs.tested-commit-sha != '')) }}"
    assert collector["with"]["commit-sha"] == "${{ github.event_name != 'schedule' && (github.event.pull_request.head.sha || github.sha) || needs.follow-main.outputs.result-commit-sha || needs.follow-main.outputs.tested-commit-sha }}"
    assert workflow["jobs"]["python-result-parity"]["steps"][-1]["with"]["case"] == '{"script":"btk.py","args":["check-png","fixtures/icons/favicon-32.png"]}'
    assert workflow["jobs"]["actionlint"]["uses"].endswith("/reusable-actionlint.yml@main")
    assert "workflow_changed" in workflow["jobs"]["actionlint"]["if"]
    assert collector["with"]["producer-failed"] == "${{ contains(needs.*.result, 'failure') }}"
    assert collector["permissions"] == {"contents": "read", "actions": "read"}
    assert collector.get("continue-on-error", False) is False
    assert collector["uses"] == COLLECTOR
    expression = collector["with"]["expected-reports"]
    cross_engine = ("needs.changes.outputs.run_all == 'true' || "
                    "contains(fromJSON(needs.changes.outputs.selected_suites || '[]'), 'layout-cross-engine')")
    # The optional jobs and the collector must agree on layout/full-selection PRs.
    assert f"github.event_name != 'pull_request' || ({cross_engine})" in workflow["jobs"]["python-browser-optional"]["if"]
    ordinary_pr = f"github.event_name == 'pull_request' && !({cross_engine})"
    assert expression.count(ordinary_pr) == 1
    # The fromJSON input default is not an expected-report outcome.
    report_outcomes = expression.replace(ordinary_pr, "github.event_name == 'pull_request'", 1)
    groups = [
        json.loads(value) for value in re.findall(r"'(\[.*?\])'", report_outcomes)
    ]
    assert len(groups) == 5
    scheduled, pr, full, follow, empty = groups
    assert "github.event_name == 'pull_request'" in expression
    assert pr == ["junit-python-3.15/python-3.15.xml", "junit-controlled-python-3.15/junit.xml",
                  "junit-node-browserless/browserless-node.xml",
                  "junit-python-browser-shard1-3.15/python-browser-shard1-3.15.xml",
                  "junit-python-browser-shard2-3.15/python-browser-shard2-3.15.xml"]
    assert full == pr + [f"junit-python-browser-{engine}-3.15/python-browser-{engine}-3.15.xml"
                         for engine in ("firefox", "firefox-contracts", "webkit")]
    assert follow == ["junit-follow-main-{0}/follow-main-junit.xml"]
    assert scheduled == full + follow and empty == []
    browser = _upload(workflow["jobs"]["python-browser"], "python-browser-evidence-shard${{ matrix.shard }}")
    assert browser["with"]["path"].splitlines() == [
        "test-results", "!test-results/junit/**",
        "!test-results/controlled-failure/**",
    ]


def test_failure_evidence_workflow_contract():
    _assert_contract(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))


def test_failure_evidence_contract_rejects_unsafe_mutations():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    _assert_contract(workflow)  # A broken baseline must not make all mutants pass.
    producer = workflow["jobs"]["python"]
    run_index = producer["steps"].index(_step(producer, "Run Python tests with JUnit"))
    job_path = ("jobs", "python")
    run_path = job_path + ("steps", run_index)
    collector_path = ("jobs", "failure-identity")
    mutations = [
        ("job masks failure", job_path + ("continue-on-error",), True),
        ("step masks failure", run_path + ("continue-on-error",), True),
        ("shell masks failure", run_path + ("run",), COMMAND + " || true"),
        ("shell disables fail-fast", run_path + ("run",), "set +e\n" + COMMAND),
        ("collector skips failed producer", collector_path + ("if",), "success()"),
        ("collector loses dependency", collector_path + ("needs",), []),
        ("collector loses node setup failure", collector_path + ("needs",),
         ["changes", "python", "node-browserless", "vendor-locked",
          "python-browser", "python-browser-optional"]),
        ("collector loses vendor failure", collector_path + ("needs",),
         ["changes", "python", "node-browserless", "node",
          "python-browser", "python-browser-optional"]),
        ("collector ignores changedetection failure", collector_path + ("if",),
         "${{ !cancelled() && needs.changes.outputs.product_changed == 'true' }}"),
        ("collector hides upstream failures", collector_path + ("with", "producer-failed"), False),
        ("collector loses upstream failure input", collector_path + ("with", "producer-failed"), None),
        ("collector adds write permission", collector_path + ("permissions",),
         {"contents": "write", "actions": "read"}),
        ("collector missing report", collector_path + ("with", "expected-reports"), "[]"),
        ("collector forgets successful candidate", collector_path + ("with", "expected-reports"),
         workflow["jobs"]["failure-identity"]["with"]["expected-reports"].replace(
             ',\"junit-follow-main-{0}/follow-main-junit.xml\"', "")),
        ("collector loses failed candidate identity", collector_path + ("with", "commit-sha"),
         workflow["jobs"]["failure-identity"]["with"]["commit-sha"].replace(
             " || needs.follow-main.outputs.tested-commit-sha", "")),
        ("collector unexpected report", collector_path + ("with", "expected-reports"),
         json.dumps(["junit-python-3.15/python-3.15.xml",
                     "junit-controlled-python-3.15/junit.xml", "unexpected/report.xml"])),
    ]
    for name in ("junit-python-3.15", "junit-controlled-python-3.15"):
        index = producer["steps"].index(_upload(producer, name))
        path = job_path + ("steps", index)
        mutations.extend([
            (name + " loses always", path + ("if",), None),
            (name + " ignores missing XML", path + ("with", "if-no-files-found"), "ignore"),
            (name + " retains raw for 90 days", path + ("with", "retention-days"), 90),
        ])
    browser_job = workflow["jobs"]["python-browser"]
    browser_index = browser_job["steps"].index(_upload(browser_job, "python-browser-evidence-shard${{ matrix.shard }}"))
    mutations.extend([
        ("raw JUnit duplicated", ("jobs", "python-browser", "steps", browser_index, "with", "path"),
         "test-results\n!test-results/controlled-failure/**\n"),
        ("controlled evidence duplicated", ("jobs", "python-browser", "steps", browser_index, "with", "path"),
         "test-results\n!test-results/junit/**\n"),
    ])
    for label, path, value in mutations:
        mutated = deepcopy(workflow)
        target = mutated
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        try:
            _assert_contract(mutated)
        except AssertionError:
            continue
        pytest.fail(f"unsafe workflow mutation escaped: {label}")


# ═══ · browser test kit vendor automation ════════════════════════════════════════════════════════════════
# CI contract for vendor.lock.json verification (no promote/update sidecars).

BROWSER_TEST_KIT_VENDOR_AUTOMATION_WORKFLOW = '.github/workflows/ci.yml'
TEST_JOB = 'python'
LOCK = json.loads((ROOT / 'vendor.lock.json').read_text())
SNAPSHOT = ['vendor.lock.json'] + [e['destination'] for e in LOCK['files']]
PIN = "main"  # 🔁 own sources follow main (2026-11-28)


def _workflow():
    import yaml
    return yaml.load((ROOT / BROWSER_TEST_KIT_VENDOR_AUTOMATION_WORKFLOW).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_vendor_lock_lists_all_checked_in_sources():
    expected = {(e['repository'], e['source'], e['destination']) for e in LOCK['files']}
    assert len(expected) == len(LOCK['files'])


def test_public_vendor_ci_verifies_lock_without_repository_writes():
    ci = _workflow()
    assert {"push", "pull_request"} <= set(ci["on"])
    assert ci["on"]["schedule"] == [{"cron": "15 21 * * *"}, {"cron": "15 0-20,22-23 * * *"}]
    assert ci["jobs"]["changes"]["if"] == "github.event_name != 'schedule'"
    assert "needs.follow-main.outputs.result-commit-sha != github.sha" in ci["jobs"]["python-result-parity"]["if"]
    assert "github.event_name != 'schedule'" in ci["jobs"]["actionlint"]["if"]
    assert ci["jobs"]["follow-main"]["if"] == "github.event_name == 'schedule'"
    assert ci["jobs"]["follow-main"]["permissions"] == {"contents": "write"}
    for name in ("stdlib", "development-floor"):
        assert ci["jobs"][name]["permissions"] == {"contents": "read"}
    assert "runtime-log-handoff" not in ci["jobs"]
    handoff = ci["jobs"]["failure-identity"]
    assert {"stdlib", "development-floor", "follow-main"} <= set(handoff["needs"])
    assert "needs.follow-main.result == 'success'" in handoff["with"]["log-only"]
    assert handoff["with"]["producer-failed"] == "${{ contains(needs.*.result, 'failure') }}"
    assert handoff["permissions"] == {"contents": "read", "actions": "read"}
    assert "resolve-vendor" not in ci["jobs"]
    jobs = ci["jobs"]
    for job in (jobs[TEST_JOB], jobs["vendor-locked"]):
        assert job.get("permissions") == {"contents": "read"}
        assert "continue-on-error" not in job
    text = (ROOT / BROWSER_TEST_KIT_VENDOR_AUTOMATION_WORKFLOW).read_text(encoding="utf-8")
    assert "vendor_sync.py promote" not in text
    assert "vendor_sync.py update" not in text
    assert "sync_vendor_provenance" not in text
    assert "provenance.json" not in text
    assert not any(x in text for x in ("secrets.", "VENDOR_UPDATE_TOKEN", "VENDOR_UPDATES_ENABLED", "GH_TOKEN"))
    for name in (TEST_JOB, "vendor-locked"):
        steps = jobs[name]["steps"]
        # 🔒 vendor-locked recreates and diffs the locked bytes; the python job keeps the tool only for test_fleet.
        expected = [] if name == TEST_JOB else [
            "python -S .vendor-sync-tools/tools/vendor_sync.py recreate --manifest vendor.lock.json"]
        assert [s["run"] for s in steps if "vendor_sync.py" in s.get("run", "")] == expected
        tool = next(s for s in steps if s.get("name") == "Fetch pinned shared vendor tool")
        assert tool["with"]["ref"] == PIN
        assert tool["with"]["repository"] == "myon-bioinformatics/myon-bioinformatics"
        for step in steps:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] == "false"
            assert not any(x in step.get("run", "") for x in ("|| true", "|| :", "set +e", "git push", "git commit", "gh pr"))
            assert "continue-on-error" not in step
    locked = jobs["vendor-locked"]["steps"]
    recreate = next(s for s in locked if s.get("name") == "Recreate locked vendor files from GitHub")
    assert recreate["run"] == "python -S .vendor-sync-tools/tools/vendor_sync.py recreate --manifest vendor.lock.json"
    assert not any(s.get("uses", "").startswith("actions/download-artifact@") for s in locked)
    stage = next(s for s in locked if s.get("name") == "Stage canonical vendor evidence")
    assert "--kind" not in stage["run"]


def test_locked_baseline_runs_automatically_without_candidate_snapshot():
    ci = _workflow()
    job = ci['jobs']['vendor-locked']
    assert job.get('needs') == ci['jobs'][TEST_JOB].get('needs')
    assert job.get('if') == ci['jobs'][TEST_JOB].get('if')
    matrix = job.get('strategy', {}).get('matrix', {})
    assert all(len(values) == 1 for values in matrix.values())
    steps = job['steps']
    recreate = next(i for i, s in enumerate(steps) if s.get('name') == 'Recreate locked vendor files from GitHub')
    identity = next(i for i, s in enumerate(steps) if s.get('name') == 'Verify restored checkout matches committed files')
    assert steps[identity]['run'] == 'git diff --exit-code HEAD --'
    assert not steps[identity].get('if') and not steps[identity].get('continue-on-error')
    tests = [i for i, s in enumerate(steps) if 'pytest ' in s.get('run', '')]
    assert len(tests) == 1 and recreate < identity < tests[0]
    assert steps[tests[0]]['name'] == 'Wrapper tests with btk-events plugin enabled'
    assert 'tests/python/test_terminal_browser_wrapper.py' in steps[tests[0]]['run']
    full = next(s for s in ci['jobs'][TEST_JOB]['steps'] if s.get('name') == 'Run Python tests with JUnit')
    assert ' '.join(full['run'].split()) == COMMAND
    assert not full.get('if') and not full.get('continue-on-error')
    for step in steps:
        if step.get('uses', '').startswith('actions/upload-artifact@'):
            assert step['with']['name'].startswith('locked-')
            if step['with']['name'].startswith(('locked-vendor-', 'locked-junit-', 'locked-controlled-')):
                assert step['if'] == 'always()'
            assert step['with']['if-no-files-found'] == 'error'
    lock = next(s for s in steps if s.get('name') == 'Preserve vendor lock used by this run')
    assert lock['with']['path'] == 'build/vendor-evidence-locked'


# ═══ · node26 profile workflow ═══════════════════════════════════════════════════════════════════════════
# The live Node browser lane selects only an exact pair from the pinned parent.

def _node_preparation_step():
    workflow = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())
    return next(s for s in workflow['jobs']['node']['steps']
                if s.get('name') == 'Prepare and install the fixed 30-package Node browser environment')


def _load_ci_checks():
    spec = importlib.util.spec_from_file_location("btk_ci_checks_test", ROOT / "scripts" / "ci_checks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ci_launch_and_platform_collection_use_canonical_status(monkeypatch, tmp_path):
    from argparse import Namespace

    checks = _load_ci_checks()
    provider = checks._cli_args
    real_run = provider.run_command
    calls = []

    def child(command, **kwargs):
        calls.append((command.argv, kwargs.copy()))
        options = {key: value for key, value in kwargs.items() if key != "env"}
        return real_run(provider.Command([sys.executable, "-c", "raise SystemExit(7)"]), **options)

    monkeypatch.setattr(provider, "run_command", child)
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    with pytest.raises(subprocess.CalledProcessError) as failure:
        checks._cmd_run_node_launch_tests(Namespace())
    assert failure.value.returncode == 7
    argv, options = calls[-1]
    assert argv[:2] == ("node", "--test")
    assert options["check"] is True and options["capture"] is False
    assert options["env"]["BTK_PYTHON"] == sys.executable

    calls.clear()
    assert checks._cmd_collect_platform_matrix(Namespace(headed=False, mode="headless", os="test")) == 0
    assert len(calls) == 9
    assert all(options["check"] is False and options["capture"] is False for _, options in calls)
    assert (tmp_path / "platform-results" / ".collect-status").read_text(encoding="utf-8") == "1"


def test_live_browser_workflow_keeps_pins_and_exact_node26_guards():
    step = _node_preparation_step()
    assert set(step['env']) == {'NANO_PARENT_REV', 'NANO_HELPER_SHA256'}
    assert re.fullmatch('[0-9a-f]{40}', step['env']['NANO_PARENT_REV'])
    assert re.fullmatch('[0-9a-f]{64}', step['env']['NANO_HELPER_SHA256'])
    assert step['run'] == 'python3 -I -B -S scripts/ci_checks.py prepare-nano-node'
    script = (ROOT / 'scripts' / 'ci_checks.py').read_text(encoding='utf-8')
    assert script.count('nano.select_btk_node26_profile(checkout)') == 1
    assert 'source_blobs, selected, expected_paths = nano.BTK_NODE26_PROFILES[feature]' in script
    assert 'nano.BTK_NODE26_PARSERS_' not in script
    assert 'hashlib.sha256(data).hexdigest() != digest' in script
    assert 'dependencies_only=True' in script
    assert 'receipt["candidate_locked_package_records"] != 30' in script
    assert 'installed != expected or len(installed) != 30' in script
    assert 'nano.validate_projection(' in script
    assert 'nano.read_snapshot(checkout' in script
    assert '"live_checkout_tests": True' in script
    assert '|| true' not in script


@pytest.mark.parametrize('failure', ['helper-digest', 'unreviewed-inputs'])
def test_live_node_setup_rejects_untrusted_inputs_before_npm(tmp_path, monkeypatch, failure):
    """Execute the actual workflow helper with local helper bytes and no network/npm."""
    helper = b'''def select_btk_node26_profile(source):
    raise ValueError("no reviewed Node 26 profile matches the source Git blobs")
def prepare(*args, **kwargs):
    raise AssertionError("unreviewed inputs must not reach preparation")
'''
    step = _node_preparation_step()
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    for name in ('package.json', 'package-lock.json'):
        (checkout / name).write_text('{}')
    runner = tmp_path / 'runner'
    runner.mkdir()
    monkeypatch.setenv('GITHUB_WORKSPACE', str(checkout))
    monkeypatch.setenv('RUNNER_TEMP', str(runner))
    monkeypatch.setenv('NANO_PARENT_REV', step['env']['NANO_PARENT_REV'])
    monkeypatch.setenv('NANO_HELPER_SHA256', hashlib.sha256(helper).hexdigest())
    downloads = []

    def local_download(url, *, timeout):
        downloads.append(url)
        assert timeout == 60
        data = helper + b'\n' if failure == 'helper-digest' else helper
        return io.BytesIO(data)

    def unexpected_npm(*args, **kwargs):
        pytest.fail('untrusted inputs must fail before any npm command')

    monkeypatch.setattr(urllib.request, 'urlopen', local_download)
    monkeypatch.setattr(subprocess, 'run', unexpected_npm)
    ci_checks = _load_ci_checks()
    error = ('parent helper download differs from its fixed hash' if failure == 'helper-digest'
             else 'no reviewed Node 26 profile matches the source Git blobs')
    with pytest.raises(ValueError, match=error):
        ci_checks.prepare_nano_node()
    assert downloads == [
        'https://raw.githubusercontent.com/myon-bioinformatics/myon-bioinformatics/'
        + step['env']['NANO_PARENT_REV'] + '/tools/nano_node.py'
    ]
    assert not (checkout / 'node_modules').exists()


@pytest.mark.parametrize('changed_field', [None, 'feature', 'source_commit', 'source_git_blobs'])
def test_node_setup_checks_selected_receipt_before_installing(tmp_path, monkeypatch, changed_field):
    """Run the actual workflow helper until its source check; wrong receipts must stop first."""
    import urllib.request

    ci_checks = _load_ci_checks()
    feature, source_commit = 'reviewed-node26', 'a' * 40
    blobs = {'package.json': 'b' * 40, 'package-lock.json': 'c' * 40}
    receipt = {
        'feature': feature, 'source_commit': source_commit, 'source_git_blobs': blobs,
        'dependencies_only': True, 'application_source_staged': False,
        'candidate_locked_package_records': 30,
    }
    if changed_field == 'source_git_blobs':
        receipt[changed_field] = {**blobs, 'package-lock.json': 'd' * 40}
    elif changed_field:
        receipt[changed_field] = 'wrong-snapshot'

    def prepare(checkout, output, **kwargs):
        assert checkout == tmp_path
        assert kwargs == {'feature': feature, 'dependencies_only': True}
        project = output / 'browser-test-kit'
        project.mkdir(parents=True)
        for name in blobs:
            (project / name).write_text('{}')
        (output / 'receipt.json').write_text(json.dumps(receipt))
        return output

    helper = SimpleNamespace(
        BTK_NODE26_PROFILES={feature: (source_commit, blobs, {'marked': '^18.3.0'}, frozenset())},
        select_btk_node26_profile=Mock(return_value=feature), prepare=prepare,
        read_snapshot=Mock(side_effect=RuntimeError('receipt accepted')),
    )
    monkeypatch.setattr(importlib.util, 'module_from_spec', lambda _: helper)
    monkeypatch.setattr(importlib.util, 'spec_from_file_location',
                        lambda *_: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _: None)))
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *_a, **_kw: io.BytesIO(b'helper'))
    install = Mock(side_effect=AssertionError('npm must not run before receipt/source verification'))
    monkeypatch.setattr(subprocess, 'run', install)
    monkeypatch.setenv('GITHUB_WORKSPACE', str(tmp_path))
    monkeypatch.setenv('RUNNER_TEMP', str(tmp_path))
    monkeypatch.setenv('NANO_PARENT_REV', 'e' * 40)
    monkeypatch.setenv('NANO_HELPER_SHA256', hashlib.sha256(b'helper').hexdigest())
    error, message = ((ValueError, 'expected dependency-only preparation') if changed_field
                      else (RuntimeError, 'receipt accepted'))
    with pytest.raises(error, match=message):
        ci_checks.prepare_nano_node()
    helper.select_btk_node26_profile.assert_called_once_with(tmp_path)
    if changed_field:
        helper.read_snapshot.assert_not_called()
    else:
        helper.read_snapshot.assert_called_once_with(tmp_path, blobs=blobs)
    install.assert_not_called()
    assert not (tmp_path / 'node_modules').is_symlink()


# ═══ · btk fetch ═════════════════════════════════════════════════════════════════════════════════════════
# btk fetch: integrity first, then only the named members; no traversal; fixed host list.

def make_archive(path: Path, members: dict) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, (body, mode) in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = mode
            archive.addfile(info, io.BytesIO(body))
    data = buffer.getvalue()
    path.write_bytes(data)
    return data


def sri(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def test_extracts_only_the_named_member_and_keeps_it_executable(tmp_path):
    archive = tmp_path / "pkg.tgz"
    data = make_archive(archive, {
        "package/bin/node": (b"#!/bin/sh\necho v24\n", 0o755),
        "package/README": (b"not needed", 0o644),
    })
    result = btk.fetch_members(str(archive), sri(data), ["package/bin/node"], str(tmp_path / "out"))
    assert result["ok"] is True
    extracted = tmp_path / "out" / "package" / "bin" / "node"
    assert extracted.read_bytes() == b"#!/bin/sh\necho v24\n"
    assert extracted.stat().st_mode & 0o111
    assert not (tmp_path / "out" / "package" / "README").exists()


def test_integrity_mismatch_extracts_nothing(tmp_path):
    archive = tmp_path / "pkg.tgz"
    make_archive(archive, {"package/bin/node": (b"x", 0o755)})
    wrong = "sha256-" + base64.b64encode(b"0" * 32).decode()
    with pytest.raises(btk.FetchError, match="integrity"):
        btk.fetch_members(str(archive), wrong, ["package/bin/node"], str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()


def test_missing_member_and_traversal_are_refused(tmp_path):
    archive = tmp_path / "pkg.tgz"
    data = make_archive(archive, {"package/bin/node": (b"x", 0o755)})
    with pytest.raises(btk.FetchError, match="not found"):
        btk.fetch_members(str(archive), sri(data), ["package/bin/npm"], str(tmp_path / "out"))
    with pytest.raises(btk.FetchError, match="plain relative"):
        btk.fetch_members(str(archive), sri(data), ["../escape"], str(tmp_path / "out"))
    with pytest.raises(btk.FetchError, match="plain relative"):
        btk.fetch_members(str(archive), sri(data), ["/etc/passwd"], str(tmp_path / "out"))


def test_hosts_outside_the_allowlist_are_refused():
    with pytest.raises(btk.FetchError, match="not allowed"):
        btk.read_archive("https://example.com/pkg.tgz")
    with pytest.raises(btk.FetchError):
        btk.read_archive("http://registry.npmjs.org/pkg.tgz")


def test_integrity_formats_are_parsed_or_refused():
    assert btk.parse_integrity("sha256-" + base64.b64encode(b"a" * 32).decode())[0] == "sha256"
    assert btk.parse_integrity("ab" * 32)[0] == "sha256"
    with pytest.raises(btk.FetchError):
        btk.parse_integrity("md5-abc")


def test_a_named_part_from_the_lock_file_resolves_source_integrity_and_member(tmp_path):
    archive = tmp_path / "node.tgz"
    data = make_archive(archive, {"package/bin/node": (b"#!/bin/sh\necho ok\n", 0o755)})
    lock = tmp_path / "parts.lock.json"
    lock.write_text(__import__("json").dumps({"schema": "btk-parts-lock/1", "parts": {
        "node": {"source": str(archive), "integrity": sri(data), "member": "package/bin/node"},
        "chromium": {"source": "environment", "integrity": None, "member": None},
    }}), encoding="utf-8")
    args = btk.fetch_parser().parse_args([
        "--lock", str(lock), "--part", "node", "--dest", str(tmp_path / "out")])
    source, integrity, members = btk.resolve(args)
    result = btk.fetch_members(source, integrity, members, str(tmp_path / "out"))
    assert result["ok"] and (tmp_path / "out" / "package" / "bin" / "node").exists()
    with pytest.raises(btk.FetchError, match="cannot be fetched"):
        btk.load_part(str(lock), "chromium")
    with pytest.raises(btk.FetchError, match="no part named"):
        btk.load_part(str(lock), "firefox")


# ═══ · btk plan ══════════════════════════════════════════════════════════════════════════════════════════
# btk plan: per-job install recommendation from configs and later commands.

spec = importlib.util.spec_from_file_location("btk", ROOT / "btk.py")
pip = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pip)

BTK_PLAN_WORKFLOW = """name: x
jobs:
  tests:
    steps:
      - run: npx playwright install --with-deps chromium firefox
      - run: npx playwright test
  shots:
    steps:
      - run: npx playwright install --with-deps --only-shell chromium
      - run: npx playwright screenshot --browser=chromium http://x a.png
  py:
    steps:
      - run: python -m playwright install --with-deps chromium
      - run: python -m pytest
"""


def repo(tmp_path, config):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(BTK_PLAN_WORKFLOW)
    (tmp_path / "playwright.config.js").write_text(config)
    return tmp_path


def test_channel_chromium_needs_full_build_only_where_the_config_is_used(tmp_path):
    rows = pip.plan(str(repo(tmp_path, "use: { channel: 'chromium' }, projects: [{ use: devices['Desktop Chrome'] }]")))
    by_line = {where: (state, text) for state, where, text in rows if state != "warn"}
    assert by_line[".github/workflows/ci.yml:5"] == ("suggest", "add --no-shell (playwright.config.js uses channel 'chromium')")
    assert by_line[".github/workflows/ci.yml:9"][0] == "ok"
    assert by_line[".github/workflows/ci.yml:13"] == ("suggest", "add --only-shell (job runs headless only)")
    assert ("warn", ".github/workflows/ci.yml:5", "installs firefox but no config project uses it") in rows


MIXED = """name: x
jobs:
  collect:
    steps:
      - run: python -m playwright install --with-deps chromium firefox webkit
      - run: |
          for browser in chromium firefox webkit; do
            collect --browser "$browser" --profile desktop
          done
          xvfb-run -a python -m btklib.platform_probe collect --browser "$browser" --headed
  headed_only:
    steps:
      - run: python -m playwright install --with-deps chromium firefox webkit
      - run: xvfb-run -a python -m btklib.platform_probe collect --browser chromium --headed
  branded:
    steps:
      - run: python -m playwright install --with-deps --no-shell chromium
      - run: python -m btklib.platform_probe collect --browser chromium --channel chrome --headed
"""


def test_headed_and_headless_chromium_keep_both_builds(tmp_path):
    root = repo(tmp_path, "projects: [{ name: 'chromium' }, { name: 'firefox' }, { name: 'webkit' }]")
    (root / ".github" / "workflows" / "ci.yml").write_text(MIXED)
    by_line = {where: (state, text) for state, where, text in pip.plan(str(root)) if state != "warn"}
    assert by_line[".github/workflows/ci.yml:5"] == ("ok", "full + shell (job uses both the full build and the shell)")
    assert by_line[".github/workflows/ci.yml:13"] == ("suggest", "add --no-shell (job runs --headed)")
    assert by_line[".github/workflows/ci.yml:17"] == ("ok", "--no-shell (job runs --headed)")


def test_platform_matrix_keeps_the_unflagged_install(capsys):
    workflow = (ROOT / ".github" / "workflows" / "platform-matrix.yml").read_text()
    install = "python -m playwright install chromium firefox webkit"
    assert pip.plan_cli([str(ROOT)]) == 0
    out = capsys.readouterr().out
    install_line = next(i for i, line in enumerate(workflow.splitlines(), 1) if install in line)
    assert f"platform-matrix.yml:{install_line} full + shell (job uses both the full build and the shell)" in out
    assert "suggest" not in out


def test_headless_config_suggests_only_shell_and_cli(tmp_path, capsys):
    root = repo(tmp_path, "projects: [{ name: 'chromium' }, { name: 'firefox' }]")
    rows = pip.plan(str(root))
    assert rows[0] == ("suggest", ".github/workflows/ci.yml:5", "add --only-shell (job runs headless only)")
    assert pip.plan_cli([str(root)]) == 1
    assert pip.plan_cli([str(tmp_path / "nope")]) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert pip.plan_cli([str(empty)]) == 0 and "no playwright install lines" in capsys.readouterr().out


def test_install_deps_is_not_a_browser_install():
    """`playwright install-deps` installs system libraries; it must not be planned as a browser install."""
    assert pip.INSTALL.search("npx playwright install-deps --dry-run chromium firefox webkit") is None
    assert pip.INSTALL.search("npx playwright install-deps chromium firefox webkit") is None
    match = pip.INSTALL.search("npx playwright install --only-shell chromium")
    assert match is not None and match.group(1).split() == ["--only-shell", "chromium"]


def _pw_test_repository(tmp_path, exit_code=0):
    """A repository whose "Playwright CLI" is a Python script, so the run needs no Node: it prints its arguments and a result."""
    root = tmp_path / "repo"
    cli = root / "node_modules/@playwright/test/cli.js"
    cli.parent.mkdir(parents=True)
    (root / "playwright.config.js").write_text("module.exports = {};\n", encoding="utf-8")
    cli.write_text("import sys\nprint('ARGS', *sys.argv[1:])\nprint('noise')\nprint('  3 passed (1.0s)')\n"
                   f"print('  1 failed', file=sys.stderr)\nraise SystemExit({exit_code})\n", encoding="utf-8")
    browser = tmp_path / "chrome"
    browser.write_text("", encoding="utf-8")
    return root, browser


def test_pw_test_runs_the_repository_config_through_a_bridge_and_keeps_a_short_receipt(tmp_path, capsys):
    root, browser = _pw_test_repository(tmp_path, exit_code=1)
    base = ["--root", str(root), "--node", sys.executable, "--browser", str(browser)]
    assert btk.main(["pw-test", *base, "--dry-run", "tests/a.spec.js"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["schema"] == "btk-pw-test/1" and plan["browser"] == {"source": "explicit", "path": str(browser.resolve())}
    assert plan["command"][1:3] == [str(root / "node_modules/@playwright/test/cli.js"), "test"]
    assert plan["command"][-2:] == ["tests/a.spec.js", "--reporter=line"] and plan["cwd"] == str(root)
    assert btk.main(["pw-test", *base, "tests/a.spec.js"]) == 1                                   # the run's own exit code
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["exit_code"] == 1 and receipt["timed_out"] is False
    assert receipt["lines"] == ["  3 passed (1.0s)", "  1 failed"]                                # the result lines only
    assert btk.main(["pw-test", *base, "--limit", "1"]) == 1
    assert json.loads(capsys.readouterr().out)["lines"] == ["  3 passed (1.0s)"]
    bridge = btk.PW_TEST_BRIDGE % json.dumps({"config": str(root / "playwright.config.js"), "browser": str(browser)})
    assert "next.launchOptions.executablePath = o.browser" in bridge and "delete next.channel" in bridge and str(browser) in bridge


def test_pw_test_reports_timeout_missing_node_and_usage_errors(tmp_path, capsys):
    root, browser = _pw_test_repository(tmp_path)
    (root / "node_modules/@playwright/test/cli.js").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    base = ["--root", str(root), "--browser", str(browser)]
    assert btk.main(["pw-test", *base, "--node", sys.executable, "--timeout", "0.5"]) == 124
    assert json.loads(capsys.readouterr().out)["timed_out"] is True
    assert btk.main(["pw-test", *base, "--node", str(tmp_path / "no-such-node")]) == 127
    assert "error" in json.loads(capsys.readouterr().out)
    for bad in (["--root", str(tmp_path)], [*base, "--timeout", "0"], ["--root", str(root), "--browser", str(tmp_path / "missing")]):
        with pytest.raises(SystemExit) as stop:
            btk.main(["pw-test", *bad])
        assert stop.value.code == 2
    assert "pw-test" in btk.COMMANDS


def test_find_browser_uses_a_build_already_on_disk(tmp_path):
    def build(*parts):
        path = tmp_path.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return str(path)
    expected = str(tmp_path / "chromium-1248" / "chrome-linux64" / "chrome")
    assert pip.find_browser("chromium", expected, roots=[], system=())["source"] == "missing"
    older = build("chromium-1200", "chrome-linux64", "chrome")
    assert pip.find_browser("chromium", expected, roots=[], system=()) == {"source": "revision", "path": older, "revision": 1200}
    shell = build("chromium_headless_shell-1243", "chrome-headless-shell-linux64", "chrome-headless-shell")
    assert pip.find_browser("chromium", expected, roots=[], system=())["path"] == shell                # newest; headless runs the shell
    assert pip.find_browser("chromium", expected, headless=False, roots=[], system=())["path"] == older
    build("chromium_headless_shell-1248", "chrome-headless-shell-linux64", "chrome-headless-shell")
    assert pip.find_browser("chromium", expected, roots=[], system=())["source"] == "playwright"       # --only-shell installs count
    assert pip.find_browser("chromium", older, roots=[], system=())["source"] == "playwright"
    elsewhere = tmp_path / "cache"
    other = build("cache", "firefox-1500", "firefox", "firefox")
    assert pip.find_browser("firefox", str(tmp_path / "firefox-1510" / "firefox" / "firefox"), roots=[elsewhere], system=())["path"] == other
    assert pip.find_browser("webkit", None, roots=[], system=(older,))["source"] == "missing"          # no system WebKit
    assert pip.find_browser("chromium", None, roots=[], system=(older,)) == {"source": "system", "path": older}


def test_find_browser_same_revision_in_other_cache_needs_explicit_path(tmp_path):
    for engine, folder, executable in (
        ("firefox", "firefox-1500", "firefox/firefox"),
        ("chromium", "chromium_headless_shell-1500", "chrome-headless-shell-linux64/chrome-headless-shell"),
    ):
        expected = tmp_path / "configured" / f"{engine}-1500" / ("firefox/firefox" if engine == "firefox" else "chrome-linux64/chrome")
        other = tmp_path / "other" / folder / executable
        other.parent.mkdir(parents=True, exist_ok=True)
        other.touch()
        assert pip.find_browser(engine, str(expected), roots=[tmp_path / "other"], system=()) == {
            "source": "revision", "path": str(other), "revision": 1500}


# ═══ · python m ══════════════════════════════════════════════════════════════════════════════════════════

SCRIPTS = ROOT / "btklib"
LIBRARY_MODULES = {"btklib.rgba", "btklib.browser_parity", "btklib.image_backend", "btklib.svg_text", "btklib.proximity_wave", "btklib.__init__", "btklib.xray_tomography",
                   "btklib.lang_leak",
                   "btklib.temporal_wave",
                   "btklib.vendor_sources",
                   "btklib.xml_structure"}  # 🏷 Ironmate's module (vendor.lock.json); its CLI is ironmate.py xml


@pytest.mark.parametrize("module", sorted(({"btk"} | {"btklib." + path.stem for path in SCRIPTS.glob("*.py")}) - LIBRARY_MODULES))
def test_every_script_runs_as_a_module(module: str, tmp_path: Path) -> None:
    """Each installed command supports `python -m NAME --help`."""
    env = cli_args.build_env({"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"})
    done = cli_args.run_cli(module, "--help", python_options=("-S", "-m"), cwd=tmp_path, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "usage" in done.stdout.lower()


@pytest.mark.parametrize("module", sorted(LIBRARY_MODULES))
def test_library_modules_import_without_site_packages(module: str, tmp_path: Path) -> None:
    env = cli_args.build_env({"PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"})
    done = cli_args.run_cli(f"import {module}", python_options=("-S", "-c"), cwd=tmp_path, env=env, timeout=60)
    assert done.returncode == 0, done.stderr


def test_pw_test_bridge_preserves_engines_and_project_relative_paths(tmp_path):
    node = fleet_check.node(minimum=0)  # any Node version runs the CommonJS bridge
    if not node:
        pytest.skip("Node is required to execute the Playwright configuration bridge")
    root = tmp_path / "repo"
    root.mkdir()
    config = root / "playwright.config.cjs"
    original = {
        "testDir": "tests", "outputDir": "results", "snapshotDir": "snapshots",
        "use": {"viewport": {"width": 800, "height": 600}, "launchOptions": {"timeout": 1234}},
        "projects": [
            {"name": "chromium", "testDir": "tests/chrome", "outputDir": "results/chrome",
             "snapshotDir": "shots/chrome", "use": {"channel": "chrome"}},
            {"name": "firefox", "use": {"browserName": "firefox", "launchOptions": {"executablePath": "/own/firefox"}}},
            {"name": "webkit", "use": {"browserName": "webkit"}},
        ],
    }
    config.write_text("module.exports = " + json.dumps(original), encoding="utf-8")
    bridge = tmp_path / "bridge.cjs"  # deliberately not beside the original config
    bridge.write_text(btk.PW_TEST_BRIDGE % json.dumps({"config": str(config), "browser": "/fallback/chromium"}), encoding="utf-8")
    output = subprocess.run([node, "-e", "console.log(JSON.stringify(require(process.argv[1])))", str(bridge)],
                            check=True, capture_output=True, text=True)
    actual = json.loads(output.stdout)
    chrome, firefox, webkit = actual["projects"]
    assert chrome["use"]["launchOptions"] == {"timeout": 1234, "executablePath": "/fallback/chromium"}
    assert "channel" not in chrome["use"]
    assert firefox["use"]["launchOptions"] == {"timeout": 1234, "executablePath": "/own/firefox"}
    assert webkit["use"]["launchOptions"] == {"timeout": 1234}
    assert "executablePath" not in actual["use"]["launchOptions"]
    assert chrome["use"]["viewport"] == original["use"]["viewport"]
    for key, value in (("testDir", "tests/chrome"), ("outputDir", "results/chrome"), ("snapshotDir", "shots/chrome")):
        assert chrome[key] == str(root / value)
    assert actual["testDir"] == str(root / "tests")
    assert actual["snapshotDir"] == str(root / "snapshots")

    # Without projects Playwright's implicit project must stay implicit.
    del original["projects"]
    original["use"]["browserName"] = "firefox"
    config.write_text("module.exports = " + json.dumps(original), encoding="utf-8")
    output = subprocess.run([node, "-e", "console.log(JSON.stringify(require(process.argv[1])))", str(bridge)],
                            check=True, capture_output=True, text=True)
    actual = json.loads(output.stdout)
    assert "projects" not in actual
    assert "executablePath" not in actual["use"]["launchOptions"]


def test_scheduled_revision_is_shared_by_all_existing_ci_producers():
    jobs = _workflow()["jobs"]
    ref = "${{ github.event_name != 'schedule' && github.sha || needs.follow-main.outputs.result-commit-sha }}"
    for name in ("python-result-parity", "node-browserless", "node", "python",
                 "python-browser", "python-browser-optional", "vendor-locked",
                 "stdlib", "development-floor"):
        producer = jobs[name]
        assert "follow-main" in producer["needs"]
        reject = _step(producer, "Reject missing or mismatched scheduled checkout")
        assert "needs.follow-main.outputs.result-commit-sha == ''" in reject["if"]
        assert "steps.checkout.outputs.commit != needs.follow-main.outputs.result-commit-sha" in reject["if"]
        assert reject["run"] == "exit 1"
        actual = next(step for step in producer["steps"] if step.get("id") == "checkout")
        assert actual["with"]["ref"] == ref
    for name in ("python", "stdlib"):
        tree = _step(jobs[name], "Verify scheduled checkout tree")
        assert tree["env"]["EXPECTED_TREE"] == "${{ needs.follow-main.outputs.result-tree-sha }}"
        assert tree["run"] == """git diff --exit-code "$EXPECTED_TREE" 'HEAD^{tree}'"""
    for name in ("python", "vendor-locked", "python-browser", "python-browser-optional", "node-browserless", "node"):
        assert "needs.follow-main.outputs.result-commit-sha != github.sha" in jobs[name]["if"]
    for name in ("python-browser", "python-browser-optional", "node"):
        assert set(jobs[name]["needs"]) == {"changes", "follow-main"}
        for prerequisite in ("python", "node-browserless", "vendor-locked"):
            assert f"needs.{prerequisite}.result" not in jobs[name]["if"]
        assert "needs.follow-main.result == 'success'" in jobs[name]["if"]
        assert "needs.changes.result == 'success'" in jobs[name]["if"]
    assert jobs["follow-main"]["with"]["junit-report"] == "true"
    assert "--junitxml=" in jobs["follow-main"]["with"]["check"]
