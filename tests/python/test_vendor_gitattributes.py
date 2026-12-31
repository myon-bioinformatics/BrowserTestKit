"""vendor.lock.json の destination は .gitattributes の -text で守る。

lock は sha256 で正確なバイト列を固定する。Windows の core.autocrlf で
改行が変換されると digest が合わなくなるため、新しい destination を
足したら .gitattributes にも -text 行（または覆うパターン）を足す。
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_every_vendor_destination_is_text_unset():
    if shutil.which("git") is None:
        pytest.skip("git is required to resolve .gitattributes")
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    destinations = sorted({row["destination"] for row in lock["files"]})
    assert destinations, "vendor.lock.json has no destinations"
    result = subprocess.run(
        ["git", "check-attr", "text", "--stdin"],
        cwd=ROOT, input="\n".join(destinations) + "\n",
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"git check-attr unavailable here: {result.stderr.strip()}")
    uncovered = [
        line.rsplit(": text: ", 1)[0]
        for line in result.stdout.splitlines()
        if not line.endswith(": text: unset")
    ]
    assert not uncovered, (
        "vendor destinations without -text in .gitattributes "
        f"(Windows CRLF would break their sha256): {uncovered}"
    )
