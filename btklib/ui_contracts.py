"""Functional UI pattern contracts for an existing Playwright Page (no motion is checked).

Library (the caller owns Playwright, the browser context and the Page; nothing is imported from it here):

    from ui_contracts import VIEWPORTS, context_options, check, run
    context = browser.new_context(**context_options("390x844", "webkit"))
    page = context.new_page(); page.goto(url)
    record = check(page, {"contract": "dialog", "opener": "css:#open"})
    records = run(page, [{"contract": "tabs"},
                         {"gesture": "swipe:css:.row", "alternative": "click:role:button[name=削除]"}])

Contracts (one `ui-contract/1` record each): dialog, drawer, disclosure, tabs, gesture.
Each is judged on the state right after each action. Nothing waits for, samples, or
compares transitions, so animations neither help nor hurt. A control that only
appears on hover fails. Run every contract once per entry of VIEWPORTS.
Locators use the btk grammar (id:, testid:, css:, role:ROLE/NAME#N) plus role:ROLE[name=NAME].
Gestures and alternatives are btk steps run by btk.perform_action; an engine where btk
cannot send the gesture gives status "unsupported" with btk's reason, never a skip.

CLI (offline, assert-late): check saved `ui-contract/1` records.

    python -S -m btklib.ui_contracts check records.json               # one record, a list, or JSON lines
    python -S -m btklib.ui_contracts check --viewports records.json   # also require 390x844 and 1440x900 per contract

Exit codes: 0 every record passed or is unsupported, 1 a record failed (or a viewport is
missing with --viewports), 2 input error (unreadable, not ui-contract/1, or status
inconsistent with its checks).
"""
from __future__ import annotations

import argparse, json, re, sys, urllib.parse
from pathlib import Path

SCHEMA = "ui-contract/1"
VIEWPORTS = {
    "390x844": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
    "1440x900": {"viewport": {"width": 1440, "height": 900}},
}
STATUSES = ("pass", "fail", "unsupported")
TIMEOUT_MS = 5000
_ROLE_NAME = re.compile(r"^role:([A-Za-z0-9_-]+)\[name=(.*)\]$")

# Shared page-side helpers. "Shown" is the functional state: connected, not inert, not aria-hidden, not display:none
# (which also covers the hidden attribute and a closed <dialog>), not visibility:hidden, with a box. Opacity and
# transforms are ignored, so a fade or a slide (motion) never changes the verdict; a panel slid off-screen but still
# rendered counts as closed only when the page marks it inert or aria-hidden.
_JS = """
const shown = (el) => {
  if (!el.isConnected) return false;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    if (n.inert || n.getAttribute('aria-hidden') === 'true' || getComputedStyle(n).display === 'none') return false;
  }
  const r = el.getBoundingClientRect();
  return getComputedStyle(el).visibility !== 'hidden' && r.width > 0 && r.height > 0;
};
const usable = (el) => {
  if (!shown(el)) return false;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    const s = getComputedStyle(n);
    if (Number(s.opacity) === 0 || s.pointerEvents === 'none') return false;
  }
  return true;
};
"""
_FIND_PANEL = "([o, p]) => {" + _JS + """
  if (p) return p;
  if (o.localName === 'summary' && o.parentElement && o.parentElement.localName === 'details') return o.parentElement;
  const id = o.getAttribute('aria-controls');
  if (id) return document.getElementById(id);
  const open = [...document.querySelectorAll('dialog, [role=dialog], [role=alertdialog]')].filter(shown);
  return open.length ? open[open.length - 1] : null;
}"""
# A <details> drawer opened by its <summary> keeps its state in the open attribute, so that stands in for aria-expanded.
_PANEL_STATE = "([d, o]) => {" + _JS + """
  const a = document.activeElement, details = d.localName === 'details' && o.parentElement === d;
  return {shown: details ? d.open : shown(d), details,
          role: d.matches('dialog[open], [role=dialog], [role=alertdialog]') || (details && d.open),
          focus_inside: !!a && d.contains(a), focus_on_opener: a === o, opener_inside: d.contains(o),
          expanded: details ? String(d.open) : o.getAttribute('aria-expanded')};
}"""
_BACKGROUND = """([d, b]) => {
  const r = b.getBoundingClientRect();
  const hit = b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2));
  const before = document.activeElement;
  if (before === b) b.blur();   // focus that never left the opener is the focus_moves_inside failure, not this one
  b.focus();
  const focused = b.contains(document.activeElement);
  if (d.contains(before)) before.focus();
  return {hit, focused};
}"""
_CLOSE = "([d, o]) => {" + _JS + """
  const named = [...d.querySelectorAll('button, [role=button]')].filter((b) => b !== o).find((b) =>
    /close|閉じる|^[×✕✖xX]$/i.test((b.getAttribute('aria-label') || b.textContent || b.getAttribute('title') || '').trim()));
  return named || null;
}"""
_USABLE = "(el) => {" + _JS + " return {shown: shown(el), usable: usable(el)}; }"
# Two forms of tabs: ARIA (tablist/tab/tabpanel, aria-controls) and radio tabs (radios sharing a name, each with a
# label, and the container's other element children as the panels in the same order; they work with no script).
_TABS = "(tl, panelSelector) => {" + _JS + """
  const a = document.activeElement;
  const radios = [...tl.querySelectorAll('input[type=radio]')];
  if (tl.getAttribute('role') !== 'tablist' && radios.length) {
    const panels = panelSelector ? [...tl.querySelectorAll(panelSelector)]
      : [...tl.children].filter((c) => !['input', 'label'].includes(c.localName) && !c.querySelector('input[type=radio]'));
    const names = new Set(radios.map((r) => r.name));
    const tabs = radios.map((r, i) => {
      const p = panels.length === radios.length ? panels[i] : null;
      return {selected: r.checked, controls: r.id || null, exists: !!p, labelled: r.labels.length > 0 && r.labels[0].textContent.trim() !== '',
              panel_role: !!p, panel_shown: !!p && shown(p), focused: a === r};
    });
    return {form: 'radio', role: names.size === 1 && tabs.every((t) => t.labelled) ? 'tablist' : null, vertical: false, tabs,
            detail: `${radios.length} radios named ${[...names].join(',')}; ${panels.length} panels`};
  }
  const tabs = [...tl.querySelectorAll('[role=tab]')].filter((t) => t.closest('[role=tablist]') === tl);
  const out = tabs.map((t) => {
    const id = t.getAttribute('aria-controls'), p = id ? document.getElementById(id) : null;
    return {selected: t.getAttribute('aria-selected') === 'true', controls: id, exists: !!p,
            panel_role: !!p && p.getAttribute('role') === 'tabpanel', panel_shown: !!p && shown(p),
            focused: a === t};
  });
  return {form: 'aria', role: tl.getAttribute('role'), vertical: tl.getAttribute('aria-orientation') === 'vertical', tabs: out,
          detail: `${tabs.length} tabs; panels with role=tabpanel: ${out.filter((t) => t.panel_role).length}`};
}"""
_STATE_TEXT = "(el) => (el.innerText || '').replace(/\\s+/g, ' ').trim()"


def _btk():
    """Load the canonical root module only when a browser operation needs it."""
    import btk
    return btk


def _address(locator: str) -> str:
    """role:ROLE[name=NAME] → btk's role:ROLE/NAME#0 (the first match, as css: is too)."""
    found = _ROLE_NAME.match(locator)
    if found:
        return f"role:{found.group(1)}/{urllib.parse.quote(found.group(2), safe='')}#0"
    return locator


def _first(locator: str) -> str:
    """A css: selector narrowed to its first match, as role addresses are by #0."""
    return locator + " >> nth=0" if locator.startswith("css:") and ">>" not in locator else locator


def _locate(page, locator: str, *, hidden: bool = False):
    """btk's locator; hidden=True also finds a role match that is hidden now (one that would appear on hover)."""
    address = _first(_address(locator))
    if hidden and address.startswith("role:"):
        role, name, nth = _btk()._split_role_address(address[5:])
        return page.get_by_role(role, name=name, exact=True, include_hidden=True).nth(nth)
    return _btk()._action_locator(page, address)[0]


def _step(text: str) -> dict:
    """A btk step such as swipe:css:.row or click:role:button[name=削除]."""
    action, sep, rest = text.partition(":")
    step = _btk().parse_step(f"{action}:{_address(rest)}" if sep else text)
    for key in ("locator", "to"):
        if step.get(key):
            step[key] = _first(step[key])
    return step


def context_options(name: str, browser_name: str) -> dict:
    """new_context kwargs for one VIEWPORTS entry. Firefox rejects is_mobile, so it keeps only the size and has_touch."""
    options = json.loads(json.dumps(VIEWPORTS[name]))
    if browser_name == "firefox":
        options.pop("is_mobile", None)
    return options


def status_of(checks: list, unsupported: dict | None) -> str:
    """fail if any check failed; otherwise unsupported when a step could not be sent; otherwise pass."""
    if any(not item["ok"] for item in checks):
        return "fail"
    return "unsupported" if unsupported else "pass"


class _Run:
    def __init__(self, page, entry: dict, browser: str | None, touch: bool | None, reset, timeout_ms: int):
        self.page, self.entry, self.timeout_ms = page, entry, timeout_ms
        self.browser = browser or page.context.browser.browser_type.name
        self.touch = bool(page.evaluate("navigator.maxTouchPoints > 0")) if touch is None else bool(touch)
        self.reset = reset or (lambda: page.reload(wait_until="load"))
        self.checks, self.unsupported, self.not_checked, self.form = [], None, {}, None

    def ok(self, name: str, passed, detail: str = "") -> bool:
        item = {"name": name, "ok": bool(passed)}
        if detail:
            item["detail"] = detail
        self.checks.append(item)
        return bool(passed)

    def usable(self, name: str, locator: str, near=None):
        """The control must be there and usable without hovering. Returns the locator, or None after a failed check."""
        self.page.mouse.move(0, 0)  # a pointer left over a row by an earlier click must not count as "shown without hover"
        found = _locate(self.page, locator, hidden=True)
        if found.count() == 0:
            self.ok(name, False, f"{locator} is missing")
            return None
        state = found.evaluate(_USABLE)
        if state["usable"]:
            self.ok(name, True)
            return found
        detail = f"{locator} is not shown" if not state["shown"] else f"{locator} is transparent or ignores the pointer"
        if near is not None and near.count():
            near.hover(timeout=self.timeout_ms)
            if found.evaluate(_USABLE)["usable"]:
                detail = f"{locator} appears only on hover"
        self.ok(name, False, detail)
        return None

    def record(self, contract: str) -> dict:
        viewport = self.page.viewport_size or {}
        parts = urllib.parse.urlsplit(self.page.url)
        result = {
            "schema": SCHEMA, "contract": contract,
            "name": self.entry.get("name") or self.entry.get("opener") or self.entry.get("tablist") or self.entry.get("gesture") or contract,
            "browser": self.browser,
            "viewport": {"width": viewport.get("width"), "height": viewport.get("height")},
            "touch": self.touch, "url": urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
            "plan": {key: value for key, value in self.entry.items() if isinstance(value, str)},
            "status": status_of(self.checks, self.unsupported), "checks": self.checks,
        }
        if self.unsupported:
            result["unsupported"] = self.unsupported
        if self.not_checked:
            result["not_checked"] = self.not_checked
        if self.form:
            result["form"] = self.form
        return result


def _modal(run: _Run, drawer: bool) -> None:
    page, entry = run.page, run.entry
    opener = run.usable("opener_usable", entry["opener"])
    if opener is None:
        return
    given = _locate(page, entry["panel"]).element_handle(timeout=run.timeout_ms) if entry.get("panel") else None
    background = _locate(page, entry["background"]) if entry.get("background") else None

    def state_of(panel) -> dict:
        return page.evaluate(_PANEL_STATE, [panel, opener.element_handle()])

    def open_panel():
        opener.click(timeout=run.timeout_ms)
        return page.evaluate_handle(_FIND_PANEL, [opener.element_handle(), given]).as_element()

    def closed(how: str, panel) -> bool:
        state = state_of(panel)
        if run.ok(f"closes_by_{how}", not state["shown"]):
            run.ok(f"focus_returns_after_{how}", state["focus_on_opener"])
            if drawer:
                run.ok(f"expanded_false_after_{how}", state["expanded"] == "false", f"{_expanded_name(state)}={state['expanded']}")
        return not state["shown"]

    panel = open_panel()
    state = state_of(panel) if panel else None
    if not run.ok("opens", state and state["shown"] and state["role"],
                  "no shown panel" if not state or not state["shown"] else ("" if state["role"] else "panel has no role=dialog and is not <dialog open>")):
        return
    details = state["details"]
    if details:
        run.not_checked["focus_moves_inside"] = "the opener is the <summary> inside the panel, so focus is inside without moving"
    else:
        run.ok("focus_moves_inside", state["focus_inside"])
    if drawer:
        run.ok("expanded_true_when_open", state["expanded"] == "true", f"{_expanded_name(state)}={state['expanded']}")
    if background is None and state["opener_inside"]:
        run.not_checked["background"] = "the opener is inside the panel (a <summary>); pass background to test the page behind it"
    else:
        reach = page.evaluate(_BACKGROUND, [panel, (background or opener).element_handle()])
        run.ok("background_not_clickable", not reach["hit"])
        run.ok("background_not_focusable", not reach["focused"])
    page.keyboard.press("Escape")
    if closed("escape", panel):
        panel = open_panel()
        if not run.ok("reopens", panel is not None and state_of(panel)["shown"]):
            return
    if entry.get("close"):
        close = run.usable("close_button_usable", entry["close"])
    elif details:                                    # a <details> is closed by its own <summary>
        usable = opener.evaluate(_USABLE)["usable"]
        close = opener if run.ok("close_button_usable", usable, "the <summary> of the <details>") else None
    else:
        handle = page.evaluate_handle(_CLOSE, [panel, opener.element_handle()]).as_element()
        usable = handle is not None and handle.evaluate(_USABLE)["usable"]
        close = handle if run.ok("close_button_usable", usable,
                                 "" if usable else ("no button named close/閉じる/× inside the panel" if handle is None
                                                    else "the close button is not usable without hover")) else None
    if close is None:
        return
    close.click(timeout=run.timeout_ms)
    closed("button", panel)


def _disclosure(run: _Run) -> None:
    """Verify native non-modal details/summary with real pointer and keyboard input."""
    page, entry = run.page, run.entry
    opener = run.usable("opener_usable", entry["opener"])
    if opener is None:
        return
    panel = _locate(page, entry["panel"], hidden=True)
    if not run.ok("panel_present", panel.count() == 1):
        return
    # The first summary child is the native activation target. The explicitly
    # declared content must belong to the same details, outside the summary.
    state_js = """([o, p]) => {
      const d = o.parentElement;
      const native = o.localName === 'summary' && d?.localName === 'details' &&
        Array.from(d.children).find(n => n.localName === 'summary') === o &&
        d.contains(p) && p !== d && !o.contains(p);
      return {native, open: native && d.open};
    }"""

    def state():
        return page.evaluate(state_js, [opener.element_handle(timeout=run.timeout_ms),
                                       panel.element_handle(timeout=run.timeout_ms)])

    def expect(name, opened):
        observed = state()
        # Playwright's native visibility assertion is used for the content;
        # no simulated state changes or injected UI code.
        return run.ok(name, observed["native"] and observed["open"] is opened
                      and panel.is_visible() is opened)

    if not run.ok("native_disclosure", state()["native"]):
        return
    if not expect("initially_closed", False):
        return
    opener.click(timeout=run.timeout_ms)
    if not expect("opens_by_pointer", True):
        return
    opener.click(timeout=run.timeout_ms)
    if not expect("closes_by_pointer", False):
        return
    opener.press("Enter", timeout=run.timeout_ms)
    if not expect("opens_by_enter", True):
        return
    opener.press("Space", timeout=run.timeout_ms)
    expect("closes_by_space", False)


def _expanded_name(state: dict) -> str:
    return "open" if state["details"] else "aria-expanded"


def _tabs(run: _Run) -> None:
    page = run.page
    tablist = _locate(page, run.entry.get("tablist") or "css:[role=tablist]")
    if not run.ok("tablist_present", tablist.count() > 0, "" if tablist.count() else "no tablist"):
        return
    panels = run.entry.get("panels")

    def judge(label: str, want: int | None):
        info = tablist.evaluate(_TABS, panels)
        tabs = info["tabs"]
        selected = [i for i, tab in enumerate(tabs) if tab["selected"]]
        if want is None:
            run.form = info["form"]
            run.ok("roles", info["role"] == "tablist" and len(tabs) >= 2 and all(t["panel_role"] for t in tabs), info["detail"])
            run.ok("controls_exist", all(t["exists"] for t in tabs), ", ".join(str(t["controls"]) for t in tabs if not t["exists"]))
        run.ok(f"one_selected{label}", len(selected) == 1, f"selected {selected}")
        index = selected[0] if len(selected) == 1 else None
        if want is not None:
            run.ok(f"selection_moves{label}", index == want and tabs[want]["focused"], f"want {want}, got {selected}")
        if index is not None:
            others = [t["panel_shown"] for i, t in enumerate(tabs) if i != index]
            run.ok(f"panel_follows{label}", tabs[index]["panel_shown"] and not any(others))
        return info, index

    info, index = judge("", None)
    if index is None:
        return
    count = len(info["tabs"])
    forward, back = ("ArrowDown", "ArrowUp") if info["vertical"] else ("ArrowRight", "ArrowLeft")
    tablist.locator("[role=tab], input[type=radio]").nth(index).focus(timeout=run.timeout_ms)
    page.keyboard.press(forward)
    _info, moved = judge(f"_after_{forward}", (index + 1) % count)
    if moved is None:
        return
    page.keyboard.press(back)
    judge(f"_after_{back}", index)


def _gesture(run: _Run) -> None:
    page, entry, btk = run.page, run.entry, _btk()
    gesture = _step(entry["gesture"])
    if not entry.get("alternative"):
        run.ok("alternative_usable", False, "the plan has no alternative for this gesture")
        return
    alternative = _step(entry["alternative"])
    state = entry.get("state") or "css:body"

    def snapshot():
        return _locate(page, state).evaluate(_STATE_TEXT)

    def perform(step):
        return btk.perform_action(page, step, timeout_ms=run.timeout_ms, has_touch=run.touch, browser_name=run.browser)

    run.reset()
    before = snapshot()
    if alternative.get("locator") and run.usable("alternative_usable", alternative["locator"], near=_locate(page, gesture["locator"])) is None:
        return
    outcome = perform(alternative)
    if outcome["status"] == "unsupported":
        run.ok("alternative_runs", False, outcome.get("reason") or "")
        return
    by_alternative = snapshot()
    if not run.ok("alternative_changes_state", by_alternative != before):
        return
    run.reset()
    outcome = perform(gesture)
    if outcome["status"] == "unsupported":
        run.unsupported = {"step": gesture["action"], "reason": outcome.get("reason") or ""}
        return
    run.ok("same_result", snapshot() == by_alternative)


CONTRACTS = {
    "dialog": lambda run: _modal(run, drawer=False),
    "drawer": lambda run: _modal(run, drawer=True),
    "disclosure": _disclosure,
    "tabs": _tabs,
    "gesture": _gesture,
}


def check(page, entry: dict, *, browser: str | None = None, touch: bool | None = None, reset=None,
          timeout_ms: int = TIMEOUT_MS) -> dict:
    """One plan entry → one ui-contract/1 record. An exception from the page is a failed "error" check."""
    contract = entry.get("contract") or ("gesture" if "gesture" in entry else "")
    if contract not in CONTRACTS:
        raise ValueError(f"unknown contract {contract!r}; use one of {', '.join(CONTRACTS)}")
    run = _Run(page, entry, browser, touch, reset, timeout_ms)
    try:
        CONTRACTS[contract](run)
    except Exception as exc:
        run.ok("error", False, f"{type(exc).__name__}: {exc}".splitlines()[0][:300])
    return run.record(contract)


def run(page, plan: list, *, reset=None, **options) -> list:
    """Every entry from a fresh page (reset, default page.reload) so one contract never sees another's state."""
    records = []
    for entry in plan:
        (reset or (lambda: page.reload(wait_until="load")))()
        records.append(check(page, entry, reset=reset, **options))
    return records


# ─── CLI ─────────────────────────────────────────────────────────────────────────────────────────────

class InputError(ValueError):
    pass


def load(path: str) -> list:
    try:
        text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{path}: {exc.strerror or exc}") from exc
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        pass
    try:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: not JSON or JSON lines ({exc.msg} at line {exc.lineno})") from exc


def validate(record) -> str:
    """The record's status, after checking its shape and that the status follows from its checks."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise InputError(f"not a {SCHEMA} record")
    if record.get("contract") not in CONTRACTS:
        raise InputError(f"unknown contract {record.get('contract')!r}")
    checks, status = record.get("checks"), record.get("status")
    if status not in STATUSES:
        raise InputError(f"status must be one of {', '.join(STATUSES)}")
    if not isinstance(checks, list) or not all(isinstance(c, dict) and isinstance(c.get("name"), str) and type(c.get("ok")) is bool for c in checks):
        raise InputError("checks must be a list of {name, ok}")
    viewport = record.get("viewport")
    if not isinstance(viewport, dict) or not all(type(viewport.get(k)) is int for k in ("width", "height")):
        raise InputError("viewport must have integer width and height")
    unsupported = record.get("unsupported")
    if unsupported is not None and not (isinstance(unsupported, dict) and isinstance(unsupported.get("reason"), str) and unsupported["reason"]):
        raise InputError("unsupported must give a reason")
    not_checked = record.get("not_checked")
    if not_checked is not None and not (isinstance(not_checked, dict) and not_checked and all(
            isinstance(k, str) and k and isinstance(v, str) and v for k, v in not_checked.items())):
        raise InputError("not_checked must map each unchecked part to a non-empty reason")
    if not checks and not unsupported:
        raise InputError("a record without checks must be unsupported")
    if status_of(checks, unsupported) != status:
        raise InputError(f"status {status} does not follow from its checks")
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ui_contracts.py", description="Check saved ui-contract/1 records.")
    sub = parser.add_subparsers(dest="command", required=True)
    checker = sub.add_parser("check", help="exit 0 pass/unsupported, 1 a failed record, 2 input error")
    checker.add_argument("files", nargs="+")
    checker.add_argument("--viewports", action="store_true", help="require 390x844 and 1440x900 for every contract, name and browser")
    args = parser.parse_args(argv)
    failed, seen = 0, {}
    for path in args.files:
        try:
            records = load(path)
            if not records:
                raise InputError(f"{path}: no records")
            for index, record in enumerate(records):
                try:
                    status = validate(record)
                except InputError as exc:
                    raise InputError(f"{path}[{index}]: {exc}") from exc
                size = f"{record['viewport']['width']}x{record['viewport']['height']}"
                seen.setdefault((record["contract"], record.get("name", ""), record.get("browser", "")), set()).add(size)
                notes = [", ".join(c["name"] for c in record["checks"] if not c["ok"])]
                if status == "unsupported":
                    notes.append(record["unsupported"]["reason"][:120])
                if record.get("not_checked"):
                    notes.append("not checked: " + ", ".join(sorted(record["not_checked"])))
                notes = [n for n in notes if n]
                note = f" ({'; '.join(notes)})" if notes else ""
                print(f"{status} {record['contract']} {record.get('name', '')} {record.get('browser', '')} {size}{note}")
                failed += status == "fail"
        except InputError as exc:
            print(f"ui_contracts: {exc}", file=sys.stderr)
            return 2
    if args.viewports:
        for (contract, name, browser), sizes in sorted(seen.items()):
            missing = sorted(set(VIEWPORTS) - sizes)
            if missing:
                print(f"missing {contract} {name} {browser} {' '.join(missing)}")
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
