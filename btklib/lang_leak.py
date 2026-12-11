"""Observe live DOM locale items; BlueProbe owns text classification."""

from __future__ import annotations

from typing import Any

VISIBLE_DOM_COLLECTOR_JS = """(opts) => {
  const target = (opts && opts.targetLang ? String(opts.targetLang) : 'en').trim().toLowerCase().split('-')[0];
  const allowLangSubtrees = !opts || opts.allowLangSubtrees !== false;
  const skipTags = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'CODE', 'PRE']);
  const attrs = ['aria-label', 'title', 'placeholder', 'alt'];
  const items = [];
  const root = document.documentElement;
  if (!root) throw new Error('missing document element');
  const declared = (root.getAttribute('lang') || '').trim();
  items.push({kind: 'document_lang', tag: 'html', attr: 'lang', text: declared,
              expected: opts && opts.targetLang || 'en'});
  if (!declared || declared.toLowerCase().split('-')[0] !== target) return items;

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


def observe_locale_items(
    page: Any,
    *,
    target_lang: str = "en",
    allow_lang_subtrees: bool = True,
) -> list[dict[str, Any]]:
    """Observe the document language and in-scope live DOM text/attributes once.

    Pass these items directly to BlueProbe's locale.filter_items. A successful
    observation always includes the document language, even for an empty body.
    No text classification, verdict, or provider import occurs here.
    """
    if not isinstance(target_lang, str) or not target_lang.strip():
        raise ValueError("target_lang must be a nonblank string")
    if not isinstance(allow_lang_subtrees, bool):
        raise ValueError("allow_lang_subtrees must be Boolean")
    items = page.evaluate(
        VISIBLE_DOM_COLLECTOR_JS,
        {"targetLang": target_lang, "allowLangSubtrees": allow_lang_subtrees},
    )
    if not isinstance(items, list) or not items:
        raise ValueError("missing document language observation")
    document = items[0]
    if (not isinstance(document, dict) or document.get("kind") != "document_lang"
            or document.get("tag") != "html" or document.get("attr") != "lang"
            or not isinstance(document.get("text"), str)
            or document.get("expected") != target_lang):
        raise ValueError("invalid document language observation")
    return items
