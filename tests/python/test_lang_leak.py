"""Browserless unit tests for btklib.lang_leak."""

import unittest

from btklib.lang_leak import (
    VISIBLE_DOM_COLLECTOR_JS,
    find_non_english_in_items,
    find_non_english_in_page,
)


class _FakePage:
    def __init__(self, items):
        self.items = items
        self.calls = []

    def evaluate(self, script, arg):
        self.calls.append((script, arg))
        return self.items


class LangLeakTests(unittest.TestCase):
    def test_detects_non_english_text_and_attrs(self) -> None:
        items = [
            {"kind": "text", "tag": "h1", "attr": None, "text": "Dashboard"},
            {"kind": "text", "tag": "p", "attr": None, "text": "残っている日本語"},
            {"kind": "attr", "tag": "button", "attr": "aria-label", "text": "設定を開く"},
            {"kind": "text", "tag": "span", "attr": None, "text": "Allowed（許可）"},
        ]
        findings = find_non_english_in_items(items, allow_patterns=(r"^Allowed（許可）$",))
        self.assertEqual(len(findings), 2)
        self.assertEqual(findings[0]["text"], "残っている日本語")
        self.assertEqual(findings[1]["attr"], "aria-label")

    def test_document_language_findings_bypass_text_filters(self) -> None:
        for observed in ("ja", ""):
            mismatch = {"kind": "document_lang", "tag": "html", "attr": "lang",
                        "text": observed, "matches": [], "expected": "en"}
            self.assertEqual(find_non_english_in_page(_FakePage([mismatch]),
                                                       allow_patterns=(r".*",)), [mismatch])

    def test_find_non_english_in_page_passes_target_lang(self) -> None:
        page = _FakePage([{"kind": "text", "tag": "p", "attr": None, "text": "未翻訳"}])
        findings = find_non_english_in_page(page, target_lang="en")
        self.assertEqual(len(findings), 1)
        self.assertEqual(page.calls[0][0], VISIBLE_DOM_COLLECTOR_JS)
        self.assertEqual(page.calls[0][1], {"targetLang": "en", "allowLangSubtrees": True})


if __name__ == "__main__":
    unittest.main()
