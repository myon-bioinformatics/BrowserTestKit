"""Shared helpers for Python BrowserTestKit tests."""
from __future__ import annotations

import btk


def have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False
