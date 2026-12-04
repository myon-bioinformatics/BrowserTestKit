# Real CLI GIF for Pages guides

The common BrowserTestKit command `btklib/guide_cli_capture.py` runs **the repository's real CLI** before recording a browser GIF. It does not simulate a shell or invent the program's output. It uses:

- **CPython** for Python entry scripts and `python -S -m btklib.<module>`, or the **parent's existing `njs_launch.py`** for Node scripts (pass its checked-out path via `--njs-launch`).
- **PySaiyanWeBoo `page_document`** for terminal-themed presentation. There is no second HTML/CSS renderer.
- **BrowserTestKit `evidence_gif.py`** for Chromium screenshots and PSWB's browser GIF encoder. Existing `--max-frames`, canvas and output receipts remain authoritative.

The script refuses shell strings, external entry paths, nonzero exit status, wrong expected stdout, and output over 128 KiB. It enforces a timeout and writes the exact captured stdout, stderr, command arguments, source SHA-256 and exit status in a `-cli.json` receipt. All demonstration programs run on the CI runner: **the GIF is a recording of actual CLI output, not an interactive Pyodide session**. Do not publish sensitive output. Use offline, harmless commands; never run network-dependent installation steps or an untrusted script in a privileged CI context.

## Verify and record

```sh
uv run --locked python -m btklib.guide_cli_capture \
  --root . --plan docs/guide-cli-demo.json \
  --out docs/evidence/cli.gif --prepare-only

uv run --locked --group browser python -m btklib.guide_cli_capture \
  --root . --plan docs/guide-cli-demo.json \
  --out docs/evidence/cli.gif
```

The first invocation executes the real CLI and checks the assertions without starting Chromium. The second also produces `cli.gif`, the standard `cli.json` BrowserTestKit GIF receipt, and the separate `cli-cli.json` executable-output receipt. GIF sizes are 720 × 512 (480 content + 32 caption), all multiples of eight.

Use a JSON plan with `schema: btk-guide-cli-demo/1` and 1–12 steps. Each step has a `label`, `argv` array starting with `python` or `node`, and a nonempty `expect_stdout_contains`; the step must exit 0. For Node, provide a real checkout of the parent's `njs_launch.py`, not a copied launcher.

The Page guide can include the generated GIF through its existing `guide_assets` and `image` blocks. Run the capture separately before rendering the guide, or keep the result in an artifact until reviewed. Keep the recording out of any cache-reuse success path until input SHA **and CLI execution receipt** have been validated. The parent's #465 guide cache already invalidates on tracked input changes; it does not automatically execute the recorder.

## Scope

This first implementation targets faithful **CI recordings** with the current PSWB + BrowserTestKit pipeline. Pyodide Worker interactive demos are a separate browser runtime path; this capture tool does not pretend to execute Node native APIs inside Pyodide or ship a shell service in public Pages.
