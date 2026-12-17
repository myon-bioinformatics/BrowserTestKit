"""Compare the results of the same Chromium scenario on two pages."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from difflib import unified_diff
from pprint import pformat
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page


class PageObservation(NamedTuple):
    result: object
    requests: tuple[str, ...]
    page_errors: tuple[str, ...]


def _observe(browser: Browser, url: str, exercise: Callable[[Page, str], object], label: str) -> PageObservation:
    requests: list[str] = []
    errors: list[str] = []
    with browser.new_context() as context:
        page = context.new_page()
        page.on("request", lambda request: requests.append(request.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            result = exercise(page, url)
        except Exception as error:
            error.add_note(f"While exercising the {label} page.")
            raise
        return PageObservation(result, tuple(requests), tuple(errors))


def compare_pages(reference_url: str, candidate_url: str, exercise: Callable[[Page, str], object], *,
                  browser: Browser | None = None) -> tuple[PageObservation, PageObservation]:
    """Run exercise(page, url) for each URL in an independent Chromium context.

    The callback can add initialization before navigation and should return plain
    values after waiting for its observations. Raise AssertionError on different
    return values. Return both observations for caller-specific request and error
    assertions. When browser is supplied, the caller owns its lifetime; each
    observation still owns and closes a fresh context, including on failure.
    Otherwise launch and close Chromium for this comparison as before.
    """
    with ExitStack() as stack:
        if browser is None:
            from playwright.sync_api import sync_playwright

            playwright = stack.enter_context(sync_playwright())
            browser = stack.enter_context(playwright.chromium.launch())
        reference = _observe(browser, reference_url, exercise, "reference")
        candidate = _observe(browser, candidate_url, exercise, "candidate")
    if reference.result != candidate.result:
        diff = "\n".join(unified_diff(
            pformat(reference.result).splitlines(), pformat(candidate.result).splitlines(),
            fromfile="reference", tofile="candidate", lineterm="",
        ))
        raise AssertionError(f"Page observations differ\n{diff}")
    return reference, candidate
