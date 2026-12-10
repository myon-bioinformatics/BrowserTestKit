"""🧩 ui_contracts `run`: the command that launches a browser itself and audits a page or a fragment at 320x568, 390x844 and
1440x900. It starts its own Playwright, so it lives in a module of its own: a module-scoped `browsers` fixture elsewhere would
still be running in the same thread."""
from __future__ import annotations

import json
import sys

import pytest

from test_ui_contracts import FIXTURES, uc

CONTRAST = FIXTURES / "contrast-cases.html"
TAP = FIXTURES / "tap-target-cases.html"


# ═══ · the run command ════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.browser
def test_run_audits_a_page_at_three_sizes_and_writes_records(tmp_path, capsys):
    out = tmp_path / "records.json"
    code = uc.main(["run", str(CONTRAST), "--scope", "css:#ok-plain", "--out", str(out)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 0 and len(lines) == 6
    assert lines[0] == "pass contrast css:#ok-plain chromium 320x568" and lines[1].startswith("pass tap_target css:#ok-plain chromium 320x568")
    assert [line.rsplit(" ", 1)[1] for line in lines[::2]] == ["320x568", "390x844", "1440x900"]
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [r["contract"] for r in records] == ["contrast", "tap_target"] * 3 and all(uc.validate(r) == "pass" for r in records)
    assert records[0]["plan"] == {"contract": "contrast", "scope": "css:#ok-plain"} and records[1]["touch"] is True
    assert uc.main(["check", "--viewports", str(out)]) == 0                            # the records satisfy `check --viewports`
    capsys.readouterr()


@pytest.mark.browser
def test_run_fails_on_a_failed_contract_and_takes_options(tmp_path, capsys):
    code = uc.main(["run", CONTRAST.as_uri(), "--scope", "css:#low", "--contract", "contrast", "--size", "390x844", "--size", "1440x900"])
    lines = capsys.readouterr().out.splitlines()
    assert code == 1 and lines == ["fail contrast css:#low chromium 390x844 (contrast_normal)", "fail contrast css:#low chromium 1440x900 (contrast_normal)"]
    code = uc.main(["run", str(TAP), "--scope", "css:#small", "--contract", "tap_target", "--size", "390x844", "--min", "24"])
    assert code == 0 and capsys.readouterr().out == "pass tap_target css:#small chromium 390x844\n"
    code = uc.main(["run", str(TAP), "--scope", "css:#small", "--contract", "tap_target", "--size", "390x844", "--exclude", "button"])
    assert code == 1 and capsys.readouterr().out == "fail tap_target css:#small chromium 390x844 (tap_target_size)\n"
    code = uc.main(["run", str(TAP), "--scope", "css:#shadow", "--contract", "tap_target", "--size", "320x568", "--browser", "firefox"])
    assert code == 0 and capsys.readouterr().out == "pass tap_target css:#shadow firefox 320x568 (not checked: shadow_dom)\n"
    assert not (tmp_path / "records.json").exists()


@pytest.mark.parametrize("argv,message", [
    (["run", "nope.html"], "nope.html: no such file"),
    (["run", "http://127.0.0.1:1/"], "http://127.0.0.1:1/: "),
])
def test_run_input_errors(capsys, argv, message):
    code = uc.main(argv)
    assert code == 2 and capsys.readouterr().err.startswith("ui_contracts: " + message)


def test_run_needs_playwright(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    assert uc.main(["run", str(CONTRAST)]) == 2
    assert capsys.readouterr().err.startswith("ui_contracts: run needs Playwright")


@pytest.mark.parametrize("argv", [["run"], ["run", "p.html", "--size", "1x1"], ["run", "p.html", "--contract", "tabs"], ["run", "p.html", "--browser", "ie"],
                                  ["run", "p.html", "--min", "x"]])
def test_run_usage_errors(argv):
    with pytest.raises(SystemExit) as exc:
        uc.main(argv)
    assert exc.value.code == 2
