from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from btklib.browser_parity import compare_pages
from btklib.evidence_gif import serve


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

    with serve(tmp_path) as origin:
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
