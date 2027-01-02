import json

import pytest

from btklib import platform_adapter
from btklib.adapter_spec import adapter_url, build_adapter, build_adapter_set

BASE = "http://127.0.0.1:8000/examples/"
SPECS = {
    "demo-door": {
        "page": "door.html",
        "elements": ["#door h2", "#door [data-draw]"],
        "click": {"target": "#door [data-draw]", "observe": "#door",
                  "attribute": "data-draws", "before": "0", "after": "1"},
    },
    "demo-studio": {
        "page": "studio.html",
        "fragment": "tools-title",
        "elements": ["#tools-title", "#studio [data-tool]"],
        "click": {"target": "#studio [data-tool]", "observe": "#studio",
                  "attribute": "data-tool", "before": "select", "after": "stamp"},
    },
}


def test_adapter_url_joins_base_page_and_optional_fragment():
    assert adapter_url(SPECS["demo-door"], BASE) == BASE + "door.html"
    assert adapter_url(SPECS["demo-studio"], BASE) == BASE + "studio.html#tools-title"


def test_build_adapter_document_and_url_override():
    adapter = build_adapter("demo-studio", SPECS, base=BASE)
    assert adapter == {"schema": "btk-platform-adapter/1", "id": "demo-studio",
                       "url": BASE + "studio.html#tools-title",
                       "elements": SPECS["demo-studio"]["elements"],
                       "click": SPECS["demo-studio"]["click"]}
    assert build_adapter("demo-door", SPECS, base=BASE,
                         url="http://localhost:9/x.html")["url"] == "http://localhost:9/x.html"


def test_build_adapter_copies_elements_and_click():
    adapter = build_adapter("demo-door", SPECS, base=BASE)
    assert adapter["elements"] is not SPECS["demo-door"]["elements"]
    assert adapter["click"] is not SPECS["demo-door"]["click"]


def test_build_adapter_unknown_id_names_the_known_ids():
    with pytest.raises(ValueError, match="unknown adapter: 'flutter-home'; one of demo-door, demo-studio"):
        build_adapter("flutter-home", SPECS, base=BASE)


def test_build_adapter_set_round_trips_through_load_adapters(tmp_path):
    document = build_adapter_set(SPECS, base=BASE)
    assert document["schema"] == "btk-platform-adapters/1"
    assert list(document["adapters"]) == ["demo-door", "demo-studio"]
    path = tmp_path / "adapters.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert platform_adapter.load_adapters(path) == document["adapters"]
    single = tmp_path / "one.json"
    single.write_text(json.dumps(build_adapter("demo-door", SPECS, base=BASE)), encoding="utf-8")
    assert platform_adapter.load_adapter(single) == document["adapters"]["demo-door"]
