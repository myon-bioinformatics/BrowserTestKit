"""Build ``btk-platform-adapter/1`` documents from app-owned page specs.

BrowserTestKit owns the adapter schema (``btklib.platform_adapter`` reads and
validates it), so the generic construction from a spec table lives here too:
a consumer keeps only what is app-owned -- its page names, selectors and the
one click postcondition per page -- as a mapping of adapter id to
``{"page", "elements", "click"}`` (plus an optional ``"fragment"``), and this
module turns one entry, or the whole table, into the adapter document.
Nothing here validates selectors or postconditions; ``load_adapters`` does
that when BrowserTestKit reads the document back. Standard library only, so
a consumer that prints adapters without BrowserTestKit installed can vendor
this file unchanged (PySaiyanWeBoo does, as ``pswlib/adapter_spec.py``).
"""

from __future__ import annotations

from typing import Any, Mapping


def adapter_url(spec: Mapping[str, Any], base: str) -> str:
    """The page address for an adapter spec: ``base`` + the page, then ``#fragment`` when the spec opens at an anchor (so everything it checks is on the first screen)."""
    return base + spec["page"] + ("#" + spec["fragment"] if spec.get("fragment") else "")


def build_adapter(adapter_id: str, specs: Mapping[str, Mapping[str, Any]], *, base: str,
                  url: str | None = None) -> dict[str, Any]:
    """The ``btk-platform-adapter/1`` document for ``adapter_id`` in ``specs``; ``url`` replaces the default address (``base`` + the spec's page).

    ``elements`` and ``click`` are copied, so a caller cannot change the spec
    table through the returned document. An unknown id raises ``ValueError``
    naming the known ids."""
    try:
        spec = specs[adapter_id]
    except KeyError:
        raise ValueError(f"unknown adapter: {adapter_id!r}; one of {', '.join(sorted(specs))}") from None
    return {"schema": "btk-platform-adapter/1", "id": adapter_id,
            "url": url or adapter_url(spec, base),
            "elements": list(spec["elements"]), "click": dict(spec["click"])}


def build_adapter_set(specs: Mapping[str, Mapping[str, Any]], *, base: str) -> dict[str, Any]:
    """The ``btk-platform-adapters/1`` set document for a whole spec table, adapters in id order.

    Each entry is the full single-adapter document ``build_adapter`` returns,
    which ``load_adapters`` resolves back to the same adapter."""
    return {"schema": "btk-platform-adapters/1",
            "adapters": {name: build_adapter(name, specs, base=base) for name in sorted(specs)}}
