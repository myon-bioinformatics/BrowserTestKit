"""Functional UI pattern contracts for an existing Playwright Page (no motion is checked).

Library (the caller owns Playwright, the browser context and the Page; nothing is imported from it here):

    from ui_contracts import VIEWPORTS, context_options, check, run
    context = browser.new_context(**context_options("390x844", "webkit"))
    page = context.new_page(); page.goto(url)
    record = check(page, {"contract": "dialog", "opener": "css:#open"})
    records = run(page, [{"contract": "tabs"},
                         {"gesture": "swipe:css:.row", "alternative": "click:role:button[name=削除]"}])

For a layout-only switch, capture and compare the same native control nodes (not their
DOM order). The snapshot is browser-side and the result names differences without
recording input values. Keep actual save/model checks separate:

    before = capture_native_controls(page.locator("#workshop"), exclude=".design-picker",
                                     attributes=("data-act", "data-param"))
    try:
        page.locator(".design-picker select").select_option("compact")
        assert compare_native_controls(before)["ok"]
    finally:
        before.dispose()

Contracts (one `ui-contract/1` record each): dialog, drawer, disclosure, tabs, gesture.
Each is judged on the state right after each action. Nothing waits for, samples, or
compares transitions, so animations neither help nor hurt. A control that only
appears on hover fails. Run every contract once per entry of VIEWPORTS.
Locators use the btk grammar (id:, testid:, css:, role:ROLE/NAME#N) plus role:ROLE[name=NAME].
Gestures and alternatives are btk steps run by btk.perform_action; an engine where btk
cannot send the gesture gives status "unsupported" with btk's reason, never a skip.

Post-render quality contracts, contrast and tap_target. They need no opener: they read any rendered page, or
any fragment of it (`scope`, default css:body), as it stands, and are meant to run at NARROW_VIEWPORTS too.

    check(page, {"contract": "contrast", "scope": "css:#sample"})   # WCAG contrast of every visible text, 4.5:1 / 3:1 large
    check(page, {"contract": "tap_target", "min": 44})              # interactive elements at least 44px in both directions
    check(page, {"contract": "signs", "area": "header"})            # a control's face agrees with its accessible name (TaxOntOy's emoji signs)

contrast: the effective background of each text element is composited from its ancestors' computed colours
(group opacity included) on a white canvas; the text colour's alpha and opacity are applied the same way. Large text
(18pt = 24px, or 14pt = 18.67px and bold) needs `large` (default 3), the rest `normal` (default 4.5). Text on an image or gradient, under
filters or blends, over a painted sibling or media, in a frame, a shadow root or a colour that is not sRGB cannot be known from
styles: it is listed under `not_checked` with the count and an example, never counted as passing. `exclude` is a CSS selector.
Text of an inactive control (disabled, aria-disabled, in a disabled fieldset, or the label of one) is exempt and counted. Text styles
do not show (a shown placeholder, ::before / ::after content, a customised ::marker, ::first-letter / ::first-line colours, SVG
text, a file input) is also listed under `not_checked`. text-shadow and text-stroke are ignored: colour alone is judged.
Both quality contracts fail their observation check when no applicable element can be judged, including after exclusions.
tap_target: `min` (default 40) CSS px in width and height, from the element or from a label that activates it (a 0x0 box
fails), for `selector` (default TAP_SELECTOR). Inline links inside running text are exempt, as in WCAG 2.5.8. Focusable
but not perceivable (opacity 0, no pointer events, aria-hidden, clipped, off the page) fails `tap_target_visible`; a
target that crosses the right edge of the viewport fails `tap_target_reachable` (the 320px overflow). A hidden input (custom
checkbox or radio) passes when a visible label operates it, unless it is aria-hidden. An element that is not
rendered, disabled (also aria-disabled, or in a disabled fieldset) or inert is not a target: it is only counted, by reason, in the detail.

CLI (offline, assert-late): check saved `ui-contract/1` records.

    python -S -m btklib.ui_contracts check records.json               # one record, a list, or JSON lines
    python -S -m btklib.ui_contracts check --viewports records.json   # also require 390x844 and 1440x900 per contract
                                                                      # (and 320x568 for contrast and tap_target)

CLI (imports Playwright, here only): run the quality contracts on a page, a file or a fragment of one.

    python -m btklib.ui_contracts run page.html                       # 320x568, 390x844 and 1440x900 in Chromium
    python -m btklib.ui_contracts run URL --scope css:#sample --min 44 --size 320x568 --browser webkit --out records.json

Exit codes: 0 every record passed or is unsupported, 1 a record failed (or a viewport is
missing with --viewports), 2 input error (unreadable, not ui-contract/1, or status
inconsistent with its checks; for run also: no such page, no Playwright, the page did not load).
"""
from __future__ import annotations

import argparse, json, math, re, sys, urllib.parse
from pathlib import Path

SCHEMA = "ui-contract/1"
VIEWPORTS = {
    "390x844": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
    "1440x900": {"viewport": {"width": 1440, "height": 900}},
}
# 320 CSS px is the narrowest width WCAG 1.4.10 (reflow) asks a page to work at. Contracts in QUALITY are also run there.
NARROW_VIEWPORTS = {"320x568": {"viewport": {"width": 320, "height": 568}, "is_mobile": True, "has_touch": True}}
ALL_VIEWPORTS = {**NARROW_VIEWPORTS, **VIEWPORTS}
QUALITY = ("contrast", "tap_target")
STATUSES = ("pass", "fail", "unsupported")
TIMEOUT_MS = 5000
_ROLE_NAME = re.compile(r"^role:([A-Za-z0-9_-]+)\[name=(.*)\]$")

# Shared page-side helpers. "Shown" is the functional state: connected, not inert, not aria-hidden, not display:none
# (which also covers the hidden attribute and a closed <dialog>), not inside the hidden content of a closed <details>,
# not visibility:hidden, with a box. Opacity and
# transforms are ignored, so a fade or a slide (motion) never changes the verdict; a panel slid off-screen but still
# rendered counts as closed only when the page marks it inert or aria-hidden.
_JS = """
const shown = (el) => {
  if (!el.isConnected) return false;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    if (n.inert || n.getAttribute('aria-hidden') === 'true' || getComputedStyle(n).display === 'none') return false;
    // Closed details skip layout/paint of their content, but the browser can
    // still report stale or newly forced geometry from that hidden subtree.
    // Only the first direct summary (and its descendants) remains available.
    const parent = n.parentElement;
    if (parent?.localName === 'details' && !parent.open &&
        n !== Array.from(parent.children).find(child => child.localName === 'summary')) return false;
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

# Keep the snapshot in a browser-side closure, not a receipt containing customer field values.
_NATIVE_CONTROLS = "button, input, select, textarea, a[href], summary"
_CONTROL_ATTRIBUTES = (
    "id", "name", "type", "role", "aria-label", "aria-controls", "aria-expanded", "aria-pressed",
    "href", "download", "accept", "min", "max", "step", "pattern", "minlength", "maxlength",
    "form", "formaction", "formmethod", "formtarget", "tabindex", "data-testid",
)
_CAPTURE_CONTROLS = "(root, {selector, exclude, attributes}) => {" + _JS + """
  const nodes = () => (root.isConnected ? [...(root.matches(selector) ? [root] : []),
      ...root.querySelectorAll(selector)] : []).filter(el => !exclude || !el.closest(exclude));
  const state = el => ({
      shown: shown(el), usable: usable(el),
      enabled: !el.matches(':disabled') && !el.closest('[aria-disabled="true"]'),
      required: !!el.required, readonly: !!el.readOnly, multiple: !!el.multiple,
      checked: !!el.checked, indeterminate: !!el.indeterminate,
      value: 'value' in el ? el.value : null,
      options: el.options ? [...el.options].map(o => [o.value, o.selected, o.matches(':disabled')]) : null,
      files: el.files ? [...el.files].map(f => [f.name, f.type, f.size, f.lastModified]) : null,
      open: el.localName === 'summary' ? !!el.parentElement?.open : null,
      ...Object.fromEntries(attributes.map(name => ['attr:' + name, el.getAttribute(name)]))
  });
  const before = new Map(nodes().map(el => [el, {state: state(el), form: el.form}]));
  if (!before.size) throw new Error('no scoped native controls');
  return () => {
      const after = new Set(nodes()), changes = [];
      let index = 0, added = 0;
      for (const [el, saved] of before) {
          let fields;
          if (!after.has(el)) fields = ['missing'];
          else {
              const current = state(el);
              fields = Object.keys(saved.state).filter(k => JSON.stringify(saved.state[k]) !== JSON.stringify(current[k]));
              if (saved.form !== el.form) fields.push('form_owner');
          }
          if (fields.length) changes.push({index, fields});
          index++;
      }
      for (const el of after) if (!before.has(el)) added++;
      return {ok: root.isConnected && !added && !changes.length, before: before.size,
              after: after.size, added, changes};
  };
}"""


def capture_native_controls(scope, *, exclude=None, attributes=()):
    """Capture one rendered scope using its Playwright Locator (also works inside a frame).

    Exclude a design chooser or a region whose operation legitimately changes with mode;
    supply application operation attribute names in addition to the native defaults.
    Hidden/disabled controls are inventoried too. Keep the returned JSHandle only for the
    same page and dispose it after comparisons. Raw input values never leave the page.
    """
    if scope.count() != 1:
        raise ValueError("native control scope must match exactly one element")
    if exclude is not None and (not isinstance(exclude, str) or not exclude.strip()):
        raise ValueError("native control exclusion must be a nonempty CSS selector")
    if not isinstance(attributes, (list, tuple)) or any(
        not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z_:][a-zA-Z0-9_.:-]*", name) for name in attributes
    ):
        raise ValueError("native control attributes must be attribute names")
    return scope.evaluate_handle(_CAPTURE_CONTROLS, {
        "selector": _NATIVE_CONTROLS, "exclude": exclude,
        "attributes": list(dict.fromkeys((*_CONTROL_ATTRIBUTES, *attributes))),
    })


def compare_native_controls(snapshot):
    """Return identity/state differences, with only field names and indices, not input values.

    DOM order and coordinates may change. Same node references, effective availability,
    native operation attributes, values, option and form state must be retained.
    This does not replace hit testing or application-specific save/model checks.
    """
    return snapshot.evaluate("compare => compare()")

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
    """new_context kwargs for one VIEWPORTS or NARROW_VIEWPORTS entry. Firefox rejects is_mobile, so it keeps only the size and has_touch."""
    options = json.loads(json.dumps(ALL_VIEWPORTS[name]))
    if browser_name == "firefox":
        options.pop("is_mobile", None)
    return options


def required_viewports(contract: str) -> list:
    """The sizes `check --viewports` requires for a contract: VIEWPORTS, and also 320x568 for the quality contracts."""
    return [*(NARROW_VIEWPORTS if contract in QUALITY else ()), *VIEWPORTS]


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
        self.plan = {key: value for key, value in entry.items() if isinstance(value, str)}
        self.counts = None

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
            "name": self.entry.get("name") or self.entry.get("opener") or self.entry.get("tablist") or self.entry.get("gesture") or self.entry.get("scope") or contract,
            "browser": self.browser,
            "viewport": {"width": viewport.get("width"), "height": viewport.get("height")},
            "touch": self.touch, "url": urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
            "plan": self.plan,
            "status": status_of(self.checks, self.unsupported), "checks": self.checks,
        }
        if self.unsupported:
            result["unsupported"] = self.unsupported
        if self.not_checked:
            result["not_checked"] = self.not_checked
        if self.form:
            result["form"] = self.form
        if self.counts is not None:
            result["counts"] = self.counts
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


# ─── post-render quality: contrast and tap_target ────────────────────────────────────────────────────

NORMAL_RATIO, LARGE_RATIO = 4.5, 3.0                  # WCAG 1.4.3 (AA)
LARGE_PX, LARGE_BOLD_PX, BOLD_WEIGHT = 18 * 96 / 72, 14 * 96 / 72, 700  # 18pt, and 14pt bold, in CSS px (96 px per inch, 72 pt per inch)
FONT_SIZE_ROUNDING_PX = 0.001  # engines print a computed font-size with 4 to 6 decimals (14pt is 18.6667px or 18.666666px)
TAP_MIN_PX, SIZE_TOLERANCE_PX = 40, 0.5               # WCAG 2.5.8 asks 24px, 2.5.5 asks 44px; half a pixel is layout rounding
LISTED = 5                                            # offenders named in a check's detail
TAP_SELECTOR = ", ".join([
    "a[href]", "area[href]", "button", "input:not([type=hidden])", "select", "textarea", "summary",
    "[contenteditable=''], [contenteditable=true]",
    *(f"[role={role}]" for role in ("button", "link", "checkbox", "radio", "switch", "tab", "menuitem", "menuitemcheckbox",
                                   "menuitemradio", "option", "slider", "spinbutton", "combobox", "textbox"))])

# Page-side evidence only: every verdict is made in Python from it (judge_contrast, judge_tap_targets), so the rules
# are tested without a browser. A style property an engine does not know reads as undefined, never 'none': the text is then
# listed under not_checked (compositing) or hit-tested, and never passed. `describe` names an element for the detail, `unseen` counts what the walk cannot enter.
_QJS = """
const describe = (el) => {
  const parts = [];
  for (let n = el; n && n.nodeType === 1 && parts.length < 3; n = n.parentElement) {
    parts.unshift(n.localName + (n.id ? '#' + n.id : n.classList.length ? '.' + n.classList[0] : ''));
    if (n.id) break;
  }
  return parts.join(' > ');
};
// A control the user cannot operate: disabled (alone, or through a disabled fieldset, except in its first legend) or aria-disabled.
const inactive = (el) => {
  if (el.matches(':disabled') || el.closest('[aria-disabled="true"]')) return true;
  for (let f = el.closest('fieldset:disabled'); f; f = f.parentElement && f.parentElement.closest('fieldset:disabled')) {
    const legend = [...f.children].find((c) => c.localName === 'legend');
    if (!legend || !legend.contains(el)) return true;
  }
  return false;
};
// The selected scope itself can be an unentered shadow host or frame.
const unseen = (root) => ({shadow: Number(Boolean(root.shadowRoot)) + [...root.querySelectorAll('*')].filter((e) => e.shadowRoot).length,
                           frames: Number(root.matches('iframe, frame')) + root.querySelectorAll('iframe, frame').length});
"""
_CONTRAST = "async (root, opts) => {" + _QJS + """
  await document.fonts.ready;
  const cache = new Map();
  const style = (n) => cache.get(n) || cache.set(n, getComputedStyle(n)).get(n);
  const FORM = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]):not([type=color]):not([type=image]), textarea, select';
  const ownText = (el) => [...el.childNodes].filter((c) => c.nodeType === 3).map((c) => c.nodeValue).join('').replace(/\\s+/g, ' ').trim();
  const faceText = (el) => !el.matches(FORM) ? '' : el.matches('select') ? (el.selectedOptions[0] ? el.selectedOptions[0].text : '') : el.value;
  const MEDIA = new Set(['img', 'video', 'canvas', 'svg', 'iframe', 'object', 'embed']);
  const clear = /^(?:transparent|rgba\\(\\s*\\d+,\\s*\\d+,\\s*\\d+,\\s*0\\s*\\))$/;
  const painted = (e) => MEDIA.has(e.localName) || style(e).backgroundImage !== 'none' || !clear.test(style(e).backgroundColor);
  const opaque = (t) => /^rgb\\(/.test(t.backgroundColor) && t.backgroundImage === 'none';
  const scheme = style(document.documentElement).colorScheme || '';
  const darkCanvas = /\\bdark\\b/.test(scheme) && (!/\\blight\\b/.test(scheme) || matchMedia('(prefers-color-scheme: dark)').matches);
  // What is painted as text but that styles and text nodes do not tell: listed as not_checked, never judged.
  const unevaluated = (el, s, text) => {
    const found = [];
    if (el.matches(':placeholder-shown') && (el.getAttribute('placeholder') || '').trim()) found.push(['placeholder', el.getAttribute('placeholder')]);
    if (el.matches('input[type=file]')) found.push(['file_input', 'file input']);
    for (const pseudo of ['::before', '::after']) {
      const c = getComputedStyle(el, pseudo).content;
      if (!['none', '""', "''", '-moz-alt-content'].includes(c) && !/^url\\(/.test(c)) found.push(['generated_content', pseudo + ' ' + c]);
    }
    if (/\\blist-item\\b/.test(s.display)) {
      const m = getComputedStyle(el, '::marker'), blank = (v) => /^(['"])\\s*\\1$/.test(v);
      // ::marker content, when given, replaces list-style-type and list-style-image; none and an empty or blank string paint nothing
      let marker = '';
      if (!['none', 'normal'].includes(m.content)) marker = /^url\\(/.test(m.content) || blank(m.content) ? '' : m.content;
      else if (m.content === 'normal' && s.listStyleImage === 'none' && s.listStyleType !== 'none' && !blank(s.listStyleType)) marker = s.listStyleType;
      if (marker && (m.color !== s.color || !text)) found.push(['marker', marker]);    // with no text of its own, nothing else of the item is judged
    }
    if (text) for (const [pseudo, reason] of [['::first-letter', 'first_letter'], ['::first-line', 'first_line']]) {
      const c = getComputedStyle(el, pseudo);
      if (c.color !== s.color || c.webkitTextFillColor !== s.webkitTextFillColor) found.push([reason, text]);
    }
    return found;
  };
  const x0 = scrollX, y0 = scrollY, items = [];
  for (const el of [root, ...root.querySelectorAll('*')]) {
    if (opts.exclude && el.closest(opts.exclude)) continue;
    const s = style(el);
    let text = ownText(el) || faceText(el).trim();
    const extra = unevaluated(el, s, text);
    if (text && el instanceof SVGElement) { extra.push(['svg_text', text]); text = ''; }    // painted with fill, not color
    if (!text && !extra.length) continue;
    if (s.visibility !== 'visible' || !el.checkVisibility()) continue;
    let r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1 || r.right + scrollX <= 0 || r.bottom + scrollY <= 0) continue;   // not painted, or visually hidden
    const label = el.closest('label');
    if (inactive(el) || (label && label.control && inactive(label.control))) {    // WCAG 1.4.3: inactive components are exempt
      items.push({path: describe(el), skip: true});
      continue;
    }
    const chain = [];
    let compositing = false, cover = null, lifted = false;
    for (let n = el; n; n = n.parentElement) {
      const t = style(n);
      chain.unshift({bg: t.backgroundColor, image: t.backgroundImage !== 'none', opacity: Number(t.opacity)});
      compositing = compositing || t.filter !== 'none' || t.backdropFilter !== 'none' || t.mixBlendMode !== 'normal';
      if (cover) continue;
      if (opaque(t)) cover = n;
      else lifted = lifted || t.position !== 'static' || t.transform !== 'none' || t.translate !== 'none';
    }
    if (chain.some((c) => c.opacity === 0)) continue;
    for (const [reason, what] of extra) items.push({path: describe(el), text: what.slice(0, 40), unevaluated: reason});
    if (!text) continue;
    let backdrop = null;
    if (lifted) {    // text that can sit over something else: look at what is really painted under its middle
      let cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (cx < 0 || cy < 0 || cx >= innerWidth || cy >= innerHeight) {
        el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
        r = el.getBoundingClientRect(); cx = r.left + r.width / 2; cy = r.top + r.height / 2;
      }
      const stack = document.elementsFromPoint(cx, cy), related = (e) => e === el || e.contains(el) || el.contains(e);
      const at = stack.findIndex(related);
      if (at < 0) backdrop = 'unknown';
      else for (const e of stack.slice(at + 1)) {
        if (e === cover) break;
        if (!related(e) && painted(e)) { backdrop = MEDIA.has(e.localName) ? 'media' : 'painted'; break; }
      }
    }
    items.push({path: describe(el), text: text.slice(0, 40), color: s.webkitTextFillColor || s.color, size: parseFloat(s.fontSize),
                weight: Number(s.fontWeight), chain, compositing, backdrop, dark_canvas: darkCanvas});
  }
  window.scrollTo({left: x0, top: y0, behavior: 'instant'});
  return {items, ...unseen(root)};
}"""
_TAP = "async (root, opts) => {" + _QJS + """
  await document.fonts.ready;
  const cache = new Map();
  const style = (n) => cache.get(n) || cache.set(n, getComputedStyle(n)).get(n);
  const width = document.documentElement.clientWidth, round = (v) => Math.round(v * 100) / 100;
  const found = new Set(root.matches(opts.selector) ? [root] : []);
  root.querySelectorAll(opts.selector).forEach((e) => found.add(e));
  // Why an element cannot be perceived or operated where it is (page coordinates, so a scrolled page reads the same), and how far it crosses the right edge.
  const seen = (el) => {
    const s = style(el), r = el.getBoundingClientRect(), page = {left: r.left + scrollX, right: r.right + scrollX, bottom: r.bottom + scrollY};
    let invisible = false, clipped = false, scroller = false;
    for (let n = el; n; n = n.parentElement) invisible = invisible || Number(style(n).opacity) === 0;
    for (let n = el.parentElement; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
      const t = style(n), x = t.overflowX, y = t.overflowY, a = n.getBoundingClientRect();
      if (x === 'visible' && y === 'visible') continue;
      scroller = true;
      if ([x, y].some((v) => v === 'hidden' || v === 'clip') && (r.left >= a.right || r.right <= a.left || r.top >= a.bottom || r.bottom <= a.top)) clipped = true;
    }
    const hidden = [];
    if (invisible) hidden.push('opacity');
    if (s.pointerEvents === 'none') hidden.push('pointer_events');
    if (el.closest('[aria-hidden="true"]')) hidden.push('aria_hidden');
    if (clipped || (s.clip !== 'auto' && ['absolute', 'fixed'].includes(s.position)) || /^inset\\((?:50|100)%/.test(s.clipPath)) hidden.push('clipped');
    if (!scroller && (page.right <= 0 || page.bottom <= 0 || page.left >= width)) hidden.push('offscreen');
    return {hidden, overflow: !scroller && page.left < width && page.right > width + 1 ? round(page.right - width) : null};
  };
  const items = [];
  for (const el of found) {
    if (opts.exclude && el.closest(opts.exclude)) continue;
    const item = {path: describe(el), name: (el.getAttribute('aria-label') || [...(el.labels || [])].map((l) => l.textContent).join(' ') || el.textContent || el.value || el.title || '').replace(/\\s+/g, ' ').trim().slice(0, 30),
                  boxes: [], inline: false, skip: null, hidden: [], overflow: null};
    items.push(item);
    if (!el.checkVisibility({visibilityProperty: true})) { item.skip = 'not_rendered'; continue; }
    if (inactive(el)) { item.skip = 'disabled'; continue; }
    if (el.closest('[inert]')) { item.skip = 'inert'; continue; }
    const labels = [...(el.labels || [])].filter((l) => l.checkVisibility());
    item.boxes = [el, ...labels].map((e) => { const b = e.getBoundingClientRect(); return [round(b.width), round(b.height)]; });
    item.inline = style(el).display === 'inline' && !!el.parentElement &&
      [...el.parentElement.childNodes].some((c) => c.nodeType === 3 && c.nodeValue.trim() !== '');
    const own = seen(el);
    item.hidden = own.hidden;
    item.overflow = own.overflow;
    if (own.hidden.some((h) => h !== 'aria_hidden')) {    // a hidden input is operated through its visible label (custom checkbox, radio)
      const via = labels.filter((l) => l.getBoundingClientRect().width > 1 && l.getBoundingClientRect().height > 1).map(seen).find((v) => !v.hidden.length);
      if (via) { item.hidden = own.hidden.filter((h) => h === 'aria_hidden'); item.overflow = via.overflow; }
    }
  }
  return {items, width, ...unseen(root)};
}"""

INPUT_SELECTOR = "input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image]), textarea, select"
_INPUT_READINESS = "async (root, opts) => {" + _QJS + r"""
  const found = new Set(root.matches(opts.selector) ? [root] : []);
  root.querySelectorAll(opts.selector).forEach((e) => found.add(e));
  const textTypes = new Set(['', 'text', 'search', 'email', 'url', 'tel', 'password']);
  const items = [];
  for (const el of found) {
    if (opts.exclude && el.closest(opts.exclude)) continue;
    const tag = el.tagName.toLowerCase(), type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
    const item = {path: describe(el), tag, type, skip: null, has_label: false, has_placeholder: false, has_default: false, needs_hint: false};
    items.push(item);
    if (!el.checkVisibility({visibilityProperty: true})) { item.skip = 'not_rendered'; continue; }
    if (el.closest('[inert]')) { item.skip = 'inert'; continue; }
    const textOutsideField = (label) => {
      const nodes = document.createTreeWalker(label, NodeFilter.SHOW_TEXT);
      for (let node; (node = nodes.nextNode());) {
        if (!el.contains(node) && node.textContent.trim()) return true;
      }
      return false;
    };
    const labels = [...(el.labels || [])].some(textOutsideField);
    const nameRoot = el.getRootNode();
    const referencedName = (el.getAttribute('aria-labelledby') || '').trim().split(/\s+/).some((id) => {
      const label = id && nameRoot.getElementById(id);
      return label && label !== el &&
        (!!(label.getAttribute('aria-label') || '').trim() || textOutsideField(label));
    });
    item.has_label = labels || referencedName ||
      !!((el.getAttribute('aria-label') || '').trim() || (el.getAttribute('title') || '').trim());
    item.has_placeholder = !!(el.getAttribute('placeholder') || '').trim();
    item.needs_hint = tag === 'textarea' || (tag === 'input' && textTypes.has(type));
    if (tag === 'select') item.has_default = el.selectedIndex >= 0 && el.options.length > 0;
    else if (type === 'checkbox' || type === 'radio') item.has_default = true;
    else item.has_default = String(el.value ?? '').trim() !== '';
  }
  return {items, ...unseen(root)};
}"""


# 🪧 Page evidence: the face and the actual control's accessible name are independent.
SIGN_SELECTOR = "button,summary,a[href],label,[role=button],[role=switch],[role=tab],[role=menuitem]"
_SIGNS = "async (root, opts) => {" + _QJS + r"""
  const found = new Set(root.matches(opts.selector) ? [root] : []);
  root.querySelectorAll(opts.selector).forEach((e) => found.add(e));
  const visible = (e) => e.checkVisibility({visibilityProperty: true, opacityProperty: true}) && !e.closest('[inert]');
  // An absolute unique CSS locator for Playwright's own accessible-name computation, not an aria-label guess.
  const address = (e) => {
    const steps = [];
    for (let n = e; n; n = n.parentElement)
      steps.unshift(n.localName + ':nth-child(' + (n.parentElement ? [...n.parentElement.children].indexOf(n) + 1 : 1) + ')');
    return steps.join(' > ');
  };
  // Evidence for DRAW's two icon forms. Geometry, colour and visibility, not a claimed data-sign ID.
  const icon = (svg) => {
    const vb = svg.viewBox.baseVal, style = getComputedStyle(svg);
    const shapes = [...svg.children].map((n) => {
      const s = getComputedStyle(n);
      const valid = visible(n) && s.transform === 'none' && s.filter === 'none' &&
                    s.stroke === 'none' && Number(s.opacity) === 1 && !n.children.length;
      return {tag: n.localName, valid, fill: s.fill, alpha: Number(s.fillOpacity),
              geometry: n.localName === 'rect' ? ['x','y','width','height'].map(k => n[k].baseVal.value) :
                        n.localName === 'path' ? n.getAttribute('d') : null};
    });
    return {box: [vb.x, vb.y, vb.width, vb.height], shapes,
            valid: visible(svg) && style.transform === 'none' && style.filter === 'none' &&
                   Number(style.opacity) === 1 && !svg.querySelector('g, use, image, text'),
            registered: svg.classList.contains('ui-world-switch-icon')};
  };
  const items = [];
  for (const el of found) {
    if (opts.exclude && el.closest(opts.exclude)) continue;
    if (!visible(el)) continue;
    const field = el.localName === 'label' ? el.control : null;
    // The label's face and the field's name are one observation, not a double count.
    if ([...(el.labels || [])].some(l => found.has(l) && visible(l) && !(opts.exclude && l.closest(opts.exclude)))) continue;
    const text = (el.innerText || '').replace(/\s+/g, ' ').trim();
    const icons = [...el.querySelectorAll('svg')].filter(svg => visible(svg) && !svg.parentElement.closest('svg')).map(icon);
    // Keep blank controls too: a known accessible name without a visible face is a mismatch.
    items.push({path: describe(el), text, target: address(field || el), target_tag: (field || el).localName, icons});
  }
  return {items, ...unseen(root)};
}"""


def _snapshot_name(snapshot: str) -> str:
    """The root role's quoted name from Playwright's ARIA snapshot, not a new accessible-name algorithm."""
    first = snapshot.splitlines()[0] if snapshot else ""
    match = re.match(r'^- [\w-]+ (")', first)
    if match:
        try:
            return json.JSONDecoder().raw_decode(first[match.start(1):])[0]
        except ValueError:
            return ""
    return ""


def _overlay():
    """btklib.element_overlay (luminance and contrast_ratio, shared with svg_text); loaded when a contrast is computed."""
    from btklib import element_overlay
    return element_overlay


_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?"
_RGB_FORM = re.compile(rf"rgba?\(\s*({_NUMBER})[\s,]+({_NUMBER})[\s,]+({_NUMBER})(?:\s*[,/]\s*({_NUMBER}%?))?\s*\)", re.I)
_SRGB_FORM = re.compile(rf"color\(\s*srgb\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})(?:\s*/\s*({_NUMBER}%?))?\s*\)", re.I)


def parse_color(text):
    """A computed CSS colour as (r, g, b, alpha), channels 0-255 and alpha 0-1; None for anything but sRGB (lab, oklch, display-p3...)."""
    if not isinstance(text, str):
        return None
    found, scale = _RGB_FORM.fullmatch(text.strip()), 1
    if not found:
        found, scale = _SRGB_FORM.fullmatch(text.strip()), 255
    if not found:
        return None
    red, green, blue = (float(found.group(i)) * scale for i in (1, 2, 3))
    alpha = found.group(4)
    alpha = 1.0 if alpha is None else float(alpha[:-1]) / 100 if alpha.endswith("%") else float(alpha)
    return (red, green, blue, alpha) if all(0 <= v <= 255 for v in (red, green, blue)) and 0 <= alpha <= 1 else None


def _premultiplied(color):
    return (color[0] * color[3], color[1] * color[3], color[2] * color[3], color[3])


def _faded(pixel, opacity):
    """A premultiplied pixel blended at a group's opacity."""
    return tuple(c * opacity for c in pixel)


def _over(top, below):
    """Source-over of two premultiplied (r, g, b, alpha) pixels."""
    return tuple(t + b * (1 - top[3]) for t, b in zip(top, below))


def _flatten(text, layers):
    """(text rgb, background rgb) as painted. Each layer (colour, opacity, image) from the root down to the text's own element
    is an isolated group: its background, then what is inside it, blended at its opacity into the group above; the root group
    lands on a white canvas. Nested group opacity is therefore exact, not a product of alphas."""
    background = _premultiplied(layers[-1][0])
    pixel = _over(_premultiplied(text), background)
    for index in range(len(layers) - 1, -1, -1):
        opacity = layers[index][1]
        background, pixel = _faded(background, opacity), _faded(pixel, opacity)
        if index:
            below = _premultiplied(layers[index - 1][0])
            background, pixel = _over(background, below), _over(pixel, below)
    return tuple(tuple(c + (1 - px[3]) * 255 for c in px[:3]) for px in (pixel, background))


def _undetermined(item, layers):
    """Why this text's colours cannot be read from computed styles, or None. What styles do not describe is an image on a
    layer, and the canvas under a dark colour scheme. Either is covered by a later layer that is opaque, provided the groups
    between them (that layer's own opacity included) leave it fully opaque; a translucent one covers nothing."""
    if item["compositing"]:
        return "compositing"
    if item["backdrop"]:
        return f"backdrop_{item['backdrop']}"
    unknown = [(-1, "canvas_color_scheme")] * bool(item["dark_canvas"]) + [(i, "background_image") for i, layer in enumerate(layers) if layer[2]]
    for index, reason in unknown:
        product = 1.0
        for color, opacity, _image in layers[index + 1:]:
            product *= opacity
            if color[3] == 1 and product == 1:
                break
        else:
            return reason
    return None


def is_large(size, weight) -> bool:
    """WCAG large text: 18pt (24px), or 14pt (18.67px) and bold; `size` is as an engine reports it, so a rounding of 0.001px is allowed."""
    return size >= LARGE_PX - FONT_SIZE_ROUNDING_PX or (size >= LARGE_BOLD_PX - FONT_SIZE_ROUNDING_PX and weight >= BOLD_WEIGHT)


def _hex(rgb):
    return "#" + "".join(f"{round(c):02x}" for c in rgb)


def _listing(rows):
    """The first few offenders for a detail, then how many more."""
    more = f"; +{len(rows) - LISTED} more" if len(rows) > LISTED else ""
    return "; ".join(rows[:LISTED]) + more


def judge_contrast(items, normal=NORMAL_RATIO, large=LARGE_RATIO):
    """Observed text elements → (checks, not_checked, counts). Pure: the page is not needed."""
    judged = {"normal": [], "large": []}
    unchecked, skipped = {}, 0
    for item in items:
        if item.get("skip"):                       # an inactive control: exempt from WCAG 1.4.3, counted
            skipped += 1
            continue
        if item.get("unevaluated"):                # painted as text but not readable from the text nodes and styles
            unchecked.setdefault(item["unevaluated"], []).append(item)
            continue
        text, layers = parse_color(item["color"]), [(parse_color(l["bg"]), l["opacity"], l["image"]) for l in item["chain"]]
        reason = "color_format" if text is None or any(c is None for c, _o, _i in layers) else _undetermined(item, layers)
        if reason:
            unchecked.setdefault(reason, []).append(item)
            continue
        ink, ground = _flatten(text, layers)
        judged["large" if is_large(item["size"], item["weight"]) else "normal"].append((item, _overlay().contrast_ratio(ink, ground), ink, ground))
    checks = []
    for kind, limit in (("normal", normal), ("large", large)):
        bad = [row for row in judged[kind] if row[1] < limit]
        listing = [f"{i['path']} \"{i['text']}\" {math.floor(ratio * 100) / 100:.2f}:1 ({_hex(ink)} on {_hex(ground)})" for i, ratio, ink, ground in bad]
        checks.append((f"contrast_{kind}", not bad, f"{len(judged[kind])} judged, {len(bad)} below {limit:g}:1" + (": " + _listing(listing) if bad else "")))
    observed = sum(len(rows) for rows in judged.values())
    checks.append(("contrast_observed", observed > 0, f"{observed} judged of {len(items)} text element(s)" + (f"; {skipped} inactive (exempt)" if skipped else "")))
    counts = {"total": len(items), "observed": observed, "skipped": skipped,
              "unchecked": sum(len(group) for group in unchecked.values())}
    return checks, {reason: f"{len(group)} text element(s), e.g. {group[0]['path']} \"{group[0]['text']}\"" for reason, group in unchecked.items()}, counts


def _exempt(item) -> bool:
    """An inline element in running text that has a size (WCAG 2.5.8 "inline"); a 0x0 one is not exempt."""
    return item["inline"] and item["boxes"][0][0] > 0 and item["boxes"][0][1] > 0


def judge_tap_targets(items, width, minimum=TAP_MIN_PX):
    """Observed interactive elements → (checks, counts). `width` is the layout viewport width, for the detail."""
    live = [item for item in items if not item["skip"]]
    skipped = {}
    for item in items:
        if item["skip"]:
            skipped[item["skip"]] = skipped.get(item["skip"], 0) + 1
    exempt = [item for item in live if _exempt(item)]
    sized = [item for item in live if not _exempt(item)]
    small = [item for item in sized if not any(w + SIZE_TOLERANCE_PX >= minimum and h + SIZE_TOLERANCE_PX >= minimum for w, h in item["boxes"])]
    hidden = [item for item in live if item["hidden"]]
    over = [item for item in live if item["overflow"] is not None]
    return [
        ("tap_target_size", not small,
         f"{len(items)} targets: {len(sized)} judged, {len(exempt)} inline in text (exempt), {len(items) - len(live)} skipped"
         + (f" ({', '.join(f'{reason} {count}' for reason, count in skipped.items())})" if skipped else "")
         + f"; {len(small)} smaller than {minimum:g}px" + (": " + _listing([
             f"{i['path']} \"{i['name']}\" {i['boxes'][0][0]:g}x{i['boxes'][0][1]:g}" for i in small]) if small else "")),
        ("tap_target_visible", not hidden,
         f"{len(live)} judged, {len(hidden)} focusable but not perceivable" + (": " + _listing([
             f"{i['path']} \"{i['name']}\" ({', '.join(i['hidden'])})" for i in hidden]) if hidden else "")),
        ("tap_target_reachable", not over,
         f"{len(live)} judged, {len(over)} cross the right edge of the {width:g}px viewport" + (": " + _listing([
             f"{i['path']} \"{i['name']}\" by {i['overflow']:g}px" for i in over]) if over else "")),
        ("tap_target_observed", bool(live), f"{len(live)} judged of {len(items)} target(s)"),
    ], {"total": len(items), "observed": len(live), "skipped": len(items) - len(live), "unchecked": 0}


def _sign_icon_matches(evidence, icon):
    """Compare observed SVG cells or path, using TaxOntOy's canonical shape; DRAW owns the drawing."""
    from btklib import emoji_signs
    if not evidence.get("valid") or not icon:
        return False
    shapes = evidence.get("shapes", [])
    if any(not shape.get("valid") for shape in shapes):
        return False

    def colour(shape):
        rgba = parse_color(shape.get("fill"))
        return (*rgba[:3], rgba[3] * shape["alpha"]) if rgba is not None else None

    def rgba(value):
        return (*bytes.fromhex(value[1:7]), int(value[7:9], 16) / 255 if len(value) == 9 else 1)

    if icon["schema"] == emoji_signs.PATH:
        return (evidence["box"] == [0, 0, icon["size"], icon["size"]] and len(shapes) == 1
                and shapes[0]["tag"] == "path" and shapes[0]["geometry"] == icon["d"]
                and colour(shapes[0]) == rgba(icon["fill"]))
    if icon["schema"] != emoji_signs.GRID or evidence["box"] != [0, 0, icon["width"], icon["height"]]:
        return False
    expected = {(x, y): rgba(icon["colors"][index]) for y, row in enumerate(icon["pixels"])
                for x, index in enumerate(row) if rgba(icon["colors"][index])[3]}
    observed = {}
    for shape in shapes:
        if shape["tag"] != "rect" or shape["geometry"][2:] != [1, 1]:
            return False
        point = tuple(shape["geometry"][:2])
        if point in observed:
            return False
        observed[point] = colour(shape)
    return observed == expected


def read_signs(items, table, area=None):
    """Read the face (emoji, words, both or an observed icon) and accessible name independently.
    Same means exactly one common sign; kin is TaxOntOy's broad emoji relation, other a contradiction or missing
    name, and none no applicable evidence. Optional icons are the SVG evidence collected by _SIGNS, never sign IDs.
    """
    from btklib import emoji_signs

    def read(value, scope=area):
        return emoji_signs.read(value, table, scope) if value else []

    def mark(value):
        # Words such as 実行 or Run are not emoji just because they contain no spaces.
        if not value or any(c.isspace() for c in value):
            return False
        try:
            emoji_signs.keeper(value, table)
            return True
        except ValueError:
            return emoji_signs.kind_of(value, table) is not None

    all_icons = [(f"{a}.{n}", emoji_signs.icon(f"{a}.{n}", table))
                 for a, names in table.get("icons", {}).items() for n in names]
    result = []
    for item in items:
        text, name = (item.get("text") or "").strip(), (item.get("name") or "").strip()
        shown, said = read(text), read(name) if not mark(name) else []
        lead = text.split(" ", 1)[0]
        emoji = lead if mark(lead) else ""
        broad = emoji_signs.kind_of(emoji, table) if emoji else None
        found = {"verdict": "none", "names": [], "kind": None, "cue": None}
        icons = item.get("icons", [])
        # Exact icon identity is independent of the words, including the three remaining pixel grids.
        icon_names = [[key for key, icon in all_icons if _sign_icon_matches(face, icon)] for face in icons]
        scoped_icons = [[key for key in keys if area is None or key.startswith(area + ".")] for keys in icon_names]
        applicable_icon = any(scoped_icons) or bool(icons and (shown or said or
                          (area is None and any(face.get("registered") for face in icons))))
        if applicable_icon:
            candidates = scoped_icons[0] if len(icons) == 1 else []
            names = [key for key in candidates if key in said and (not text or key in shown)]
            found.update(verdict="same" if len(names) == 1 else "other", names=names or candidates)
        elif shown:
            names = [key for key in shown if key in said]
            if len(names) == 1:
                found.update(verdict="same", names=names, kind=broad["name"] if broad else None)
            elif emoji and text == emoji and name and not mark(name) and not read(name, None):
                # A broad (non-exact) description may legitimately use its kind's emoji.
                found = emoji_signs.judge(text, table, area, name)
            else:
                found.update(verdict="other", names=shown, kind=broad["name"] if broad else None)
        elif emoji:
            found = emoji_signs.judge(text, table, area, name)
            # An exact accessible name that contradicts the depicted meaning cannot be rescued by a broad cue.
            if read(name, None) and found["verdict"] == "kin":
                found.update(verdict="other", cue=None)
        elif said:
            found.update(verdict="other", names=said)
        if found["verdict"] == "kin" and (name or item.get("name_checked")):
            # A broad cue in the visible title alone cannot excuse an unrelated accessible name.
            named = emoji_signs.judge(emoji, table, area, name) if name and not mark(name) else None
            if not named or named["verdict"] not in ("same", "kin"):
                found.update(verdict="other", cue=None)
        result.append({"path": item.get("path", ""), "text": text, "name": name, **found,
                       "sign": found["names"][0] if found["verdict"] == "same" and len(found["names"]) == 1 else None,
                       "emoji": emoji if found["verdict"] != "none" else "", "icon": bool(icons)})
    return result


def judge_signs(items, table, area=None):
    """Judge every applicable face and name; a page with no sign evidence never passes."""
    # An omitted native role is not a contradictory accessible name.
    checked = [item for item in items if not item.get("name_unchecked")]
    unchecked = len(items) - len(checked)
    read = read_signs(checked, table, area)
    shown = [row for row in read if row["verdict"] != "none"]
    tally = {verdict: sum(row["verdict"] == verdict for row in shown) for verdict in ("same", "kin", "other")}
    reused = [row for row in shown if row["verdict"] == "other"]
    return [
        ("sign_agrees", not reused,
         f"{len(shown)} control(s) show a sign: {tally['same']} the sign, {tally['kin']} of its kind, {tally['other']} with another meaning"
         + (": " + _listing([f"{row['path']} \"{row['text']}\" named \"{row['name']}\" (face: "
                             f"{', '.join(row['names']) or row['kind'] or 'unrecognized icon'})" for row in reused]) if reused else "")),
        ("sign_observed", bool(shown), f"{len(shown)} judged of {len(items)} control(s); {unchecked} name(s) unchecked"),
    ], {"total": len(items), "observed": len(shown), "skipped": len(checked) - len(shown), "unchecked": unchecked}


def _unseen(run: _Run, observed: dict) -> None:
    """What the walk cannot enter is not_checked, never silently passed."""
    if observed["shadow"]:
        run.not_checked["shadow_dom"] = f"{observed['shadow']} open shadow root(s) are not entered (closed ones cannot be seen)"
    if observed["frames"]:
        run.not_checked["iframe"] = f"{observed['frames']} frame(s) are not entered"


def _quality_scope(run: _Run):
    """The scope element's locator after a scope_present check, or None."""
    locator = run.entry.get("scope") or "css:body"
    scope = _locate(run.page, locator)
    return scope if run.ok("scope_present", scope.count() > 0, "" if scope.count() else f"{locator} is missing") else None


def _quality_option(entry: dict, key: str, default, low: float, high: float):
    value = entry.get(key, default)
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{key} must be a number from {low:g} to {high:g}")
    return value


def _quality_selectors(entry: dict, **defaults) -> dict:
    """The CSS selector options of a plan entry (exclude has no default: absent means nothing is excluded)."""
    found = {key: entry.get(key, default) for key, default in defaults.items()}
    for key, value in found.items():
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{key} must be a CSS selector")
    return found


def _quality_plan(entry: dict, contract: str) -> dict:
    """Effective quality options, including defaults, form the receipt identity."""
    scope = entry.get("scope") or "css:body"
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("scope must be a locator")
    plan = {"contract": contract, "scope": scope}
    if contract == "contrast":
        return {**plan, "normal": float(_quality_option(entry, "normal", NORMAL_RATIO, 1, 21)),
                "large": float(_quality_option(entry, "large", LARGE_RATIO, 1, 21)),
                **_quality_selectors(entry, exclude=None)}
    return {**plan, "min": float(_quality_option(entry, "min", TAP_MIN_PX, 1, 200)),
            **_quality_selectors(entry, selector=TAP_SELECTOR, exclude=None)}


def _contrast(run: _Run) -> None:
    run.plan = _quality_plan(run.entry, "contrast")
    normal, large = run.plan["normal"], run.plan["large"]
    selectors = {"exclude": run.plan["exclude"]}
    scope = _quality_scope(run)
    if scope is None:
        return
    observed = scope.evaluate(_CONTRAST, selectors)
    checks, run.not_checked, run.counts = judge_contrast(observed["items"], normal, large)
    for name, ok, detail in checks:
        run.ok(name, ok, detail)
    _unseen(run, observed)


def _tap_target(run: _Run) -> None:
    run.plan = _quality_plan(run.entry, "tap_target")
    minimum = run.plan["min"]
    selectors = {key: run.plan[key] for key in ("selector", "exclude")}
    scope = _quality_scope(run)
    if scope is None:
        return
    observed = scope.evaluate(_TAP, selectors)
    checks, run.counts = judge_tap_targets(observed["items"], observed["width"], minimum)
    for name, ok, detail in checks:
        run.ok(name, ok, detail)
    _unseen(run, observed)


def judge_input_readiness(items):
    """Check explicit label evidence and hints for the empty text-field state independently."""
    live = [item for item in items if not item["skip"]]
    skipped = {}
    for item in items:
        if item["skip"]:
            skipped[item["skip"]] = skipped.get(item["skip"], 0) + 1
    unlabelled = [item for item in live if not item["has_label"]]
    hinted = [item for item in live if item["needs_hint"]]
    missing_hint = [item for item in hinted if not item["has_placeholder"]]
    return [
        ("input_labelled", not unlabelled,
         f"{len(live)} judged, {len(unlabelled)} missing explicit label" + (": " + _listing([
             f"{i['path']} ({i['tag']})" for i in unlabelled]) if unlabelled else "")),
        ("input_hint_present", not missing_hint,
         f"{len(hinted)} text field(s), {len(missing_hint)} missing an empty-state placeholder" + (": " + _listing([
             f"{i['path']} ({i['tag']})" for i in missing_hint]) if missing_hint else "")),
        ("input_readiness_observed", bool(live), f"{len(live)} judged of {len(items)} field(s)"
         + (f" ({', '.join(f'{reason} {count}' for reason, count in skipped.items())})" if skipped else "")),
    ], {"total": len(items), "observed": len(live), "skipped": len(items) - len(live), "unchecked": 0}


def _input_readiness(run: _Run) -> None:
    run.plan = {"contract": "input_readiness", "scope": run.entry.get("scope") or "css:body",
                **_quality_selectors(run.entry, selector=INPUT_SELECTOR, exclude=None)}
    selectors = {key: run.plan[key] for key in ("selector", "exclude")}
    scope = _quality_scope(run)
    if scope is None:
        return
    observed = scope.evaluate(_INPUT_READINESS, selectors)
    checks, run.counts = judge_input_readiness(observed["items"])
    for name, ok, detail in checks:
        run.ok(name, ok, detail)
    _unseen(run, observed)


def _signs(run: _Run) -> None:
    """🪧 Every applicable control face and accessible name is read back to TaxOntOy's signs."""
    from btklib import emoji_signs
    from btklib.json_structure import parse_toon
    table = emoji_signs.table(parse_toon)
    area = run.entry.get("area")
    if area is not None and area not in table["signs"]:
        raise ValueError(f"area must be one of {', '.join(table['signs'])}")
    run.plan = {"contract": "signs", "scope": run.entry.get("scope") or "css:body", "area": area,
                **_quality_selectors(run.entry, selector=SIGN_SELECTOR, exclude=None)}
    scope = _quality_scope(run)
    if scope is None:
        return
    observed = scope.evaluate(_SIGNS, {key: run.plan[key] for key in ("selector", "exclude")})
    cdp = None
    try:
        for item in observed["items"]:
            target = item.pop("target")
            snapshot = run.page.locator(target).aria_snapshot(timeout=run.timeout_ms)
            item["name"] = _snapshot_name(snapshot)
            item["name_checked"] = True
            # Playwright's snapshot can omit the native summary/disclosure triangle.
            # Chromium exposes its computed name in the browser's own AX tree.
            if item["target_tag"] == "summary" and not item["name"] and run.browser == "chromium":
                if cdp is None:
                    cdp = run.page.context.new_cdp_session(run.page)
                root_id = cdp.send("DOM.getDocument")["root"]["nodeId"]
                node_id = cdp.send("DOM.querySelector", {"nodeId": root_id, "selector": target})["nodeId"]
                if node_id:
                    nodes = cdp.send("Accessibility.getPartialAXTree", {"nodeId": node_id, "fetchRelatives": False})["nodes"]
                    if nodes and not nodes[0].get("ignored"):
                        item["name"] = nodes[0].get("name", {}).get("value", "")
            elif item["target_tag"] == "summary" and not item["name"] and not re.match(r"^- (button|disclosure)\b", snapshot):
                # Other engines may expose only the summary's visible text. Do not guess the
                # name from its attributes or count the observation as either an agreement or a mismatch.
                run.not_checked["summary_name"] = "Playwright omitted a native summary's accessible name"
                item["name_unchecked"] = True
    finally:
        if cdp is not None:
            cdp.detach()
    checks, run.counts = judge_signs(observed["items"], table, area)
    for name, ok, detail in checks:
        run.ok(name, ok, detail)
    _unseen(run, observed)


CONTRACTS = {
    "dialog": lambda run: _modal(run, drawer=False),
    "drawer": lambda run: _modal(run, drawer=True),
    "disclosure": _disclosure,
    "tabs": _tabs,
    "gesture": _gesture,
    "contrast": _contrast,
    "tap_target": _tap_target,
    "input_readiness": _input_readiness,
    "signs": _signs,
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
    if record["contract"] in QUALITY:
        contract = record["contract"]
        names = [c["name"] for c in checks]
        observed = [c for c in checks if c["name"] == f"{contract}_observed"]
        if status == "pass":
            required = {"scope_present", "contrast_normal", "contrast_large", "contrast_observed"} if contract == "contrast" else {
                "scope_present", "tap_target_size", "tap_target_visible", "tap_target_reachable", "tap_target_observed"}
            if not required.issubset(names) or len(names) != len(set(names)):
                raise InputError("a passing quality record must include each required check exactly once")
            plan = record.get("plan")
            try:
                if not isinstance(plan, dict) or plan != _quality_plan(plan, contract):
                    raise ValueError("incomplete plan")
            except ValueError as exc:
                raise InputError("a passing quality record must contain its effective plan") from exc
            if any(not isinstance(record.get(k), str) or not record[k].strip() for k in ("url", "name", "browser")):
                raise InputError("a passing quality record must identify its page, name and browser")
        if observed or "counts" in record:
            counts = record.get("counts")
            if (len(observed) != 1 or not isinstance(counts, dict)
                    or set(counts) != {"total", "observed", "skipped", "unchecked"}
                    or any(type(value) is not int or value < 0 for value in counts.values())
                    or counts["total"] != counts["observed"] + counts["skipped"] + counts["unchecked"]
                    or observed[0]["ok"] != (counts["observed"] > 0)):
                raise InputError("quality observation counts do not follow from its checks")
    return status


def _line(record: dict, status: str) -> str:
    """One result line: the status, what was run and where, then the failed checks, the unsupported reason and what was not checked."""
    size = f"{record['viewport']['width']}x{record['viewport']['height']}"
    notes = [", ".join(c["name"] for c in record["checks"] if not c["ok"])]
    if status == "unsupported":
        notes.append(record["unsupported"]["reason"][:120])
    if record.get("not_checked"):
        notes.append("not checked: " + ", ".join(sorted(record["not_checked"])))
    notes = [n for n in notes if n]
    note = f" ({'; '.join(notes)})" if notes else ""
    return f"{status} {record['contract']} {record.get('name', '')} {record.get('browser', '')} {size}{note}"


def _audit(args) -> int:
    """run: the quality contracts on one page at each size, in a browser started here. The records are validated like `check` does."""
    if "://" in args.page:
        url = args.page
    elif Path(args.page).is_file():
        url = Path(args.page).resolve().as_uri()
    else:
        raise InputError(f"{args.page}: no such file")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise InputError("run needs Playwright (python -m pip install playwright; python -m playwright install chromium)") from exc
    plan = [{"contract": contract, "scope": args.scope, **({"min": args.min} if contract == "tap_target" else {}),
             **({"exclude": args.exclude} if args.exclude else {})} for contract in args.contract or QUALITY]
    records = []
    try:
        with sync_playwright() as playwright:
            browser = getattr(playwright, args.browser).launch()
            try:
                for size in args.size or ALL_VIEWPORTS:
                    context = browser.new_context(**context_options(size, args.browser))
                    try:
                        page = context.new_page()
                        page.goto(url, wait_until="load")
                        records += run(page, plan, touch="has_touch" in ALL_VIEWPORTS[size])
                    finally:
                        context.close()
            finally:
                browser.close()
    except Exception as exc:
        raise InputError(f"{args.page}: {exc}".splitlines()[0]) from exc
    failed = 0
    for record in records:
        status = validate(record)
        print(_line(record, status))
        failed += status != "pass"
    if args.out:
        Path(args.out).write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 1 if failed else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ui_contracts.py", description="Check saved ui-contract/1 records, or run the quality contracts on a page.")
    sub = parser.add_subparsers(dest="command", required=True)
    checker = sub.add_parser("check", help="exit 0 pass/unsupported, 1 a failed record, 2 input error")
    checker.add_argument("files", nargs="+")
    checker.add_argument("--viewports", action="store_true", help="require 390x844 and 1440x900 (and 320x568 for contrast and tap_target) for every contract, name and browser; quality records must also agree on page and plan")
    runner = sub.add_parser("run", help=f"run {' and '.join(QUALITY)} on a page: exit 0 pass, 1 a failed or unsupported record, 2 input error")
    runner.add_argument("page", help="a file path or a URL (to check a fragment, give its container as --scope)")
    runner.add_argument("--contract", action="append", choices=(*QUALITY, "input_readiness", "signs"), help="repeat to choose; default contrast and tap_target")
    runner.add_argument("--scope", default="css:body", help="btk locator of the element to check (its first match); default css:body")
    runner.add_argument("--min", type=float, default=TAP_MIN_PX, help=f"minimum tap target size in CSS px (default {TAP_MIN_PX})")
    runner.add_argument("--exclude", help="CSS selector of what to leave out (for example a skip link)")
    runner.add_argument("--size", action="append", choices=list(ALL_VIEWPORTS), help="repeat to choose; default all three")
    runner.add_argument("--browser", default="chromium", choices=("chromium", "firefox", "webkit"))
    runner.add_argument("--out", help="also write the records here as JSON, for `check`")
    args = parser.parse_args(argv)
    if args.command == "run":
        try:
            return _audit(args)
        except InputError as exc:
            print(f"ui_contracts: {exc}", file=sys.stderr)
            return 2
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
                contract = record["contract"]
                quality = contract in QUALITY
                if args.viewports and (not quality or status == "pass"):
                    key = (contract, record.get("name", ""), record.get("browser", ""),
                           record["url"] if quality else "",
                           json.dumps(_quality_plan(record["plan"], contract), sort_keys=True, ensure_ascii=False) if quality else "")
                    sizes = seen.setdefault(key, set())
                    if quality and size in sizes:
                        print(f"duplicate {contract} {key[1]} {key[2]} {size}")
                        failed += 1
                    sizes.add(size)
                print(_line(record, status))
                failed += status == "fail" or (quality and status == "unsupported")
        except InputError as exc:
            print(f"ui_contracts: {exc}", file=sys.stderr)
            return 2
    if args.viewports:
        for (contract, name, browser, _url, _plan), sizes in sorted(seen.items()):
            missing = sorted(set(required_viewports(contract)) - sizes)
            if missing:
                print(f"missing {contract} {name} {browser} {' '.join(missing)}")
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
