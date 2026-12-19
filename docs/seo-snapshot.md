# Rendered SEO snapshot

`btklib/seo_snapshot.py` records the fields a crawler-oriented check usually needs **after** the browser has run the page scripts, then compares them with the source HTML.

This is not a ranking score. A changed title or a missing `alt` is an observation.

## Fields

| Field | Source HTML | Rendered page |
| --- | --- | --- |
| `title`, `description`, `canonical`, `robots`, `lang`, `meta_viewport` | first tags in the file or response | live DOM |
| `h1`, `hreflang`, JSON-LD `@type` | same | same, after scripts |
| images without `alt`, links without `href` | same | same |
| HTTP status, `X-Robots-Tag` | fetch status when available | Chromium document response |

`changed` lists compare keys whose source and rendered values differ. JavaScript that rewrites `document.title` or injects a description shows up there.

## Commands

```sh
python -S -m btklib.seo_snapshot source fixtures/seo_snapshot.html
python -m btklib.seo_snapshot page fixtures/seo_snapshot.html --size 800x600
```

Schema: `btk-seo-snapshot/1`.
