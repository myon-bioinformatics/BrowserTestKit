# image_diff.py

Compare two screenshots (`PATH` or `ZIP::member`) and print one line: size, changed pixels, bbox, max channel delta.

Canonical implementation lives in this repository (`btklib/image_diff.py`). Python 3.12+ is required. PNG decoding and pixel comparison use the vendored `pillow_min.py` from the parent repository's [tools/stdlib_min/](https://github.com/myon-bioinformatics/myon-bioinformatics/tree/main/tools/stdlib_min) (moved there from Ironmate; recorded in `vendor.lock.json`); no third-party Python packages are needed.

```bash
python -m btklib.image_diff a.png b.png [--clip X,Y,W,H] [--viewport-width CSS_PX] [--tolerance N]
```

The installed distribution includes the same pinned backend and its Ironmate
license as wheel data. After `uv pip install .` (inside an active virtual environment, e.g. after `uv venv`), run
`python -m btklib.image_diff a.png b.png` from any directory. No Pillow install is needed.
Built-wheel tests install into isolated `--target` and `--prefix` directories and
compare real PNGs with site packages disabled, checking the golden stdout and
exit codes as well as the packaged backend and license bytes.

Exit `0` = identical within tolerance, `1` = differs, `2` = input error or missing vendored backend.

See also [screenshot-evidence.md](screenshot-evidence.md) for how this fits next to `btk.py check-png` and receipt validators.



## Dark foreground overlap for sparse forms and diagrams

```bash
python -S -m btklib.image_diff original.png printed.png --dark-threshold 128 --min-iou 0.99
```

Use this when white background would dominate ordinary pixel agreement. The comparison uses encoded
RGB intensity strictly below the threshold (1–255), compositing transparent pixels over white.
Equal RGBA pixels are classified once, and a shared white background is excluded from both denominators.
It reports foreground counts, intersections, union, IoU, directional coverage, and bounding boxes
(relative to the compared crop). Equal positive image sizes are required; there is no rescaling.
Both empty, reference empty, and candidate empty are distinct results; all fail CLI acceptance even
with minimum IoU zero. Undefined ratios are `None`. Exit 0 requires observed foreground in both
images and IoU at least the specified minimum (default 1); exit 1 is a failed comparison, exit 2
is an invalid request. `--clip` remains available; `--tolerance` and `--compose` are separate modes.
This is raster evidence, not a PDF parser, and does not establish text accuracy or interaction.
The same API is `dark_foreground_overlap(reference, candidate, threshold=128)`.


## 前/後の横並べ（`--compose`）

2枚の静止画を左右に並べ、同じ位置（既定は左上）にラベルを付けた SVG を書きます。既定のラベルは「前」と「後」で、`--left-label` / `--right-label` で変えられます（例: on / off）。画像の大きさはそのまま（拡大縮小なし）で、高さが違うときは上揃えです。

これはピクセル差分の数値（changed / bbox / max delta）とは別の機能です。比較の `--clip` / `--viewport-width` / `--tolerance` とは同時に使いません。app_comparison の多環境シート（ページ×環境の格子）や、PSWB のキャプチャ用オーバーレイがページ内に出す最大4枚の 2×2 とも違います。ここはちょうど2枚の証跡を横に並べ、各パネルに同じ位置の短いラベルを付けるだけです。

```bash
python -S -m btklib.image_diff --compose before-after.svg before.png after.png
python -S -m btklib.image_diff --compose on-off.svg a.png b.png --left-label on --right-label off --label-at bottom-right
```

出力は SVG です。各パネルは PNG の data URI として埋め、ラベルは Meiryo の不透明なピルです。vendored の `pillow_min` には文字を画像へ焼き込むフォントの仕組みが無いため、合成結果は SVG にします。 ラベルに制御文字が含まれるとき、XML 1.0 の Char の範囲外の文字（U+FFFE やサロゲートなど）が含まれるとき、またはピルがパネルに収まらないとき（隣の画像にはみ出すとき）は ValueError にします。文字幅の見積もりは、実測より短くならないように、字の種類ごとの安全側の上限で取ります。幅 0 の文字（Mn / Me / Cf、ZWJ、異体字セレクタ）は 0、半角カナ（East Asian Width H）は 0.6em、絵文字・記号は 1.3em、その他の全角は 1.1em です。英字は、I / i / l / j と狭い記号（. , ' : ;）と空白が 0.4em、- と / が 0.42em、括弧や ! が 0.46em、f / t / r が 0.5em、J と引用符・*・?・_・バックスラッシュ・| が 0.62em、バッククォートが 0.63em、そのほかの小文字が 0.72em、そのほかの大文字が 0.85em、数字が 0.70em、m / w / M / W が 1.13em、そのほかの記号が 1.1em です。CI が測るのは Noto Sans CJK JP だけです。DejaVu Sans Bold と Noto Sans Bold は手元での測定です。絵文字の並び（肌の色、国旗、キーキャップ、ZWJ）は、一番広くなる場合で見積もります（幅が 0 でない絵文字は 1 つ分として数え、キーキャップは 1 つの絵文字幅にします）。`textLength` は使わず、文字は本来の形のまま、`text-anchor="middle"` でピルの中央に置きます。ピルがパネルに収まらないときは、これまでどおり ValueError です。

## Shared intensity-wave observation

For repeated observations of the same decoded image, take one immutable
row-major snapshot and reuse it:

```python
from btklib.image_diff import LumaWave, scanline_wave, region_projection_waves
from btklib.xray_tomography import multi_angle_projections

wave = LumaWave(image)
line = scanline_wave(wave, axis="x")
region = region_projection_waves(wave, bins=32)
angles = multi_angle_projections(wave, bins=32)
```

The snapshot retains image dimensions and unrounded weighted **encoded RGB**
intensity, ignoring alpha as in the existing projection functions. Subsequent
observations reuse the snapshot even if the original image object changes.
Take a new snapshot for a new capture. This is not WCAG relative luminance
(linear-light sRGB), physical brightness, or a proof of exact RGBA equality.
Multi-angle projections continue to distinguish unobserved bins from zero.
Use the existing `compare()` for exact or tolerance-based pixel comparison.
For a single scanline or small region, passing the image directly avoids
calculating intensity for unused pixels; a shared full snapshot trades
storage for reduced repeated calculations.

The regression fixture checks 21 RGB intensity evaluations with independent
observations versus six for the same five observations sharing a 3×2 snapshot;
this is an invocation-count contract, not a wall-clock speedup measurement.
No new image or signal-processing dependency is introduced.

## Regression tests

Install test dependencies (`uv run --locked`) and run:

```bash
uv run --locked pytest tests/python/test_evidence.py
```

Golden stdout lines and PNG inputs live under `tests/fixtures/image_diff/` so regressions do not depend on Pillow. The missing-backend exit-2 diagnostic is tested by pointing `image_diff` at a non-existent vendored copy.

Downstream consumers (for example Flutter) may vendor a fixed copy of `btklib/image_diff.py` with provenance metadata. That adoption path does not enroll the script in `vendor.lock.json`; update vendored copies from reviewed merges of this repository.
