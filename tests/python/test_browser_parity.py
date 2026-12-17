from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from btklib.browser_parity import compare_pages
from btk import serve_static


@pytest.mark.browser
def test_browser_parity_isolates_storage_and_records_each_pages_events(tmp_path):
    for name in ("inline", "hosted"):
        (tmp_path / f"{name}.html").write_text(
            '<main>Result</main><script src="/helper.js"></script>', encoding="utf-8",
        )
    (tmp_path / "helper.js").write_text('throw new Error("observed fixture error");', encoding="utf-8")

    def exercise(page, url):
        page.goto(url)
        return page.evaluate("""() => {
            const previous = localStorage.getItem("parity");
            localStorage.setItem("parity", "written");
            return {previous, text: document.querySelector("main").textContent};
        }""")

    with serve_static(tmp_path) as origin:
        reference, candidate = compare_pages(f"{origin}/inline.html", f"{origin}/hosted.html", exercise)
        assert reference.requests == (f"{origin}/inline.html", f"{origin}/helper.js")
        assert candidate.requests == (f"{origin}/hosted.html", f"{origin}/helper.js")
    assert reference.result == candidate.result == {"previous": None, "text": "Result"}
    assert reference.page_errors == candidate.page_errors == ("observed fixture error",)


@pytest.mark.browser
def test_browser_parity_reports_the_observable_difference():
    def exercise(page, url):
        page.goto(url)
        return page.locator("main").inner_text()

    with pytest.raises(AssertionError) as failure:
        compare_pages("data:text/html,<main>before</main>", "data:text/html,<main>after</main>", exercise)
    message = str(failure.value)
    assert "--- reference" in message and "+++ candidate" in message
    assert "-'before'" in message and "+'after'" in message


@pytest.mark.browser
def test_browser_parity_reuses_caller_browser_without_sharing_contexts(tmp_path):
    from playwright.sync_api import sync_playwright

    for name in ("inline", "hosted"):
        (tmp_path / f"{name}.html").write_text(
            '<main>Result</main><script src="/helper.js"></script>', encoding="utf-8",
        )
    (tmp_path / "helper.js").write_text('throw new Error("observed fixture error");', encoding="utf-8")
    visits = []

    def exercise(page, url):
        visits.append(url)
        page.goto(url)
        return page.evaluate("""() => {
            const previous = [localStorage.getItem("parity"), sessionStorage.getItem("parity"), document.cookie];
            localStorage.setItem("parity", "written");
            sessionStorage.setItem("parity", "written");
            document.cookie = "parity=written; path=/";
            return {previous, text: document.querySelector("main").textContent};
        }""")

    with serve_static(tmp_path) as origin:
        urls = (f"{origin}/inline.html", f"{origin}/hosted.html")
        independent = compare_pages(*urls, exercise)
        assert independent[0].result == independent[1].result == {"previous": [None, None, ""], "text": "Result"}
        assert visits == list(urls)
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            with browser.new_context() as unrelated:
                # Caller-owned contexts are not closed by the comparison.
                sentinel = unrelated.new_page()
                sentinel.goto(urls[0])
                sentinel.evaluate('localStorage.setItem("parity", "sentinel")')
                assert compare_pages(*urls, exercise, browser=browser) == independent
                assert compare_pages(*reversed(urls), exercise, browser=browser) == tuple(reversed(independent))
                assert visits == [*urls, *urls, *reversed(urls)]
                assert browser.contexts == [unrelated]

                for failing_url, label in zip(urls, ("reference", "candidate"), strict=True):
                    def fail(page, url):
                        result = exercise(page, url)
                        if url == failing_url:
                            raise ValueError("intentional failure")
                        return result

                    with pytest.raises(ValueError, match="intentional failure") as failure:
                        compare_pages(*urls, fail, browser=browser)
                    assert failure.value.__notes__ == [f"While exercising the {label} page."]
                    assert browser.is_connected() and browser.contexts == [unrelated]

                with pytest.raises(AssertionError, match="Page observations differ"):
                    compare_pages(*urls, lambda page, url: url, browser=browser)
                assert browser.is_connected() and browser.contexts == [unrelated]
                assert sentinel.evaluate('localStorage.getItem("parity")') == "sentinel"
                assert compare_pages(*urls, exercise, browser=browser) == independent
            assert browser.is_connected() and browser.contexts == []
