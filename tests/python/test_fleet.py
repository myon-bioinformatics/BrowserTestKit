"""Fleet contracts through the parent's shared checks (vendor/fleet_check.py): vendor lock bytes, action and parent pins, Node floor, staging, launcher."""
import unittest
import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("browsertestkit_fleet_check", ROOT / "vendor/fleet_check.py")
fleet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fleet)

PARENT_WORKFLOW_PIN = "main"  # 🔁 own sources follow main (2026-11-28)
ACCEPTED = {
    "vendor/py_launch.cjs",
    "vendor/fleet_check.py",
    "vendor/cli_args.py",
}  # 🔁 locked destinations; they follow main


def test_vendor_lock_matches_checked_in_bytes() -> None:
    fleet.check_lock(ROOT)


def test_launcher_pin_uses_canonical_first_parent_source():
    rows = fleet.check_lock(ROOT)
    for destination in ACCEPTED:
        owner, source = (("myon-bioinformatics/cli_args", "cli_args.py") if destination == "vendor/cli_args.py"
                         else (fleet.PARENT, "tools/" + Path(destination).name))  # the parent keeps its tools in tools/
        assert (rows[destination]["repository"], rows[destination]["source"]) == (owner, source)


# Local rollout contract; adopted vendor locks are deliberately independent.
def test_parent_workflow_references_use_reviewed_rollout_commit():
    pins = fleet.parent_refs(ROOT)
    assert pins, "shared parent references must remain observable"
    assert set(pins) == {PARENT_WORKFLOW_PIN}, pins


# Every executable remote Actions reference must identify immutable code (full SHA and version comment).
@pytest.mark.parametrize("path", sorted((ROOT / ".github/workflows").glob("*.yml")), ids=lambda p: p.name)
def test_all_remote_workflow_actions_and_reusable_jobs_pin_full_sha(path):
    assert fleet.check_actions(ROOT, workflow=path.name), f"{path.name}: no remote references inspected"


# Every job that sets up Node declares the fleet's Node 26 floor via actions/setup-node.
@pytest.mark.parametrize("workflow, job", [
    ("ci.yml", "node-browserless"), ("ci.yml", "node"), ("ci.yml", "python"), ("ci.yml", "python-browser"),
    ("ci.yml", "vendor-locked"), ("ci.yml", "development-floor")])
def test_node_jobs_keep_the_node_26_floor(workflow, job):
    import yaml

    steps = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())["jobs"][job]["steps"]
    setup = next(s for s in steps if s.get("uses", "").startswith("actions/setup-node@"))
    assert str(setup["with"]["node-version"]) == "26.15.1"


# The one staging step (vendor-locked) stages exactly the locked bytes with the pinned parent tool and fails closed.
def test_canonical_staging_preserves_locked_bytes():
    if not (ROOT / ".vendor-sync-tools/tools/vendor_stage.py").is_file() and not os.environ.get("CI"):
        pytest.skip(".vendor-sync-tools not available locally (CI still requires it)")
    commands = fleet.vendor_staging(ROOT)
    assert len(commands) == 1 and all("--kind" not in command for command in commands), commands


# Behavioral regressions for the source-identical shared parent launcher (discovery, sitecustomize, signals).
def test_vendored_launcher_contract():
    if not fleet.node(ci_jobs=None):
        pytest.skip("Node 26+ is not available (set NODE)")
    fleet.launcher_contract(ROOT, "BTK_PYTHON")


# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(fleet.repo_root(__file__), patterns=("*.py", "*.mjs", "*.cjs", "scripts/*", "btklib/*", "examples/*"))

    def test_no_top_level_vendor_package_imports(self):
        # 📦 vendored modules load by path under a repo-unique name (cli_args README: Loading a vendored copy)
        self.assertEqual(fleet.check_no_vendor_package_imports(ROOT), [])

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))
