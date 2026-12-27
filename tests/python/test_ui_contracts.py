"""🧩 ui_contracts: functional UI pattern contracts (dialog, drawer, tabs, gesture alternatives), judged right after each action.
Every contract runs on a page that keeps it and on pages that break it one way at a time, in Chromium, Firefox and WebKit at
390x844 (is_mobile, has_touch) and 1440x900. Where btk cannot send a gesture (Firefox, WebKit, no hasTouch) the record says unsupported."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "ui_contracts"
_spec = importlib.util.spec_from_file_location("ui_contracts", ROOT / "btklib" / "ui_contracts.py")
uc = importlib.util.module_from_spec(_spec)
assert _spec.loader
_spec.loader.exec_module(uc)
ENGINES = ["chromium", "firefox", "webkit"]
SWIPE = {"gesture": "swipe:css:.row", "alternative": "click:role:button[name=削除]", "state": "css:#list"}


# ═══ · plan grammar ═══════════════════════════════════════════════════════════════════════════════════════

def test_locators_follow_btk_and_take_role_with_a_name():
    assert uc._address("role:button[name=削除]") == "role:button/%E5%89%8A%E9%99%A4#0"
    assert uc._address("role:button[name=a=b]") == "role:button/a%3Db#0"
    assert uc._address("css:.row") == "css:.row" and uc._address("id:x") == "id:x"
    assert uc._first("css:.row") == "css:.row >> nth=0"
    assert uc._first("css:.row >> nth=2") == "css:.row >> nth=2" and uc._first("id:x") == "id:x"


def test_steps_are_btk_steps():
    swipe = uc._step("swipe:css:.row")
    assert (swipe["action"], swipe["locator"], swipe["dx"], swipe["dy"]) == ("swipe", "css:.row >> nth=0", 160, 0)
    assert uc._step("swipe:css:.row=-120,0")["dx"] == -120
    click = uc._step("click:role:button[name=削除]")
    assert (click["action"], click["locator"]) == ("click", "role:button/%E5%89%8A%E9%99%A4#0")
    drag = uc._step("drag:css:.a=css:.b")
    assert (drag["locator"], drag["to"]) == ("css:.a >> nth=0", "css:.b >> nth=0")
    assert uc._step("press:Delete")["key"] == "Delete" and uc._step("press:Delete")["locator"] is None
    assert uc._step("reload")["action"] == "reload"


class _Roles:
    def __init__(self):
        self.calls = []

    def get_by_role(self, role, **kwargs):
        self.calls.append((role, kwargs))
        return self

    def locator(self, selector):
        self.calls.append(selector)
        return self

    def nth(self, n):
        self.calls.append(n)
        return self


def test_only_the_usable_check_finds_hidden_role_matches():
    page = _Roles()
    uc._locate(page, "role:button[name=削除]")
    uc._locate(page, "role:button[name=削除]", hidden=True)
    uc._locate(page, "css:.row", hidden=True)
    assert page.calls == [("button", {"name": "削除", "exact": True}), 0,
                          ("button", {"name": "削除", "exact": True, "include_hidden": True}), 0, ".row >> nth=0"]


def test_viewports_and_context_options():
    assert set(uc.VIEWPORTS) == {"390x844", "1440x900"}
    assert uc.context_options("390x844", "webkit") == {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
    firefox = uc.context_options("390x844", "firefox")
    assert firefox == {"viewport": {"width": 390, "height": 844}, "has_touch": True}
    firefox["viewport"]["width"] = 1
    assert uc.VIEWPORTS["390x844"]["viewport"]["width"] == 390 and uc.VIEWPORTS["390x844"]["is_mobile"] is True
    assert uc.context_options("1440x900", "chromium") == {"viewport": {"width": 1440, "height": 900}}


def test_status_follows_the_checks():
    ok, bad = {"name": "a", "ok": True}, {"name": "b", "ok": False}
    assert uc.status_of([ok], None) == "pass" and uc.status_of([], None) == "pass"
    assert uc.status_of([ok, bad], None) == "fail" and uc.status_of([bad], {"reason": "r"}) == "fail"
    assert uc.status_of([ok], {"reason": "r"}) == "unsupported"


def test_an_unknown_contract_is_refused():
    with pytest.raises(ValueError, match="unknown contract 'stepper'"):
        uc.check(None, {"contract": "stepper"})
    with pytest.raises(ValueError, match="unknown contract ''"):
        uc.check(None, {})


class _Browser:
    class browser_type:
        name = "webkit"


class _Page:
    """Enough of a Page for _Run; the locator h:1 is refused by btk, which becomes a failed "error" check."""
    url = "http://127.0.0.1:8000/a/b?secret=1#frag"
    viewport_size = {"width": 390, "height": 844}

    class context:
        browser = _Browser

    def __init__(self):
        self.calls, self.moves = [], []
        self.mouse = type("Mouse", (), {"move": lambda _self, x, y: self.moves.append((x, y))})()

    def evaluate(self, script, *args):
        self.calls.append(script)
        return True

    def reload(self, **kwargs):
        self.calls.append(("reload", kwargs))


def test_an_exception_is_a_failed_error_check_and_the_url_is_trimmed():
    page = _Page()
    record = uc.check(page, {"contract": "dialog", "opener": "h:1", "name": "設定", "n": 1})
    assert record["status"] == "fail" and record["browser"] == "webkit" and record["touch"] is True
    assert record["url"] == "http://127.0.0.1:8000/a/b" and record["plan"] == {"contract": "dialog", "opener": "h:1", "name": "設定"}
    assert record["name"] == "設定" and record["viewport"] == {"width": 390, "height": 844}
    (error,) = record["checks"]
    assert error["name"] == "error" and error["detail"].startswith("InspectError: ") and "\n" not in error["detail"]
    assert page.calls == ["navigator.maxTouchPoints > 0"] and page.moves == [(0, 0)]
    assert "unsupported" not in record and "not_checked" not in record and "form" not in record
    record = uc.check(page, {"contract": "dialog", "opener": "h:1"}, browser="firefox", touch=False)
    assert (record["browser"], record["touch"], record["name"]) == ("firefox", False, "h:1")
    assert uc.check(page, {"contract": "tabs", "tablist": "h:1"})["name"] == "h:1"
    assert uc.check(page, {"gesture": "swipe:h:1"})["name"] == "swipe:h:1"
    assert uc.check(page, {"contract": "tabs"}, touch=True)["name"] == "tabs"


def test_run_resets_before_each_entry():
    page, seen = _Page(), []
    records = uc.run(page, [{"contract": "dialog", "opener": "h:1"}] * 2, touch=False)
    assert [r["status"] for r in records] == ["fail", "fail"] and page.calls.count(("reload", {"wait_until": "load"})) == 2
    uc.run(page, [{"contract": "dialog", "opener": "h:1"}], reset=lambda: seen.append(1), touch=False)
    assert seen == [1]


# ═══ · CLI ═══════════════════════════════════════════════════════════════════════════════════════════════

def _record(**changes):
    record = {"schema": "ui-contract/1", "contract": "dialog", "name": "#open", "browser": "chromium",
              "viewport": {"width": 390, "height": 844}, "status": "pass", "checks": [{"name": "opens", "ok": True}]}
    record.update(changes)
    return record


def _cli(tmp_path, capsys, data, *flags, raw=None):
    path = tmp_path / "records.json"
    path.write_text(raw if raw is not None else json.dumps(data, ensure_ascii=False), encoding="utf-8")
    code = uc.main(["check", *flags, str(path)])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_exit_codes(tmp_path, capsys):
    code, out, _ = _cli(tmp_path, capsys, _record())
    assert code == 0 and out == "pass dialog #open chromium 390x844\n"
    failed = _record(status="fail", checks=[{"name": "opens", "ok": True}, {"name": "focus_moves_inside", "ok": False}])
    code, out, _ = _cli(tmp_path, capsys, [_record(), failed])
    assert code == 1 and out.splitlines()[1] == "fail dialog #open chromium 390x844 (focus_moves_inside)"
    unsupported = _record(contract="gesture", status="unsupported", checks=[], unsupported={"step": "swipe", "reason": "x" * 200})
    code, out, _ = _cli(tmp_path, capsys, unsupported)
    assert code == 0 and out == f"unsupported gesture #open chromium 390x844 ({'x' * 120})\n"
    shallow = _record(contract="drawer", not_checked={"focus_moves_inside": "r1", "background": "r2"})
    code, out, _ = _cli(tmp_path, capsys, shallow)
    assert code == 0 and out == "pass drawer #open chromium 390x844 (not checked: background, focus_moves_inside)\n"
    both = dict(shallow, status="fail", checks=[{"name": "closes_by_escape", "ok": False}, {"name": "opens", "ok": False}])
    code, out, _ = _cli(tmp_path, capsys, both)
    assert code == 1 and out == "fail drawer #open chromium 390x844 (closes_by_escape, opens; not checked: background, focus_moves_inside)\n"
    gone = _record(contract="gesture", status="unsupported", checks=[], unsupported={"reason": "no touch"}, not_checked={"x": "y"})
    code, out, _ = _cli(tmp_path, capsys, gone)
    assert code == 0 and out == "unsupported gesture #open chromium 390x844 (no touch; not checked: x)\n"
    lines = "\n".join(json.dumps(r) for r in (_record(), _record(viewport={"width": 1440, "height": 900}))) + "\n\n"
    code, out, _ = _cli(tmp_path, capsys, None, "--viewports", raw=lines)
    assert code == 0 and out.count("pass") == 2
    code, out, _ = _cli(tmp_path, capsys, [_record(), _record(browser="webkit", viewport={"width": 1440, "height": 900})], "--viewports")
    assert code == 1 and "missing dialog #open chromium 1440x900" in out and "missing dialog #open webkit 390x844" in out
    code, out, _ = _cli(tmp_path, capsys, [_record()])
    assert code == 0


def test_cli_reads_stdin(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_record())))
    assert uc.main(["check", "-"]) == 0 and capsys.readouterr().out.startswith("pass")


@pytest.mark.parametrize("data,raw,message", [
    (None, "{not json", "not JSON or JSON lines"),
    ([], None, "no records"),
    ({"schema": "x"}, None, "[0]: not a ui-contract/1 record"),
    ([1], None, "not a ui-contract/1 record"),
    (_record(contract="stepper"), None, "unknown contract 'stepper'"),
    (_record(status="ok"), None, "status must be one of pass, fail, unsupported"),
    (_record(checks={"name": "a"}), None, "checks must be a list"),
    (_record(checks=[{"name": "a", "ok": 1}]), None, "checks must be a list"),
    (_record(checks=[{"name": 1, "ok": True}]), None, "checks must be a list"),
    (_record(checks=["a"]), None, "checks must be a list"),
    (_record(viewport=None), None, "viewport must have integer width and height"),
    (_record(viewport={"width": 390, "height": "844"}), None, "viewport must have integer"),
    (_record(viewport={"width": 390.0, "height": 844}), None, "viewport must have integer"),
    (_record(unsupported={"reason": ""}), None, "unsupported must give a reason"),
    (_record(unsupported={"reason": 3}), None, "unsupported must give a reason"),
    (_record(unsupported="no"), None, "unsupported must give a reason"),
    (_record(checks=[]), None, "a record without checks must be unsupported"),
    (_record(not_checked={}), None, "not_checked must map each unchecked part to a non-empty reason"),
    (_record(not_checked=["background"]), None, "not_checked must map"),
    (_record(not_checked={"background": ""}), None, "not_checked must map"),
    (_record(not_checked={"background": 1}), None, "not_checked must map"),
    (_record(not_checked={"": "why"}), None, "not_checked must map"),
    (_record(not_checked={"a": "why", "b": None}), None, "not_checked must map"),
    (_record(status="fail"), None, "status fail does not follow from its checks"),
    (_record(status="unsupported"), None, "status unsupported does not follow"),
    (_record(checks=[{"name": "a", "ok": False}]), None, "status pass does not follow"),
])
def test_cli_input_errors(tmp_path, capsys, data, raw, message):
    code, out, err = _cli(tmp_path, capsys, data, raw=raw)
    assert code == 2 and message in err and err.startswith("ui_contracts: ")


def test_cli_missing_file_and_usage(tmp_path, capsys):
    assert uc.main(["check", str(tmp_path / "nope.json")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("ui_contracts: ") and err.rstrip().endswith("nope.json: No such file or directory")
    with pytest.raises(SystemExit) as exc:
        uc.main([])
    assert exc.value.code == 2


def test_cli_runs_as_a_script_without_site(tmp_path):
    import subprocess
    path = tmp_path / "r.json"
    path.write_text(json.dumps(_record(status="fail", checks=[{"name": "opens", "ok": False}])), encoding="utf-8")
    done = subprocess.run([sys.executable, "-S", str(ROOT / "btklib" / "ui_contracts.py"), "check", str(path)], capture_output=True, text=True)
    assert done.returncode == 1 and done.stdout.startswith("fail dialog")
    assert "btk" not in subprocess.run([sys.executable, "-S", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
                                        "import btklib.ui_contracts as ui_contracts; ui_contracts.load; print(' '.join(sorted(sys.modules)))"],
                                       capture_output=True, text=True).stdout.split()


def test_cli_runs_as_the_main_module(tmp_path, monkeypatch, capsys):
    import runpy
    path = tmp_path / "r.json"
    path.write_text(json.dumps(_record()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["ui_contracts", "check", str(path)])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("btklib.ui_contracts", run_name="__main__")
    assert exc.value.code == 0 and capsys.readouterr().out == "pass dialog #open chromium 390x844\n"


# ═══ · real browsers ═════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def browsers():
    launched, holder = {}, {}

    def get(name):
        if name not in launched:
            from playwright.sync_api import sync_playwright
            if "pw" not in holder:
                holder["pw"] = sync_playwright().start()
            launched[name] = getattr(holder["pw"], name).launch()
        return launched[name]

    yield get
    for browser in launched.values():
        browser.close()
    if "pw" in holder:
        holder["pw"].stop()


def _page(browsers, browser_name, viewport):
    context = browsers(browser_name).new_context(**uc.context_options(viewport, browser_name))
    return context, context.new_page()


def _records(page, name, plan, query="", **options):
    page.goto((FIXTURES / name).as_uri() + (f"?break={query}" if query else ""))
    return uc.run(page, plan, touch="has_touch" in uc.VIEWPORTS[viewport_of(page)], **options)


def viewport_of(page):
    return f"{page.viewport_size['width']}x{page.viewport_size['height']}"


def _failed(record):
    return {c["name"] for c in record["checks"] if not c["ok"]}


def _assert_pass(record):
    assert record["status"] == "pass", record
    assert record["checks"] and all(c["ok"] for c in record["checks"])
    assert uc.validate(json.loads(json.dumps(record))) == "pass"


def test_native_control_capture_checks_scope_and_keeps_values_in_the_browser():
    class Scope:
        def __init__(self, count):
            self.matches = count
        def count(self):
            return self.matches
        def evaluate_handle(self, script, options):
            assert script == uc._CAPTURE_CONTROLS
            assert options["exclude"] == ".design"
            assert options["attributes"].count("id") == 1 and "data-act" in options["attributes"]
            return self
        def evaluate(self, script):
            assert script == "compare => compare()"
            return {"ok": True}

    for count in (0, 2):
        with pytest.raises(ValueError, match="exactly one"):
            uc.capture_native_controls(Scope(count))
    for args in ({"exclude": ""}, {"attributes": "id"}, {"attributes": ("unsafe name",)}):
        with pytest.raises(ValueError):
            uc.capture_native_controls(Scope(1), **args)
    snapshot = uc.capture_native_controls(Scope(1), exclude=".design", attributes=("id", "data-act"))
    assert uc.compare_native_controls(snapshot) == {"ok": True}


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_native_controls_survive_layout_switch_but_not_state_damage(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    fixture = """
      <main id="workshop">
        <div id="design"><select id="preset"><option>standard</option><option>compact</option></select></div>
        <form id="form"><section id="tools">
          <button id="save" type="button" data-act="save">💾 保存</button>
          <input id="name" value="synthetic private draft" required>
          <input id="tick" type="checkbox" checked>
          <select id="kind"><option value="a" selected>A</option><optgroup label="Group"><option value="b">B</option></optgroup></select>
          <textarea id="notes" readonly>private fixture</textarea>
          <button id="hidden" hidden type="button">Initially hidden</button>
          <button id="disabled" disabled type="button">Initially disabled</button>
        </section></form>
      </main>"""
    try:
        for script, expected in (
            ("tools.append(save); save.textContent='保存'; preset.value='compact'", None),
            ("save.remove()", "missing"),
            ("tools.append(save.cloneNode(true))", "added"),
            ("save.replaceWith(save.cloneNode(true))", "missing"),
            ("save.disabled=true", "enabled"),
            ("save.hidden=true", "shown"),
            ("save.style.visibility='hidden'", "shown"),
            ("save.style.pointerEvents='none'", "usable"),
            ("nameField.value='another private draft'", "value"),
            ("nameField.required=false", "required"),
            ("tick.checked=false", "checked"),
            ("kind.value='b'", "options"),
            ("kind.options[1].disabled=true", "options"),
            ("kind.querySelector('optgroup').disabled=true", "options"),
            ("kind.disabled=true", "enabled"),
            ("notes.readOnly=false", "readonly"),
            ("save.dataset.act='other'", "attr:data-act"),
            ("hidden.hidden=false", "shown"),
        ):
            page.set_content(fixture)
            before = uc.capture_native_controls(page.locator("#workshop"), exclude="#design",
                                               attributes=("data-act",))
            try:
                page.evaluate("""script => {
                  const tools=document.querySelector('#tools'), save=document.querySelector('#save'),
                    preset=document.querySelector('#preset'), nameField=document.querySelector('#name'),
                    tick=document.querySelector('#tick'), kind=document.querySelector('#kind'),
                    notes=document.querySelector('#notes'), hidden=document.querySelector('#hidden');
                  eval(script);
                  if (script.includes('optgroup')) {
                    // The selected option is unchanged; only B's effective availability changed.
                    if (kind.value !== 'a' || kind.options[1].disabled || !kind.options[1].matches(':disabled'))
                      throw new Error('optgroup fixture did not disable its option effectively');
                  }
                }""", script)
                record = uc.compare_native_controls(before)
                assert record["before"] == 7
                assert "private" not in json.dumps(record) and "another" not in json.dumps(record)
                if expected is None:
                    assert record == {"ok": True, "before": 7, "after": 7, "added": 0, "changes": []}
                else:
                    assert not record["ok"], script
                    if expected == "added":
                        assert record["added"] == 1
                    else:
                        assert any(expected in row["fields"] for row in record["changes"]), (script, record)
                    if script.startswith("save.replaceWith"):
                        assert record["added"] == 1 and record["after"] == 7
            finally:
                before.dispose()
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_native_controls_distinguish_closed_details_content_from_its_summary(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    try:
        page.set_content("""
          <main id="workshop" style="max-width:300px">
            <details id="outer" open>
              <summary id="opener">Details <a id="summary-link" href="#keep">Keep</a></summary>
              <a id="hidden-link" href="#away">Hidden link</a>
              <textarea id="source">synthetic private draft</textarea>
              <details id="nested">
                <summary id="nested-opener">Nested details</summary>
                <input id="nested-value" value="private nested draft">
              </details>
              <summary id="extra-summary">Non-first summary</summary>
            </details>
          </main>""")

        def check(visible, hidden):
            for key in visible:
                assert page.locator(f"#{key}").evaluate(uc._USABLE) == {"shown": True, "usable": True}, key
            for key in hidden:
                assert page.locator(f"#{key}").evaluate(uc._USABLE) == {"shown": False, "usable": False}, key

        check(("opener", "summary-link", "hidden-link", "source", "nested-opener", "extra-summary"),
              ("nested-value",))
        # Closing an already laid-out disclosure can leave nonzero geometry for
        # content the browser no longer paints or focuses. The summary remains live.
        page.locator("#opener").click(position={"x": 5, "y": 5})
        assert not page.locator("#outer").evaluate("el => el.open")
        check(("opener", "summary-link"),
              ("hidden-link", "source", "nested-opener", "nested-value", "extra-summary"))

        before = uc.capture_native_controls(page.locator("#workshop"))
        try:
            page.evaluate("""() => {
              document.querySelector('#workshop').style.maxWidth='500px';
              document.querySelector('#source').style.width='90%';
            }""")
            assert uc.compare_native_controls(before) == {
                "ok": True, "before": 7, "after": 7, "added": 0, "changes": []}
            # Hidden content remains inventoried: changing a draft still fails.
            page.locator("#source").evaluate("el => {el.value='changed draft'}")
            record = uc.compare_native_controls(before)
            assert record["changes"] == [{"index": 3, "fields": ["value"]}]
            assert not record["ok"] and "draft" not in json.dumps(record)
            page.locator("#source").evaluate("el => {el.value='synthetic private draft'}")
            assert uc.compare_native_controls(before)["ok"]
            # Reopening changes the actual functional state, not just summary text.
            page.locator("#opener").click(position={"x": 5, "y": 5})
            assert page.locator("#outer").evaluate("el => el.open")
            check(("opener", "summary-link", "hidden-link", "source", "nested-opener", "extra-summary"),
                  ("nested-value",))
            record = uc.compare_native_controls(before)
            assert not record["ok"] and record["added"] == 0
            changes = {row["index"]: set(row["fields"]) for row in record["changes"]}
            assert "open" in changes[0]
            for index in (2, 3, 4, 6):
                assert {"shown", "usable"} <= changes[index]
            assert 1 not in changes and 5 not in changes
        finally:
            before.dispose()
    finally:
        context.close()


DIALOG = {"contract": "dialog", "opener": "css:#open"}


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_dialog_contract(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    try:
        page.goto((FIXTURES / "dialog.html").as_uri())
        record = uc.check(page, DIALOG)                                        # touch and browser read from the page
        _assert_pass(record)
        assert record["browser"] == browser_name and record["viewport"] == uc.VIEWPORTS[viewport]["viewport"]
        assert record["checks"][0] == {"name": "opener_usable", "ok": True}                # no empty detail
        names = [c["name"] for c in record["checks"]]
        assert names == ["opener_usable", "opens", "focus_moves_inside", "background_not_clickable", "background_not_focusable",
                         "closes_by_escape", "focus_returns_after_escape", "reopens", "close_button_usable", "closes_by_button",
                         "focus_returns_after_button"]
        for record in _records(page, "dialog.html", [dict(DIALOG, panel="css:#dlg", close="css:#close", background="css:#bg")]):
            _assert_pass(record)
        for record in _records(page, "dialog-broken.html", [DIALOG, dict(DIALOG, panel="css:#dlg", close="css:#close")], "none"):
            _assert_pass(record)
        cases = {
            "role": {"opens"}, "focus": {"focus_moves_inside"}, "background": {"background_not_clickable", "background_not_focusable"},
            "escape": {"closes_by_escape"}, "return": {"focus_returns_after_escape", "focus_returns_after_button"},
            "hover": {"close_button_usable"}, "once": {"reopens"}, "noclose": {"close_button_usable"},
        }
        for flag, want in cases.items():
            (record,) = _records(page, "dialog-broken.html", [DIALOG], flag)
            assert record["status"] == "fail" and _failed(record) == want, (flag, record)
        (record,) = _records(page, "dialog-broken.html", [DIALOG], "escape")
        assert [c["name"] for c in record["checks"]][-4:] == ["closes_by_escape", "close_button_usable", "closes_by_button", "focus_returns_after_button"]
        (record,) = _records(page, "dialog-broken.html", [DIALOG], "noclose")
        assert record["checks"][-1]["detail"] == "no button named close/閉じる/× inside the panel"
        (record,) = _records(page, "dialog-broken.html", [DIALOG], "hover")
        assert record["checks"][-1]["detail"] == "the close button is not usable without hover"
        (record,) = _records(page, "dialog-broken.html", [dict(DIALOG, panel="css:#dlg")], "role")
        assert _failed(record) == {"opens"} and record["checks"][-1]["detail"] == "panel has no role=dialog and is not <dialog open>"
        (record,) = _records(page, "dialog-broken.html", [DIALOG], "role")
        assert record["checks"][-1]["detail"] == "no shown panel"
        (record,) = _records(page, "dialog-broken.html", [dict(DIALOG, close="css:#close")], "hover")
        assert _failed(record) == {"close_button_usable"} and record["checks"][-1]["detail"] == "css:#close is not shown"
        (record,) = _records(page, "dialog-broken.html", [dict(DIALOG, close="css:#nope")], "none")
        assert _failed(record) == {"close_button_usable"} and record["checks"][-1]["detail"] == "css:#nope is missing"
        (record,) = _records(page, "dialog.html", [dict(DIALOG, opener="css:#nope")])
        assert [(c["name"], c["ok"]) for c in record["checks"]] == [("opener_usable", False)]
        (record,) = _records(page, "dialog-broken.html", [DIALOG])                # every behaviour broken: no dialog opens
        assert _failed(record) == {"opens"}
    finally:
        context.close()


DISCLOSURE = {"contract": "disclosure", "opener": "css:#summary", "panel": "css:#content"}


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_native_disclosure_without_application_javascript(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    try:
        html = ('<meta name="viewport" content="width=device-width">'
                '<details><summary id="summary">説明</summary>'
                '<p id="content">内容</p></details>')
        page.set_content(html)
        record = uc.check(page, DISCLOSURE)
        _assert_pass(record)
        assert [c["name"] for c in record["checks"]] == [
            "opener_usable", "panel_present", "native_disclosure",
            "initially_closed", "opens_by_pointer", "closes_by_pointer",
            "opens_by_enter", "closes_by_space"]
        for bad, expected in (
            (html.replace("<details>", "<details open>"), "initially_closed"),
            (html.replace("<details>", "<div>").replace("</details>", "</div>"), "native_disclosure"),
            (html.replace('<p id="content">', '<p id="content" hidden>'), "opens_by_pointer"),
            (html.replace('<summary id="summary">', '<summary id="summary" onclick="event.preventDefault()">'),
             "opens_by_pointer"),
            (html.replace('<summary id="summary">', '<summary id="summary" onclick="if (this.parentElement.open) event.preventDefault()">'),
             "closes_by_pointer"),
            (html.replace('<summary id="summary">', '<summary id="summary" onkeydown="event.preventDefault()">'),
             "opens_by_enter"),
            (html.replace('id="content"', 'id="other"'), "panel_present"),
        ):
            page.set_content(bad)
            record = uc.check(page, DISCLOSURE)
            assert record["status"] == "fail" and _failed(record) == {expected}, record
        page.set_content(html)
        record = uc.check(page, dict(DISCLOSURE, opener="css:#nope"))
        assert record["status"] == "fail" and record["checks"] == [{"name": "opener_usable", "ok": False, "detail": "css:#nope is missing"}]
    finally:
        context.close()


DRAWER = {"contract": "drawer", "opener": "css:#toggle"}
DETAILS = {"contract": "drawer", "opener": "css:#menu-summary"}


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_drawer_contract_with_aria_expanded_and_details(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    try:
        aria, details = _records(page, "drawer.html", [DRAWER, DETAILS])
        for record in (aria, details):
            _assert_pass(record)
        assert {"expanded_true_when_open", "expanded_false_after_escape", "expanded_false_after_button",
                "background_not_clickable"} <= {c["name"] for c in aria["checks"]} and "not_checked" not in aria
        assert [c["name"] for c in details["checks"]] == [
            "opener_usable", "opens", "expanded_true_when_open", "closes_by_escape", "focus_returns_after_escape",
            "expanded_false_after_escape", "reopens", "close_button_usable", "closes_by_button", "focus_returns_after_button",
            "expanded_false_after_button"]
        assert details["checks"][7] == {"name": "close_button_usable", "ok": True, "detail": "the <summary> of the <details>"}
        assert details["not_checked"] == {
            "focus_moves_inside": "the opener is the <summary> inside the panel, so focus is inside without moving",
            "background": "the opener is inside the panel (a <summary>); pass background to test the page behind it"}
        assert [c for c in details["checks"] if c["name"].startswith("expanded")] == [
            {"name": "expanded_true_when_open", "ok": True, "detail": "open=true"},
            {"name": "expanded_false_after_escape", "ok": True, "detail": "open=false"},
            {"name": "expanded_false_after_button", "ok": True, "detail": "open=false"}]
        (record,) = _records(page, "drawer.html", [dict(DETAILS, background="css:#bg")])  # a <details> drawer is not modal
        assert _failed(record) == {"background_not_clickable", "background_not_focusable"}
        assert list(record["not_checked"]) == ["focus_moves_inside"]
        (record,) = _records(page, "drawer.html", [dict(DETAILS, close="css:#menu-summary")])    # naming the summary works too
        _assert_pass(record)
        assert record["checks"][7] == {"name": "close_button_usable", "ok": True}
        for record in _records(page, "drawer-broken.html", [DRAWER, DETAILS], "none"):
            _assert_pass(record)
        (record,) = _records(page, "drawer-broken.html", [DRAWER], "expanded")
        assert _failed(record) == {"expanded_true_when_open"} and record["checks"][3]["detail"] == "aria-expanded=false"
        (record,) = _records(page, "drawer-broken.html", [DETAILS], "details-escape")
        assert _failed(record) == {"closes_by_escape"}
        (record,) = _records(page, "drawer-broken.html", [DETAILS], "details-return")
        assert _failed(record) == {"focus_returns_after_escape"}
        (record,) = _records(page, "drawer-broken.html", [DETAILS], "details-summary")
        assert _failed(record) == {"closes_by_button"}
        aria, details = _records(page, "drawer-broken.html", [DRAWER, DETAILS])
        assert _failed(aria) == {"expanded_true_when_open"} and _failed(details) == {"closes_by_escape", "closes_by_button"}
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_tabs_contract_aria_and_radio(browsers, browser_name, viewport):
    context, page = _page(browsers, browser_name, viewport)
    try:
        plan = [{"contract": "tabs"}, {"contract": "tabs", "tablist": "css:#aria-end"}, {"contract": "tabs", "tablist": "css:#radio-tabs"},
                {"contract": "tabs", "tablist": "css:#radio-tabs", "panels": ".ui-tab-panel"}]
        records = _records(page, "tabs.html", plan)
        for record in records:
            _assert_pass(record)
        assert [r["form"] for r in records] == ["aria", "aria", "radio", "radio"]
        assert [c["name"] for c in records[0]["checks"]] == [
            "tablist_present", "roles", "controls_exist", "one_selected", "panel_follows",
            "one_selected_after_ArrowRight", "selection_moves_after_ArrowRight", "panel_follows_after_ArrowRight",
            "one_selected_after_ArrowLeft", "selection_moves_after_ArrowLeft", "panel_follows_after_ArrowLeft"]
        assert records[1]["checks"][6] == {"name": "selection_moves_after_ArrowDown", "ok": True, "detail": "want 0, got [0]"}   # wraps
        assert records[2]["checks"][1]["detail"] == "3 radios named ui-tabs-demo; 3 panels"
        (record,) = _records(page, "tabs.html", [{"contract": "tabs", "tablist": "css:#radio-tabs", "panels": ".nope"}])
        assert _failed(record) == {"roles", "controls_exist", "panel_follows", "panel_follows_after_ArrowRight", "panel_follows_after_ArrowLeft"}
        assert record["checks"][2]["detail"] == "r0, r1, r2" and record["checks"][1]["detail"] == "3 radios named ui-tabs-demo; 0 panels"
        for record in _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"},
                                                          {"contract": "tabs", "tablist": "css:#radio-tabs"}], "none"):
            _assert_pass(record)
        cases = {"roles": {"roles"}, "two-selected": {"one_selected"}, "controls": {"roles", "controls_exist"},
                 "arrows": {"selection_moves_after_ArrowRight"},
                 "lose": {"one_selected_after_ArrowRight", "selection_moves_after_ArrowRight"}, "panel": {"panel_follows_after_ArrowRight"}}
        for flag, want in cases.items():
            (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"}], flag)
            assert record["status"] == "fail" and _failed(record) == want, (flag, record)
        (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"}], "two-selected")
        assert record["checks"][-1] == {"name": "one_selected", "ok": False, "detail": "selected [0, 1]"}
        (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"}], "lose")
        assert record["checks"][-1] == {"name": "selection_moves_after_ArrowRight", "ok": False, "detail": "want 1, got []"}   # stops there
        (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"}], "controls")
        assert record["checks"][2]["detail"] == "nowhere"
        (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#aria-tabs"}], "tablist")
        assert record["checks"][1] == {"name": "roles", "ok": False, "detail": "0 tabs; panels with role=tabpanel: 0"} and "form" in record
        for flag, want in {"radio-names": {"roles"}, "radio-panel": {"panel_follows_after_ArrowRight"}, "radio-label": {"roles"},
                           "radio-blank": {"roles"}}.items():
            (record,) = _records(page, "tabs-broken.html", [{"contract": "tabs", "tablist": "css:#radio-tabs"}], flag)
            assert record["status"] == "fail" and _failed(record) == want, (flag, record)
        (record,) = _records(page, "tabs.html", [{"contract": "tabs", "tablist": "css:#nope"}])
        assert record["checks"] == [{"name": "tablist_present", "ok": False, "detail": "no tablist"}]
    finally:
        context.close()


@pytest.mark.browser
@pytest.mark.parametrize("viewport", list(uc.VIEWPORTS))
@pytest.mark.parametrize("browser_name", ENGINES)
def test_gesture_alternatives(browsers, browser_name, viewport):
    """A swipe is sent only where btk can (Chromium with hasTouch); elsewhere the record is unsupported with btk's reason.
    The alternative is checked everywhere: missing, invisible, transparent, hover-only, or doing nothing is a failure."""
    context, page = _page(browsers, browser_name, viewport)
    swipes = browser_name == "chromium" and viewport == "390x844"
    try:
        (record,) = _records(page, "gesture.html", [SWIPE])
        assert [c["name"] for c in record["checks"]] == ["alternative_usable", "alternative_changes_state"] + (["same_result"] if swipes else [])
        if swipes:
            _assert_pass(record)
        else:
            assert record["status"] == "unsupported" and all(c["ok"] for c in record["checks"])
            assert record["unsupported"]["step"] == "swipe" and record["unsupported"]["reason"]
            assert uc.validate(json.loads(json.dumps(record))) == "unsupported"
        (record,) = _records(page, "gesture-broken.html", [SWIPE], "different")
        assert record["status"] == ("fail" if swipes else "unsupported") and _failed(record) == ({"same_result"} if swipes else set())
        details = {"missing": "is missing", "hover": "appears only on hover", "invisible": "is not shown",
                   "faded": "is transparent or ignores the pointer", "narrow": "is not shown", "flat": "is not shown"}
        for flag, detail in details.items():
            (record,) = _records(page, "gesture-broken.html", [SWIPE], flag)
            assert record["status"] == "fail" and record["checks"] == [
                {"name": "alternative_usable", "ok": False, "detail": f"role:button/%E5%89%8A%E9%99%A4#0 {detail}"}], (flag, record)
        page.goto((FIXTURES / "gesture.html").as_uri())
        page.locator("#row-c button").click()                                     # check() resets the page before each half
        record = uc.check(page, SWIPE, touch=viewport == "390x844")
        assert record["status"] == ("pass" if swipes else "unsupported") and not _failed(record)
        (record,) = _records(page, "gesture-broken.html", [SWIPE], "noop")
        assert _failed(record) == {"alternative_changes_state"} and "unsupported" not in record
        (record,) = _records(page, "gesture.html", [{"gesture": "swipe:css:.row"}])
        assert record["checks"] == [{"name": "alternative_usable", "ok": False, "detail": "the plan has no alternative for this gesture"}]
        (record,) = _records(page, "gesture.html", [dict(SWIPE, alternative="long-press:css:.row")])
        if swipes:
            assert _failed(record) == {"alternative_changes_state"}                   # a long press there does nothing
        else:
            assert _failed(record) == {"alternative_runs"} and record["checks"][-1]["detail"]
        (record,) = _records(page, "gesture.html", [dict(SWIPE, alternative="press:Delete", state=None)])
        assert _failed(record) == {"alternative_changes_state"} and record["plan"] == {"gesture": "swipe:css:.row", "alternative": "press:Delete"}
    finally:
        context.close()
