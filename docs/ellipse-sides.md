# Inscribed ellipse side contacts

`btklib/ellipse_sides.py` builds the ellipse inscribed in a measured box. The centre is the box centroid. Equal radii make a circle. Each of the four sides touches that circumference at one midpoint. The four corners lie outside the ellipse and are not the acceptance points.

Each side is then probed at an integer CSS pixel inset from that contact, toward the centre. The default inset is 1 px so the probe stays on the target rather than on the exclusive outer edge. A pass requires all four probes to hit the target. A miss records the side, the point, the viewport and the blocker.

## Commands

```sh
python -S -m btklib.ellipse_sides geom --box 40,40,160,100
python -m btklib.ellipse_sides check fixtures/ellipse_sides.html --selector '#open'
python -m btklib.ellipse_sides check fixtures/ellipse_sides.html --selector '#blocked'
```

Schema: `btk-ellipse-sides/1`.
