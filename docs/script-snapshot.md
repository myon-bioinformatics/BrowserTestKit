# Rendered script snapshot

`btklib/script_snapshot.py` records `document.scripts` after Chromium runs the page.

Source HTML script counts, inline bytes and repeated `src` values come from BlueProbe `scripts.observe`. BrowserTestKit does not re-parse the source for those facts. A script that JavaScript inserts shows up as `added_after_script`.

This is an observation, not a unused-script verdict.

```sh
python -m btklib.script_snapshot rendered fixtures/script_snapshot.html
python -m btklib.script_snapshot page fixtures/script_snapshot.html --blueprobe /path/to/blueprobe.py
```

Schema: `btk-script-snapshot/1`.
