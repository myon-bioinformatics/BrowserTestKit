"""Detect non-English text/attributes in live browser pages switched to English."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

NON_ENGLISH_RE = re.compile(
    r"[\u3000-\u303f\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff60\uffe0-\uffef]+"
)

VISIBLE_DOM_COLLECTOR_JS = """(opts) => {
  const target = (opts && opts.targetLang ? String(opts.targetLang) : 'en').toLowerCase().split('-')[0];
  const allowLangSubtrees = !opts || opts.allowLangSubtrees !== false;
  const skipTags = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'CODE', 'PRE']);
  const attrs = ['aria-label', 'title', 'placeholder', 'alt'];
  const items = [];

  const isVisible = (el) => {
    for (let cur = el; cur && cur.nodeType === 1; cur = cur.parentElement) {
      if (skipTags.has(cur.tagName)) return false;
      if (cur.hasAttribute('hidden')) return false;
      if (allowLangSubtrees && cur.hasAttribute('lang')) {
        const l = (cur.getAttribute('lang') || '').trim().toLowerCase().split('-')[0];
        if (l && l !== target) return false;
      }
      const st = getComputedStyle(cur);
      if (st.display === 'none' || st.visibility === 'hidden') return false;
    }
    return true;
  };

  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode()); ) {
    const text = (node.nodeValue || '').trim();
    if (!text) continue;
    const parent = node.parentElement;
    if (!parent || !isVisible(parent)) continue;
    items.push({ kind: 'text', tag: parent.tagName.toLowerCase(), attr: null, text });
  }

  for (const el of document.querySelectorAll('[aria-label],[title],[placeholder],[alt]')) {
    if (!isVisible(el)) continue;
    for (const a of attrs) {
      const val = (el.getAttribute(a) || '').trim();
      if (val) items.push({ kind: 'attr', tag: el.tagName.toLowerCase(), attr: a, text: val });
    }
  }
  return items;
}"""


def find_non_english_in_items(
    items: list[dict[str, Any]],
    *,
    allow_patterns: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Filter collected visible DOM text/attribute items for non-English characters."""
    compiled = [re.compile(p) for p in allow_patterns]
    findings: list[dict[str, Any]] = []
    for item in items:
        text = str(item.get("text", "")).strip()
        if not text or not NON_ENGLISH_RE.search(text):
            continue
        if any(rx.search(text) for rx in compiled):
            continue
        findings.append({
            "kind": item.get("kind", "text"),
            "tag": item.get("tag", ""),
            "attr": item.get("attr"),
            "text": text,
            "matches": NON_ENGLISH_RE.findall(text),
        })
    return findings


def find_non_english_in_page(
    page: Any,
    *,
    target_lang: str = "en",
    allow_lang_subtrees: bool = True,
    allow_patterns: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Evaluate visible DOM text and ARIA/tooltip attributes on a Playwright page."""
    items = page.evaluate(
        VISIBLE_DOM_COLLECTOR_JS,
        {"targetLang": target_lang, "allowLangSubtrees": allow_lang_subtrees},
    )
    return find_non_english_in_items(items, allow_patterns=allow_patterns)


def receipt_key(locator: str, payload: bytes | str, *, target_lang: str = "en") -> str:
    """Return a 64-char lowercase SHA-256 key compatible with CaChereCyCle BinaryCache."""
    raw = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
    h = hashlib.sha256()
    h.update(f"{target_lang}\0{locator}\0".encode("utf-8"))
    h.update(raw)
    return h.hexdigest()


def cached_non_english_check(
    page: Any,
    *,
    key: str,
    cache: Any,
    target_lang: str = "en",
    allow_lang_subtrees: bool = True,
    allow_patterns: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return verified cached findings from a BinaryCache-like store or evaluate the page."""
    if key in cache:
        return json.loads(bytes(cache[key]).decode("utf-8"))
    findings = find_non_english_in_page(
        page,
        target_lang=target_lang,
        allow_lang_subtrees=allow_lang_subtrees,
        allow_patterns=allow_patterns,
    )
    cache[key] = json.dumps(findings, ensure_ascii=False).encode("utf-8")
    return findings
