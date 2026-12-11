"""Browserless unit tests for btklib.lang_leak."""

import unittest

from btklib.lang_leak import VISIBLE_DOM_COLLECTOR_JS, observe_locale_items


class _FakePage:
    def __init__(self, items):
        self.items = items
        self.calls = []

    def evaluate(self, script, arg):
        self.calls.append((script, arg))
        return self.items


class LangLeakTests(unittest.TestCase):
    def test_observes_once_without_classifying_or_dropping_items(self) -> None:
        items = [
            {"kind": "document_lang", "tag": "html", "attr": "lang", "text": "en", "expected": "en"},
            {"kind": "text", "tag": "h1", "attr": None, "text": "Dashboard"},
            {"kind": "text", "tag": "p", "attr": None, "text": "未翻訳"},
        ]
        page = _FakePage(items)
        self.assertEqual(observe_locale_items(page), items)
        self.assertEqual(page.calls, [(VISIBLE_DOM_COLLECTOR_JS,
                                      {"targetLang": "en", "allowLangSubtrees": True})])

    def test_missing_or_mismatched_observation_is_not_clean(self) -> None:
        document = {"kind": "document_lang", "tag": "html", "attr": "lang", "text": "en", "expected": "en"}
        for items in (None, [], {}, [None], [{"kind": "text"}], [{**document, "expected": "ja"}]):
            with self.subTest(items=items), self.assertRaisesRegex(ValueError, "document language observation"):
                observe_locale_items(_FakePage(items))

    def test_invalid_options_do_not_execute_browser(self) -> None:
        for options in ({"target_lang": ""}, {"target_lang": None}, {"allow_lang_subtrees": 1}):
            page = _FakePage([])
            with self.subTest(options=options), self.assertRaises(ValueError):
                observe_locale_items(page, **options)
            self.assertEqual(page.calls, [])


if __name__ == "__main__":
    unittest.main()
