"""🧩 ui_contracts `run`: the command that launches a browser itself and audits a page or a fragment at 320x568, 390x844 and
1440x900. The browser lifecycle, the plan it builds and the report are tested against a recording stand-in for Playwright (so
this also runs where Playwright is not installed); two tests then drive a real browser. The real ones live in this module
because `run` starts its own Playwright, which cannot start inside the module-scoped `browsers` fixture of another module."""
from __future__ import annotations

import json
import sys
import types

import pytest

from test_ui_contracts import ENGINES, FIXTURES, uc

CONTRAST = FIXTURES / "contrast-cases.html"
TAP = FIXTURES / "tap-target-cases.html"
SIZES = ["320x568", "390x844", "1440x900"]


def _record(contract, size, ok=True, scope="css:body", browser="chromium", entry=None):
    width, height = map(int, size.split("x"))
    names = ("contrast_normal", "contrast_large") if contract == "contrast" else ("tap_target_size", "tap_target_visible", "tap_target_reachable")
    if ok:
        names = ("scope_present", *names, f"{contract}_observed")
    record = {"schema": "ui-contract/1", "contract": contract, "name": scope, "browser": browser, "viewport": {"width": width, "height": height},
              "status": "pass" if ok else "fail", "checks": [{"name": n, "ok": ok} for n in names],
              "url": "https://example.test/page", "plan": uc._quality_plan(entry or {"scope": scope}, contract)}
    if ok:
        record["counts"] = {"total": 1, "observed": 1, "skipped": 0, "unchecked": 0}
    return record


class _Stage:
    """A recording stand-in for Playwright and for ui_contracts.run: what was launched, opened, loaded, run and closed, in order."""

    def __init__(self, monkeypatch, goto_error=None, records=None, browser_error=None):
        self.log, self.plans, self.touch, self.goto_error, self.records, self.browser_error = [], [], [], goto_error, records, browser_error
        stage = self

        class Page:
            def __init__(self, options, engine):
                self.options, self.engine = options, engine

            def goto(self, url, wait_until):
                stage.log.append(("goto", url, wait_until))
                if stage.goto_error:
                    raise stage.goto_error

        class Context:
            def __init__(self, options, engine):
                self.options, self.engine = options, engine
                stage.log.append(("context", options))

            def new_page(self):
                return Page(self.options, self.engine)

            def close(self):
                stage.log.append("context.close")

        class Browser:
            def __init__(self, engine):
                self.engine = engine

            def new_context(self, **options):
                return Context(options, self.engine)

            def close(self):
                stage.log.append("browser.close")

        class Engine:
            def __init__(self, name):
                self.name = name

            def launch(self):
                stage.log.append(("launch", self.name))
                if stage.browser_error:
                    raise stage.browser_error
                return Browser(self.name)

        class Playwright:
            chromium, firefox, webkit = Engine("chromium"), Engine("firefox"), Engine("webkit")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                stage.log.append("stop")

        module = types.ModuleType("playwright.sync_api")
        module.sync_playwright = Playwright
        monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
        monkeypatch.setitem(sys.modules, "playwright.sync_api", module)

        def fake_run(page, plan, **options):
            stage.plans.append(plan)
            stage.touch.append(options.get("touch"))
            size = f"{page.options['viewport']['width']}x{page.options['viewport']['height']}"
            return stage.records(size, plan) if stage.records else [_record(entry["contract"], size, scope=entry["scope"], browser=page.engine, entry=entry) for entry in plan]

        monkeypatch.setattr(uc, "run", fake_run)


def test_run_audits_both_contracts_at_three_sizes_by_default(monkeypatch, capsys, tmp_path):
    stage = _Stage(monkeypatch)
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>", encoding="utf-8")
    assert uc.main(["run", str(page)]) == 0
    plan = [{"contract": "contrast", "scope": "css:body"}, {"contract": "tap_target", "scope": "css:body", "min": 40.0}]
    assert stage.plans == [plan] * 3 and stage.touch == [True, True, False]
    assert stage.log == [("launch", "chromium")] + [item for size in SIZES for item in (
        ("context", uc.context_options(size, "chromium")), ("goto", page.resolve().as_uri(), "load"), "context.close")] + ["browser.close", "stop"]
    assert capsys.readouterr().out == "".join(
        f"pass {contract} css:body chromium {size}\n" for size in SIZES for contract in ("contrast", "tap_target"))


def test_run_takes_its_options_from_the_command_line(monkeypatch, capsys, tmp_path):
    stage = _Stage(monkeypatch)
    out = tmp_path / "records.json"
    code = uc.main(["run", "https://example.org/a?b=1", "--contract", "tap_target", "--scope", "css:#低い", "--min", "44", "--exclude", ".skip",
                    "--size", "390x844", "--size", "1440x900", "--browser", "webkit", "--out", str(out)])
    assert code == 0 and capsys.readouterr().out == "pass tap_target css:#低い webkit 390x844\npass tap_target css:#低い webkit 1440x900\n"
    assert stage.plans == [[{"contract": "tap_target", "scope": "css:#低い", "min": 44.0, "exclude": ".skip"}]] * 2 and stage.touch == [True, False]
    assert stage.log == [("launch", "webkit"), ("context", uc.context_options("390x844", "webkit")), ("goto", "https://example.org/a?b=1", "load"),
                         "context.close", ("context", uc.context_options("1440x900", "webkit")), ("goto", "https://example.org/a?b=1", "load"),
                         "context.close", "browser.close", "stop"]
    records = [_record("tap_target", size, scope="css:#低い", browser="webkit", entry=stage.plans[0][0]) for size in ("390x844", "1440x900")]
    assert out.read_text(encoding="utf-8") == json.dumps(records, ensure_ascii=False, indent=1) + "\n" and "低い" in out.read_text(encoding="utf-8")
    code = uc.main(["run", "http://127.0.0.1/x", "--contract", "contrast", "--contract", "tap_target", "--size", "320x568", "--browser", "firefox"])
    assert code == 0 and stage.plans[-1] == [{"contract": "contrast", "scope": "css:body"}, {"contract": "tap_target", "scope": "css:body", "min": 40.0}]
    assert ("context", uc.context_options("320x568", "firefox")) in stage.log and "is_mobile" not in uc.context_options("320x568", "firefox")


@pytest.mark.parametrize("browser", ["chromium", "firefox", "webkit"])
def test_run_launches_the_chosen_engine(monkeypatch, capsys, browser):
    stage = _Stage(monkeypatch)
    assert uc.main(["run", "http://127.0.0.1/", "--browser", browser, "--size", "1440x900"]) == 0
    assert stage.log[0] == ("launch", browser) and capsys.readouterr().out.count(f" {browser} 1440x900") == 2


def test_run_exits_1_when_a_record_failed(monkeypatch, capsys):
    _Stage(monkeypatch, records=lambda size, plan: [_record("contrast", size, ok=False)])
    assert uc.main(["run", "http://127.0.0.1/", "--size", "390x844", "--size", "1440x900"]) == 1
    assert capsys.readouterr().out == ("fail contrast css:body chromium 390x844 (contrast_normal, contrast_large)\n"
                                       "fail contrast css:body chromium 1440x900 (contrast_normal, contrast_large)\n")


def test_run_closes_everything_and_names_the_first_line_when_the_page_fails(monkeypatch, capsys):
    stage = _Stage(monkeypatch, goto_error=RuntimeError("net::ERR_CONNECTION_REFUSED at http://x/\nCall log:\n  - navigating"))
    assert uc.main(["run", "http://x/", "--size", "390x844"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "ui_contracts: http://x/: net::ERR_CONNECTION_REFUSED at http://x/\n"
    assert stage.log[-3:] == ["context.close", "browser.close", "stop"] and stage.plans == []


def test_run_stops_playwright_when_the_browser_will_not_start(monkeypatch, capsys):
    stage = _Stage(monkeypatch, browser_error=RuntimeError("no browser"))
    assert uc.main(["run", "http://x/"]) == 2 and capsys.readouterr().err == "ui_contracts: http://x/: no browser\n"
    assert stage.log == [("launch", "chromium"), "stop"]


def test_run_refuses_a_record_that_is_not_ui_contract_1(monkeypatch, capsys):
    _Stage(monkeypatch, records=lambda size, plan: [dict(_record("contrast", size), status="fail")])
    assert uc.main(["run", "http://127.0.0.1/", "--size", "390x844"]) == 2
    assert capsys.readouterr().err == "ui_contracts: status fail does not follow from its checks\n"


def test_run_needs_an_existing_file_or_a_url(monkeypatch, capsys):
    stage = _Stage(monkeypatch)
    assert uc.main(["run", "nope.html"]) == 2
    assert capsys.readouterr().err == "ui_contracts: nope.html: no such file\n" and stage.log == []


def test_run_needs_playwright(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    assert uc.main(["run", str(CONTRAST)]) == 2
    assert capsys.readouterr().err == ("ui_contracts: run needs Playwright "
                                       "(python -m pip install playwright; python -m playwright install chromium)\n")


@pytest.mark.parametrize("argv", [["run"], ["run", "p.html", "--size", "1x1"], ["run", "p.html", "--contract", "tabs"], ["run", "p.html", "--browser", "ie"],
                                  ["run", "p.html", "--min", "x"]])
def test_run_usage_errors(argv):
    with pytest.raises(SystemExit) as exc:
        uc.main(argv)
    assert exc.value.code == 2


def test_run_help_names_the_contracts_and_sizes(capsys):
    with pytest.raises(SystemExit):
        uc.main(["run", "--help"])
    out = capsys.readouterr().out
    assert "{contrast,tap_target,input_readiness,signs}" in out and "{320x568,390x844,1440x900}" in out and "{chromium,firefox,webkit}" in out and "--out OUT" in out


# ═══ · a real browser ═════════════════════════════════════════════════════════════════════════════════════

@pytest.mark.browser
def test_run_audits_a_page_at_three_sizes_and_writes_records(tmp_path, capsys):
    out = tmp_path / "records.json"
    code = uc.main(["run", str(CONTRAST), "--scope", "css:#ok-plain", "--out", str(out)])
    lines = capsys.readouterr().out.splitlines()
    assert code == 1 and len(lines) == 6
    assert lines[0] == "pass contrast css:#ok-plain chromium 320x568"
    assert lines[1] == "fail tap_target css:#ok-plain chromium 320x568 (tap_target_observed)"
    assert [line.rsplit(" ", 1)[1] for line in lines[::2]] == SIZES
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [r["contract"] for r in records] == ["contrast", "tap_target"] * 3
    assert [uc.validate(r) for r in records] == ["pass", "fail"] * 3
    assert records[0]["plan"] == {"contract": "contrast", "scope": "css:#ok-plain", "normal": 4.5, "large": 3.0, "exclude": None}
    assert records[0]["counts"]["observed"] == 1 and records[1]["counts"]["observed"] == 0 and records[1]["touch"] is True
    assert uc.main(["check", "--viewports", str(out)]) == 1  # complete viewport coverage is not sufficient
    capsys.readouterr()


@pytest.mark.browser
def test_run_fails_on_a_failed_contract_and_takes_options(capsys):
    code = uc.main(["run", CONTRAST.as_uri(), "--scope", "css:#low", "--contract", "contrast", "--size", "390x844", "--size", "1440x900"])
    assert code == 1 and capsys.readouterr().out == ("fail contrast css:#low chromium 390x844 (contrast_normal)\n"
                                                     "fail contrast css:#low chromium 1440x900 (contrast_normal)\n")
    code = uc.main(["run", str(TAP), "--scope", "css:#small", "--contract", "tap_target", "--size", "390x844", "--min", "24"])
    assert code == 0 and capsys.readouterr().out == "pass tap_target css:#small chromium 390x844\n"
    for exclude, failure in (("button", "tap_target_observed"), (None, "tap_target_visible")):
        argv = ["run", str(TAP), "--scope", "css:#transparent", "--contract", "tap_target", "--size", "390x844", "--browser", "chromium"]
        assert uc.main(argv + ["--exclude", exclude] * (exclude is not None)) == 1
        assert capsys.readouterr().out == f"fail tap_target css:#transparent chromium 390x844 ({failure})\n"


@pytest.mark.browser
@pytest.mark.parametrize("browser_name", ENGINES)
def test_run_takes_the_browser_option(capsys, browser_name):
    code = uc.main(["run", str(TAP), "--scope", "css:#shadow", "--contract", "tap_target", "--size", "320x568", "--browser", browser_name])
    assert code == 1 and capsys.readouterr().out == f"fail tap_target css:#shadow {browser_name} 320x568 (tap_target_observed; not checked: shadow_dom)\n"


@pytest.mark.browser
def test_run_reports_a_page_that_does_not_load(capsys):
    assert uc.main(["run", "http://127.0.0.1:1/", "--size", "390x844"]) == 2
    assert capsys.readouterr().err.startswith("ui_contracts: http://127.0.0.1:1/: ")
