"""Ontology-linked button layout rearrangement, real press, and outcome verification.

Combines temporary DOM/CSS layout permutation and page-side layout switching
with ``btklib.interaction`` (``press`` + ``watch``) so passing requires every
required ``(concept, layout_variant)`` pair to be exercised without occlusion,
unexpected side effects, or missing expected outcomes.

CLI (offline, assert-late): verify saved ``btk-layout-permutation/1`` reports.

    python -S -m btklib.layout_permutation check report.json

Exit codes: 0 all required (concept, variant) pairs passed, 1 any failed or
untested, 2 input error.
"""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path
from typing import Any

from btklib import interaction

SCHEMA = "btk-layout-permutation/1"

_REORDER_JS = r"""([selectors, mode, orderSpec]) => {
  const els = selectors.map((sel) => document.querySelector(sel));
  if (els.some((el) => !el)) {
    const missing = selectors.filter((_, i) => !els[i]);
    throw new Error('missing button elements: ' + missing.join(', '));
  }
  if (new Set(els).size !== els.length) throw new Error('duplicate button elements');
  const token = 'btk-lp-' + Math.random().toString(36).slice(2);
  if (mode === 'dom_order') {
    const parents = new Set(els.map((el) => el.parentElement));
    if (parents.size !== 1 || !els[0].parentElement?.isConnected) {
      throw new Error('dom_order requires all buttons to share a connected parent');
    }
    const parent = els[0].parentElement;
    const original = Array.from(parent.childNodes).filter((node) => els.includes(node));
    const permuted = orderSpec.map((i) => els[i]);
    // Replace only selected slots; text, comments and other elements stay in place.
    const reorder = (from, to) => {
      if (from.every((el, i) => el === to[i])) return;
      const slots = from.map((el) => {
        const marker = document.createComment(token);
        el.replaceWith(marker);
        return marker;
      });
      slots.forEach((marker, i) => marker.replaceWith(to[i]));
    };
    reorder(original, permuted);
    const expected = Array.from(parent.childNodes);
    window.__btkLpSaved = window.__btkLpSaved || {};
    window.__btkLpSaved[token] = { restore: () => {
      const current = Array.from(parent.childNodes);
      if (!parent.isConnected || current.length !== expected.length ||
          current.some((node, i) => node !== expected[i])) {
        throw new Error('layout changed before restoration');
      }
      reorder(permuted, original);
    } };
  } else if (mode === 'css_order') {
    const prev = els.map((el) => ({
      value: el.style.getPropertyValue('order'),
      priority: el.style.getPropertyPriority('order'),
      hadStyle: el.hasAttribute('style'),
    }));
    orderSpec.forEach((btnIdx, pos) => {
      els[btnIdx].style.setProperty('order', String(pos), 'important');
    });
    window.__btkLpSaved = window.__btkLpSaved || {};
    window.__btkLpSaved[token] = { restore: () => {
      if (orderSpec.some((btnIdx, pos) => {
        const el = els[btnIdx];
        return !el.isConnected || el.style.getPropertyValue('order') !== String(pos) ||
          el.style.getPropertyPriority('order') !== 'important';
      })) throw new Error('CSS order changed before restoration');
      els.forEach((el, i) => {
        const { value, priority, hadStyle } = prev[i];
        if (value) el.style.setProperty('order', value, priority);
        else el.style.removeProperty('order');
        if (!hadStyle && el.style.length === 0) el.removeAttribute('style');
      });
    } };
  }
  return token;
}"""

_RESTORE_JS = r"""(token) => {
  const store = window.__btkLpSaved && window.__btkLpSaved[token];
  if (!store) return false;
  try {
    if (store.restore) store.restore();
  } finally {
    delete window.__btkLpSaved[token];
  }
  return true;
}"""

_CLASS_APPLY_JS = r"""([selector, addClasses, removeClasses]) => {
  const el = selector ? document.querySelector(selector) : document.documentElement;
  if (!el) throw new Error('missing layout target: ' + selector);
  // Validate every token using the native DOM API before mutating the target.
  document.createElement('div').classList.add(...addClasses, ...removeClasses);
  const original = el.getAttribute('class');
  for (const cls of addClasses) el.classList.add(cls);
  for (const cls of removeClasses) el.classList.remove(cls);
  const expected = el.getAttribute('class');
  const token = 'btk-lp-' + Math.random().toString(36).slice(2);
  window.__btkLpSaved = window.__btkLpSaved || {};
  window.__btkLpSaved[token] = { restore: () => {
    if (!el.isConnected || el.getAttribute('class') !== expected) {
      throw new Error('layout class changed before restoration');
    }
    if (original === null) el.removeAttribute('class');
    else el.setAttribute('class', original);
  } };
  return token;
}"""


_STYLES_APPLY_JS = r"""(overrides) => {
  // Resolve every target and property map before the first style write.
  const targets = Object.entries(overrides).map(([sel, props]) => {
    const el = document.querySelector(sel);
    if (!el) throw new Error('missing style target: ' + sel);
    if (!el.style) throw new Error('target has no inline style: ' + sel);
    return [el, Object.entries(props)];
  });
  const original = new Map(targets.map(([el]) => [el, el.getAttribute('style')]));
  for (const [el, entries] of targets) {
    for (const [prop, val] of entries) el.style[prop] = val;
  }
  const expected = new Map([...original.keys()].map((el) => [el, el.getAttribute('style')]));
  const token = 'btk-lp-' + Math.random().toString(36).slice(2);
  window.__btkLpSaved = window.__btkLpSaved || {};
  window.__btkLpSaved[token] = { restore: () => {
    for (const [el, style] of expected) {
      if (!el.isConnected || el.getAttribute('style') !== style) {
        throw new Error('layout style changed before restoration');
      }
    }
    for (const [el, style] of original) {
      if (style === null) el.removeAttribute('style');
      else el.setAttribute('style', style);
    }
  } };
  return token;
}"""


def _nonempty_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _css_selector(locator: str) -> str:
    if locator.startswith("css:"):
        return locator[4:]
    if locator.startswith("id:"):
        return "#" + locator[3:]
    if locator.startswith("testid:"):
        return f'[data-testid="{locator[7:]}"]'
    raise ValueError(f"DOM/CSS rearrangement requires css:, id:, or testid: locator, got {locator!r}")


def _resolve_target(page, locator: str):
    if locator.startswith("css:"):
        return page.locator(locator[4:]).first
    if locator.startswith("id:"):
        return page.locator("#" + locator[3:]).first
    if locator.startswith("testid:"):
        return page.get_by_test_id(locator[7:]).first
    if locator.startswith("role:"):
        rest = locator[5:]
        if "[" in rest and rest.endswith("]"):
            role, attr = rest[:-1].split("[", 1)
            if attr.startswith("name="):
                return page.get_by_role(role, name=attr[5:], exact=True).first
        return page.get_by_role(rest).first
    raise ValueError(f"unsupported locator: {locator!r}")


def resolve_permutation(count: int, spec: Any) -> list[int]:
    """Resolve a permutation spec ('reverse', 'rotate_left', 'rotate_right', ['swap', i, j], or index list)."""
    if type(count) is not int or count < 1:
        raise ValueError("count must be a positive integer")
    if spec == "identity":
        return list(range(count))
    if spec == "reverse":
        return list(reversed(range(count)))
    if spec == "rotate_left":
        return [*range(1, count), 0]
    if spec == "rotate_right":
        return [count - 1, *range(0, count - 1)]
    if isinstance(spec, (list, tuple)) and len(spec) == 3 and spec[0] == "swap":
        i, j = spec[1], spec[2]
        if type(i) is not int or type(j) is not int or not (0 <= i < count and 0 <= j < count):
            raise ValueError(f"swap indices out of range for {count} buttons: {spec!r}")
        order = list(range(count))
        order[i], order[j] = order[j], order[i]
        return order
    if isinstance(spec, (list, tuple)) and len(spec) == count and all(type(x) is int for x in spec):
        if sorted(spec) != list(range(count)):
            raise ValueError(f"permutation must be 0..{count - 1}, got {spec!r}")
        return list(spec)
    raise ValueError(f"unsupported permutation spec: {spec!r}")


def validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate an ontology-linked button layout permutation specification."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be a dict")
    buttons = spec.get("buttons")
    variants = spec.get("variants")
    if not isinstance(buttons, (list, tuple)) or not buttons:
        raise ValueError("spec.buttons must be a non-empty list")
    if not isinstance(variants, (list, tuple)) or not variants:
        raise ValueError("spec.variants must be a non-empty list")

    seen_concepts: set[str] = set()
    for idx, btn in enumerate(buttons):
        if not isinstance(btn, dict):
            raise ValueError(f"button {idx} must be a dict")
        concept = _nonempty_str(btn.get("concept"), f"buttons[{idx}].concept")
        if concept in seen_concepts:
            raise ValueError(f"duplicate concept: {concept!r}")
        seen_concepts.add(concept)
        _nonempty_str(btn.get("locator"), f"buttons[{idx}].locator")
        expect = btn.get("expect")
        if not isinstance(expect, (list, tuple)) or not expect:
            raise ValueError(f"buttons[{idx}].expect must be a non-empty list of outcome checks")
        for o_idx, item in enumerate(expect):
            if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
                raise ValueError(f"buttons[{idx}].expect[{o_idx}] must be a dict with 'kind'")

    seen_variants: set[str] = set()
    for idx, var in enumerate(variants):
        if not isinstance(var, dict):
            raise ValueError(f"variant {idx} must be a dict")
        vid = _nonempty_str(var.get("id"), f"variants[{idx}].id")
        if vid in seen_variants:
            raise ValueError(f"duplicate variant id: {vid!r}")
        seen_variants.add(vid)
    return spec


def build_ontology_graph(spec: dict[str, Any], observations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build an ONTO-compatible typed graph linking Concept -> Button -> LayoutVariant -> Outcome."""
    validate_spec(spec)
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_nodes: set[str] = set()

    def add_node(nid: str, ntype: str, **attrs: Any) -> None:
        if nid not in seen_nodes:
            seen_nodes.add(nid)
            nodes.append({"id": nid, "type": ntype, **attrs})

    for btn in spec["buttons"]:
        cid = f"concept:{btn['concept']}"
        bid = f"button:{btn['locator']}"
        add_node(cid, "Concept", label=btn["concept"])
        add_node(bid, "Button", locator=btn["locator"])
        edges.append({"source": cid, "target": bid, "relation": "boundTo"})
        for idx, exp in enumerate(btn["expect"]):
            oid = f"outcome:{btn['concept']}:{idx}"
            add_node(oid, "Outcome", outcome_kind=exp["kind"])
            edges.append({"source": cid, "target": oid, "relation": "expectsOutcome"})

    for var in spec["variants"]:
        vid = f"variant:{var['id']}"
        add_node(vid, "LayoutVariant", label=var["id"])
        for btn in spec["buttons"]:
            cid = f"concept:{btn['concept']}"
            edges.append({"source": cid, "target": vid, "relation": "requiresVariant"})

    for obs in observations or ():
        cid = f"concept:{obs['concept']}"
        vid = f"variant:{obs['variant']}"
        edges.append({
            "source": cid,
            "target": vid,
            "relation": "observedIn",
            "passed": bool(obs.get("passed")),
        })

    return {"schema": "onto-graph/1", "nodes": nodes, "edges": edges}


def _snapshot_outcomes(page, expect: list[dict[str, Any]]) -> list[dict[str, Any]]:
    snap = []
    for item in expect:
        kind = item["kind"]
        if kind in ("text_contains", "text_equals", "visible", "hidden", "attribute", "count"):
            loc = item["locator"]
            target = _resolve_target(page, loc)
            if kind == "count":
                val = page.locator(_css_selector(loc)).count() if loc.startswith(("css:", "id:", "testid:")) else target.count()
            elif kind in ("visible", "hidden"):
                val = bool(target.is_visible())
            elif kind == "attribute":
                val = target.get_attribute(item["name"])
            else:
                val = target.inner_text()
            snap.append({"kind": kind, "value": val})
        elif kind == "url_contains":
            snap.append({"kind": kind, "value": page.url})
        elif kind == "storage_changed":
            snap.append({"kind": kind, "value": page.evaluate(interaction._STORAGE)})
        else:
            raise ValueError(f"unsupported outcome kind: {kind!r}")
    return snap


def _evaluate_outcomes(expect: list[dict[str, Any]], before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for item, pre, post in zip(expect, before, after, strict=True):
        kind = item["kind"]
        val = post["value"]
        if kind == "text_contains":
            ok = isinstance(val, str) and item["text"] in val
        elif kind == "text_equals":
            ok = val == item["text"]
        elif kind == "visible":
            ok = val is True
        elif kind == "hidden":
            ok = val is False
        elif kind == "url_contains":
            ok = isinstance(val, str) and item["text"] in val
        elif kind == "attribute":
            ok = val == item["value"]
        elif kind == "count":
            ok = val == item["count"]
        elif kind == "storage_changed":
            area = item.get("area", "local")
            ok = pre["value"].get(area) != val.get(area)
        else:
            raise ValueError(f"unsupported outcome kind: {kind!r}")
        results.append({"kind": kind, "ok": ok, "before": pre["value"], "after": val})
    return results


def apply_variant(page, variant: dict[str, Any], buttons: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    """Apply a layout variant (DOM/CSS rearrangement and/or page-side switch) and return undo tokens."""
    undo: list[tuple[str, Any]] = []
    selectors = [_css_selector(btn["locator"]) for btn in buttons] if (
        "dom_order" in variant or "css_order" in variant
    ) else None

    try:
        if "viewport" in variant:
            vp = variant["viewport"]
            if isinstance(vp, str) and "x" in vp:
                w, h = (int(p) for p in vp.split("x", 1))
                vp_dict = {"width": w, "height": h}
            elif isinstance(vp, dict):
                vp_dict = {"width": int(vp["width"]), "height": int(vp["height"])}
            else:
                raise ValueError(f"invalid viewport: {vp!r}")
            prev_vp = page.viewport_size
            page.set_viewport_size(vp_dict)
            if prev_vp:
                undo.append(("viewport", prev_vp))

        if "url" in variant:
            prev_url = page.url
            page.goto(variant["url"])
            undo.append(("url", prev_url))

        if "add_class" in variant or "remove_class" in variant:
            add_cls = list(variant.get("add_class") or ())
            rem_cls = list(variant.get("remove_class") or ())
            saved_cls = page.evaluate(_CLASS_APPLY_JS, [variant.get("class_target"), add_cls, rem_cls])
            undo.append(("reorder", saved_cls))

        if "css_styles" in variant:
            saved_styles = page.evaluate(_STYLES_APPLY_JS, variant["css_styles"])
            undo.append(("reorder", saved_styles))

        if "click_switch" in variant:
            _resolve_target(page, variant["click_switch"]).click()

        if "dom_order" in variant:
            assert selectors is not None
            order = resolve_permutation(len(buttons), variant["dom_order"])
            token = page.evaluate(_REORDER_JS, [selectors, "dom_order", order])
            undo.append(("reorder", token))

        if "css_order" in variant:
            assert selectors is not None
            order = resolve_permutation(len(buttons), variant["css_order"])
            token = page.evaluate(_REORDER_JS, [selectors, "css_order", order])
            undo.append(("reorder", token))

    except Exception as exc:
        try:
            restore_variant(page, undo)
        except Exception as rollback_exc:
            raise ExceptionGroup("layout application and rollback failed", [exc, rollback_exc]) from None
        raise

    return undo


def restore_variant(page, undo: list[tuple[str, Any]]) -> None:
    """Restore temporary DOM/CSS/viewport changes in reverse order."""
    errors: list[Exception] = []
    for kind, payload in reversed(undo):
        try:
            if kind == "reorder":
                if page.evaluate(_RESTORE_JS, payload) is not True:
                    raise RuntimeError("layout restoration token missing")
            elif kind == "viewport":
                page.set_viewport_size(payload)
            elif kind == "url":
                page.goto(payload)
        except Exception as exc:
            errors.append(exc)
    if len(errors) == 1:
        raise errors[0]
    if errors:
        raise ExceptionGroup("layout restoration failed", errors)


def verify_coverage(
    spec: dict[str, Any],
    observations: list[dict[str, Any]],
    *,
    onto: Any = None,
    ontautology: Any = None,
) -> dict[str, Any]:
    """Verify that every (concept, variant) pair was exercised, hit unoccluded, and matched expected outcomes."""
    validate_spec(spec)
    required_pairs = [
        (btn["concept"], var["id"])
        for var in spec["variants"]
        for btn in spec["buttons"]
    ]
    expected_kinds = {btn["concept"]: [item["kind"] for item in btn["expect"]] for btn in spec["buttons"]}
    required = set(required_pairs)
    obs_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for obs in observations:
        if not isinstance(obs, dict):
            raise ValueError("observation must be an object")
        pair = (_nonempty_str(obs.get("concept"), "observation concept"),
                _nonempty_str(obs.get("variant"), "observation variant"))
        if pair not in required or pair in obs_by_pair:
            raise ValueError(f"unexpected or duplicate observation: {pair!r}")
        if any(type(obs.get(key)) is not bool for key in ("hit_ok", "side_effects_ok")):
            raise ValueError(f"invalid observation flags: {pair!r}")
        outcomes = obs.get("outcomes")
        if (not isinstance(outcomes, list)
                or any(not isinstance(item, dict) or type(item.get("ok")) is not bool for item in outcomes)
                or [item.get("kind") for item in outcomes] != expected_kinds[pair[0]]):
            raise ValueError(f"outcomes do not match the declared checks: {pair!r}")
        obs_by_pair[pair] = obs

    records: list[dict[str, Any]] = []
    untested: list[dict[str, str]] = []
    passed_count = 0
    failed_count = 0

    for concept, variant_id in required_pairs:
        obs = obs_by_pair.get((concept, variant_id))
        if obs is None:
            untested.append({"concept": concept, "variant": variant_id})
            records.append({
                "concept": concept,
                "variant": variant_id,
                "tested": False,
                "passed": False,
                "reason": "untested",
            })
            failed_count += 1
            continue
        hit_ok = obs["hit_ok"]
        quiet_ok = obs["side_effects_ok"]
        outcomes_ok = all(item["ok"] for item in obs["outcomes"])
        pair_passed = hit_ok and quiet_ok and outcomes_ok
        if pair_passed:
            passed_count += 1
        else:
            failed_count += 1
        records.append({
            "concept": concept,
            "variant": variant_id,
            "tested": True,
            "hit_ok": hit_ok,
            "side_effects_ok": quiet_ok,
            "outcomes": obs.get("outcomes", []),
            "passed": pair_passed,
        })

    facts = {
        "all_concepts_exercised": len(untested) == 0,
        "all_hits_unoccluded": (
            None if untested else all(r.get("hit_ok", False) for r in records)
        ),
        "all_side_effects_quiet": (
            None if untested else all(r.get("side_effects_ok", False) for r in records)
        ),
        "all_outcomes_matched": (
            None if untested else all(
                all(o.get("ok") for o in r.get("outcomes", ())) and bool(r.get("outcomes"))
                for r in records
            )
        ),
    }

    rule = [
        "AND",
        "all_concepts_exercised",
        "all_hits_unoccluded",
        "all_side_effects_quiet",
        "all_outcomes_matched",
    ]
    if ontautology is not None:
        entailed = ontautology.evaluate_facts(rule, facts, partial=True)
        overall_passed = entailed.get("verdict") == "holds"
    else:
        overall_passed = all(v is True for v in facts.values())

    graph = build_ontology_graph(spec, [record for record in records if record["tested"]])
    if onto is not None:
        g = onto.Graph()
        for node in graph["nodes"]:
            props = {k: v for k, v in node.items() if k not in ("id", "type")}
            g.add(node["id"], node["type"], **props)
        for edge in graph["edges"]:
            g.link(edge["source"], edge["relation"], edge["target"])
        g.validate()

    return {
        "schema": SCHEMA,
        # Retain the declared check identities separately from observed outcomes.
        # This checks internal completeness, not authenticity or source identity.
        "plan": {"buttons": [{"concept": btn["concept"], "locator": btn["locator"],
                              "expect": [{"kind": item["kind"]} for item in btn["expect"]]}
                             for btn in spec["buttons"]],
                 "variants": [{"id": var["id"]} for var in spec["variants"]]},
        "status": "pass" if overall_passed else "fail",
        "summary": {
            "total_required": len(required_pairs),
            "tested": len(required_pairs) - len(untested),
            "passed": passed_count,
            "failed": failed_count,
            "untested": len(untested),
        },
        "untested": untested,
        "facts": facts,
        "ontology_graph": graph,
        "records": records,
    }


def run_layout_matrix(
    page,
    spec: dict[str, Any],
    *,
    reset_fn=None,
    onto: Any = None,
    ontautology: Any = None,
    timeout: int = 10000,
) -> dict[str, Any]:
    """Rearrange buttons across all variants, press each concept, and verify observed outcomes."""
    validate_spec(spec)
    observations: list[dict[str, Any]] = []

    for variant in spec["variants"]:
        undo = apply_variant(page, variant, spec["buttons"])
        try:
            for btn in spec["buttons"]:
                if reset_fn is not None:
                    reset_fn(page, variant, btn)
                before = _snapshot_outcomes(page, btn["expect"])
                watcher = interaction.watch(page)
                press_err = None
                press_rec = None
                try:
                    target = _resolve_target(page, btn["locator"])
                    press_rec = interaction.press(page, target, timeout=timeout)
                except Exception as exc:  # noqa: BLE001
                    press_err = f"{type(exc).__name__}: {exc}"
                side_effects = watcher.stop()
                after = _snapshot_outcomes(page, btn["expect"])
                outcomes = _evaluate_outcomes(btn["expect"], before, after)
                hit_ok = bool(press_rec and press_rec.get("hit", {}).get("self"))
                quiet_ok, _ = interaction.check([side_effects])
                observations.append({
                    "concept": btn["concept"],
                    "variant": variant["id"],
                    "press": press_rec,
                    "press_error": press_err,
                    "hit_ok": hit_ok,
                    "side_effects_ok": quiet_ok,
                    "outcomes": outcomes,
                })
        finally:
            restore_variant(page, undo)

    return verify_coverage(spec, observations, onto=onto, ontautology=ontautology)


def _check_report(report: Any) -> tuple[bool, str]:
    if not isinstance(report, dict) or report.get("schema") != SCHEMA:
        raise ValueError(f"expected {SCHEMA} report object")
    status = report.get("status")
    summary = report.get("summary")
    records = report.get("records")
    if status not in ("pass", "fail") or not isinstance(summary, dict) or not isinstance(records, list):
        raise ValueError("invalid report summary or records")
    if any(not isinstance(row, dict) or type(row.get("tested")) is not bool for row in records):
        raise ValueError("invalid report records")
    # Do not accept a detached success flag, a vacuous report, or a shortened
    # outcome list. Reuse the live evidence contract without another browser call.
    replay = verify_coverage(report.get("plan"), [row for row in records if row["tested"]])
    for key in ("plan", "status", "summary", "records", "untested", "facts", "ontology_graph"):
        if json.dumps(report.get(key), sort_keys=True) != json.dumps(replay[key], sort_keys=True):
            raise ValueError(f"report disagrees with declared coverage: {key}")
    ok = replay["status"] == "pass"
    msg = (
        f"{status}: {summary.get('passed')}/{summary.get('total_required')} passed, "
        f"{summary.get('untested')} untested, {summary.get('failed')} failed"
    )
    return ok, msg


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="btklib.layout_permutation",
        description="Verify saved btk-layout-permutation/1 ontology-linked button coverage reports.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="Check a saved btk-layout-permutation/1 JSON report.")
    chk.add_argument("path", type=Path, help="Path to JSON report file.")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.path.read_text(encoding="utf-8"))
        ok, msg = _check_report(data)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
