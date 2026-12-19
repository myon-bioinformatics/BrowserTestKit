# Measure tools (ruler, set square, compass, color trace)

`btklib/measure_tools.py` puts measuring instruments on a real page so a region can be read in CSS pixels. Design is incidental: the overlay draws ticks, a triangle and a circle, and a translucent sheet. Geometry stays separate from acceptance. A ratio or a length does not prove clickability.

## Instruments

| Tool | Placement | Reading |
| --- | --- | --- |
| 📏 ruler | origin, length, angle | length, `dx`, `dy`, angle |
| 📐 set square | right-angle origin, leg, angle; `45` is 45-45-90, `30` is 30-60-90 | both legs and the hypotenuse |
| 🧭 compass | center and radius | radius, diameter, circumference |
| 🎯 color trace | seed pixel on a screenshot, optional channel tolerance | connected area and bbox |

Drag an instrument to move it. Drag a ruler end, a square corner, or the compass rim to resize or rotate. `〄` lowers overlay opacity so the page shows through. `〠` lets clicks reach the page under the sheet. Color trace needs a screenshot: `open` captures one after navigation; `html --shot` embeds a PNG. `open` captures the page before the overlay is mounted, so tracing reads page pixels rather than the instruments. Overlay clicks use channel tolerance 8 so antialiased edges stay in the region, and the last trace bbox is outlined. `記録` prints the snapshot; headed `open` keeps the window until it is closed.

Missing or zero-area boxes leave IoU unset. `trace --target-box` reuses `rectangle_agreement` from `btklib.platform_adapter`.

## Commands

```sh
python -S -m btklib.measure_tools reading --kind ruler --x 10 --y 20 --length 160 --angle 0
python -S -m btklib.measure_tools html fixtures/measure_regions.html --out /tmp/measure.html
python -S -m btklib.measure_tools trace shot.png --at 50,70 --target-box 40,60,120,40
python -m btklib.measure_tools open fixtures/measure_regions.html --size 800x600 --place ruler --place square --dump
python -m btklib.measure_tools open fixtures/measure_regions.html --headed --hold
python -m btklib.measure_tools pdf fixtures/measure_regions.html --out /tmp/measure.pdf
```

`open --headed --hold` keeps Chromium open so the instruments can be dragged on the live UI. Press 記録 to write the snapshot. `html` is the same overlay on a same-origin iframe lab page.

Schema: `btk-measure-tools/1`.
