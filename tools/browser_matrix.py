"""Screenshots of the same pages in many browsers -> one comparison sheet, tiles and a report.

Transferred from Ironmate's ``browser_matrix.py`` so BrowserTestKit owns the
cross-browser screenshot matrix, tiling, and RGB MAE/RMSE tile comparison
directly using its vendored ``pillow_min`` (stdlib only).

Reads a browser-test-kit ``platform-apps`` result tree (any depth), where each
screenshot sits at ``.../<page>/<OS>-<browser>-<profile>/<shot>.png``, and writes:

- ``sheet.png``: rows = pages, columns = environments, one tile each (empty = gray);
- ``tiles/<page>/<env>.png`` and ``index.html``: the same grid with labels;
- ``report.json`` (``btk-browser-matrix/1``): source path, SHA-256 and size per
  cell, plus the tile difference from the reference environment.

Tiles are area-sampled to a common width and cropped or padded (white) to a common
height, because device pixel ratios differ (iPhone 3x, Pixel 2.625x). Tile size and gap
default to 8 px multiples, like browser-test-kit's default width grid; any size in
range works when another value fits the question better (``--tile``, ``--gap``). The difference
is RGB MAE/RMSE between tiles, a screen-level hint for "this engine draws the page
differently", not a pixel-exact regression gate. Standard library only.

    python -S tools/browser_matrix.py app-results --out matrix [--shot width-384] [--reference Linux-chromium-desktop]
    # -o and --output are the same flag as --out.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import html
import importlib.util
import io
import json
import math
import re
import struct
import sys
import zlib
from pathlib import Path

SCHEMA = 'btk-browser-matrix/1'
MAX_INPUT_BYTES = 32 * 1024 * 1024
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,80}')
GAP, BACKGROUND, EMPTY = 8, (255, 255, 255, 255), (224, 224, 224, 255)
_PNG_SIG = b'\x89PNG\r\n\x1a\n'

_PILLOW_MIN = Path(__file__).resolve().parent.parent / 'vendor' / 'pillow_min' / 'pillow_min.py'
_IMAGE_BACKEND = None


def _installed_backend_path() -> Path:
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        installed = distribution('browser-test-kit-tools')
    except PackageNotFoundError:
        return _PILLOW_MIN
    for entry in installed.files or ():
        if entry.as_posix().endswith('share/browser-test-kit/pillow_min/pillow_min.py'):
            candidate = Path(installed.locate_file(entry))
            if candidate.is_file():
                return candidate
    target = Path(__file__).resolve().parent / 'share/browser-test-kit/pillow_min/pillow_min.py'
    return target if target.is_file() else _PILLOW_MIN


def _load_pillow_min():
    global _IMAGE_BACKEND
    if _IMAGE_BACKEND is not None:
        return _IMAGE_BACKEND
    path = _PILLOW_MIN if _PILLOW_MIN.is_file() else _installed_backend_path()
    if not path.is_file():
        raise ValueError('vendored pillow_min.py is missing (see vendor.lock.json)')
    spec = importlib.util.spec_from_file_location('btk_browser_matrix_pillow_min', path)
    if spec is None or spec.loader is None:
        raise ValueError(f'cannot load pillow_min from {path}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _IMAGE_BACKEND = module
    return module


def decode_png(data: bytes, *, max_pixels: int = 4096 * 4096) -> tuple[int, int, list[bytes]]:
    """Decode a PNG byte payload into ``(width, height, rows)`` of RGBA scanlines."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 24 or data[:8] != _PNG_SIG:
        raise ValueError('unrecognized image format (expected PNG)')
    if data[12:16] != b'IHDR':
        raise ValueError('invalid PNG header (missing IHDR)')
    width, height = struct.unpack('>II', data[16:24])
    if width < 1 or height < 1 or width * height > max_pixels:
        raise ValueError(f'PNG dimensions {width}x{height} exceed allowed pixel limit ({max_pixels})')
    backend = _load_pillow_min()
    try:
        image = backend.Image.open(io.BytesIO(data)).convert('RGBA')
    except Exception as exc:
        raise ValueError(f'failed to decode PNG: {exc}') from exc
    rgba = image.tobytes()
    stride = width * 4
    rows = [rgba[y * stride:(y + 1) * stride] for y in range(height)]
    return width, height, rows


def metrics(reference, candidate, background=(255, 255, 255)):
    """RGB MAE/RMSE after compositing on the stated background; alpha separate."""
    if reference[0] != candidate[0] or reference[1] != candidate[1]:
        raise ValueError('images must have identical dimensions')
    if reference[0] < 1 or reference[1] < 1:
        raise ValueError('images must be nonempty')
    if len(background) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in background):
        raise ValueError('background needs three integer bytes')
    a, b = reference[2], candidate[2]
    absolute = squared = alpha_error = exact = 0
    for i in range(0, len(a), 4):
        exact += a[i:i + 4] == b[i:i + 4]
        alpha_error += abs(a[i + 3] - b[i + 3])
        for c in range(3):
            av = (a[i + c] * a[i + 3] + background[c] * (255 - a[i + 3]) + 127) // 255
            bv = (b[i + c] * b[i + 3] + background[c] * (255 - b[i + 3]) + 127) // 255
            d = av - bv
            absolute += abs(d)
            squared += d * d
    count = reference[0] * reference[1]
    return {'rgb_mae': absolute / (count * 3), 'rgb_rmse': math.sqrt(squared / (count * 3)),
            'alpha_mae': alpha_error / count, 'exact_rgba_pixels': exact, 'pixels': count}


def browser_matrix_html(report: dict) -> str:
    """Render the self-contained matrix viewer HTML (uses PySaiyanWeBoo when installed)."""
    try:
        import pysaiyanweboo as ui
        if hasattr(ui, 'browser_matrix_html'):
            return ui.browser_matrix_html(report)
    except ImportError:
        pass
    esc = html.escape
    head = ''.join(f'<th scope="col">{esc(e)}</th>' for e in report['envs'])
    cells = {(c['page'], c['env']): c for c in report['cells']}
    body = []
    for page in report['pages']:
        row = [f'<th scope="row">{esc(page)}</th>']
        for env in report['envs']:
            cell = cells.get((page, env))
            if cell is None:
                row.append('<td class="missing">no screenshot</td>')
                continue
            diff = cell['difference']
            note = 'reference' if env == report['reference'] else (
                'no reference' if diff is None else f"MAE {diff['rgb_mae']:.1f}")
            row.append(
                f'<td><img src="tiles/{esc(page)}/{esc(env)}.png" alt="{esc(page)} on '
                f'{esc(env)}" width="{report["tile"]["width"]}"><br>{note}<br>'
                f'{cell["width"]}x{cell["height"]}</td>'
            )
        body.append('<tr>' + ''.join(row) + '</tr>')
    return (
        '<!doctype html><meta charset="utf-8"><title>Browser matrix</title><style>'
        'body{font:13px system-ui,sans-serif;margin:16px}table{border-collapse:collapse}'
        'th,td{border:1px solid #ccc;padding:4px;vertical-align:top;text-align:center}'
        '.missing{background:#eee;color:#666}</style>'
        f'<p>Reference: {esc(report["reference"])}. Differences are tile-level hints.</p>'
        f'<table><tr><th></th>{head}</tr>{"".join(body)}</table>\n'
    )


def find_shots(root, shot='width-384', *, pages=('*',), environments=('*',),
               exclude_pages=(), exclude_environments=()):
    """Selected ``{(page, env): path}``; page/env globs are case-sensitive ORs.

    The page and environment groups intersect. Filtering precedes duplicate
    detection; excluded screenshots do not affect the selected comparison.
    """
    if not _NAME.fullmatch(shot):
        raise ValueError('shot must be a plain file stem such as width-384')
    if isinstance(pages, str) or isinstance(environments, str):
        raise TypeError('pages and environments must be sequences')
    if isinstance(exclude_pages, str) or isinstance(exclude_environments, str):
        raise TypeError('exclude_pages and exclude_environments must be sequences')
    pages, environments = tuple(pages), tuple(environments)
    exclude_pages, exclude_environments = tuple(exclude_pages), tuple(exclude_environments)
    if any(not isinstance(rule, str) or not rule for rule in pages + environments):
        raise ValueError('page/environment patterns must be non-empty strings')
    if any(not isinstance(rule, str) or not rule for rule in exclude_pages + exclude_environments):
        raise ValueError('exclude_pages/exclude_environments patterns must be non-empty strings')
    if not Path(root).is_dir():
        raise ValueError('screenshot root must be a directory')
    found = {}
    for path in sorted(Path(root).rglob(shot + '.png')):
        page, env = path.parent.parent.name, path.parent.name
        if not (_NAME.fullmatch(page) and _NAME.fullmatch(env)) or path.is_symlink() or not path.is_file():
            continue
        if not any(fnmatch.fnmatchcase(page, rule) for rule in pages):
            continue
        if not any(fnmatch.fnmatchcase(env, rule) for rule in environments):
            continue
        if any(fnmatch.fnmatchcase(page, rule) for rule in exclude_pages) or \
                any(fnmatch.fnmatchcase(env, rule) for rule in exclude_environments):
            continue
        if (page, env) in found:
            raise ValueError(f'two screenshots for {page} / {env}: {found[page, env]} and {path}')
        found[page, env] = path
    return found


def tile(width, height, rows, tile_w, tile_h):
    """Area-sample to ``tile_w`` wide (aspect kept), then crop/pad to ``tile_h`` (white)."""
    scaled_h = max(1, round(height * tile_w / width))
    out = bytearray(bytes(BACKGROUND) * (tile_w * tile_h))
    for ty in range(min(tile_h, scaled_h)):
        y0, y1 = ty * height // scaled_h, max(ty * height // scaled_h + 1, (ty + 1) * height // scaled_h)
        ys = range(y0, y1, max(1, (y1 - y0) // 4))  # at most ~4 rows per tile pixel
        for tx in range(tile_w):
            x0, x1 = tx * width // tile_w, max(tx * width // tile_w + 1, (tx + 1) * width // tile_w)
            xs = range(x0, x1, max(1, (x1 - x0) // 4))
            total, n = [0, 0, 0, 0], 0
            for y in ys:
                row = rows[y]
                for x in xs:
                    i = x * 4
                    for c in range(4):
                        total[c] += row[i + c]
                    n += 1
            o = (ty * tile_w + tx) * 4
            out[o:o + 4] = bytes((v + n // 2) // n for v in total)
    return tile_w, tile_h, bytes(out)


def encode_png(width, height, rgba):
    """8-bit RGBA PNG (filter 0); deterministic for the same pixels."""
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xFFFFFFFF)
    stride = width * 4
    raw = b''.join(b'\x00' + rgba[y * stride:(y + 1) * stride] for y in range(height))
    return (_PNG_SIG + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


def _blank(width, height, color):
    return width, height, bytes(color) * (width * height)


def build(shots, *, tile_w=160, tile_h=320, reference=None, expected_pages=(), expected_envs=(), gap=GAP):
    """(report, sheet image, {(page, env): tile image}) from ``find_shots`` output."""
    if type(tile_w) is not int or type(tile_h) is not int or not (16 <= tile_w <= 640 and 16 <= tile_h <= 1280):
        raise ValueError('tile size must be within 16..640 x 16..1280 pixels')
    if type(gap) is not int or not 0 <= gap <= 64:
        raise ValueError('gap must be an integer from 0 to 64 pixels')
    if not shots:
        raise ValueError('no screenshots found')
    pages = sorted({p for p, _ in shots} | set(expected_pages))
    captured_envs = {e for _, e in shots}
    envs = sorted(captured_envs | set(expected_envs))
    if any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in pages + envs):
        raise ValueError('page and environment names must be plain path components')
    if reference is None:
        reference = 'Linux-chromium-desktop' if 'Linux-chromium-desktop' in captured_envs else sorted(captured_envs)[0]
    elif reference not in captured_envs:
        raise ValueError(f'reference environment {reference!r} has no screenshots')
    tiles, cells = {}, []
    for (page, env), path in sorted(shots.items()):
        with Path(path).open('rb') as stream:
            data = stream.read(MAX_INPUT_BYTES + 1)
        if len(data) > MAX_INPUT_BYTES:
            raise ValueError(f'{path}: larger than 32MiB')
        width, height, rows = decode_png(data, max_pixels=4096 * 4096)
        tiles[page, env] = tile(width, height, rows, tile_w, tile_h)
        cells.append({'page': page, 'env': env, 'source': str(path), 'sha256': hashlib.sha256(data).hexdigest(),
                      'width': width, 'height': height,
                      'fit': {'scaled_height': max(1, round(height * tile_w / width)),
                              'cropped_rows': max(0, round(height * tile_w / width) - tile_h),
                              'padded_rows': max(0, tile_h - max(1, round(height * tile_w / width)))}})
    for cell in cells:
        base = tiles.get((cell['page'], reference))
        cell['difference'] = None if base is None else {
            k: round(v, 3) if isinstance(v, float) else v
            for k, v in metrics(base, tiles[cell['page'], cell['env']]).items()}
    sheet_w = len(envs) * tile_w + (len(envs) + 1) * gap
    sheet_h = len(pages) * tile_h + (len(pages) + 1) * gap
    sheet = bytearray(bytes(BACKGROUND) * (sheet_w * sheet_h))
    empty = _blank(tile_w, tile_h, EMPTY)
    for r, page in enumerate(pages):
        for c, env in enumerate(envs):
            _, _, rgba = tiles.get((page, env), empty)
            left, top = gap + c * (tile_w + gap), gap + r * (tile_h + gap)
            for y in range(tile_h):
                o = ((top + y) * sheet_w + left) * 4
                sheet[o:o + tile_w * 4] = rgba[y * tile_w * 4:(y + 1) * tile_w * 4]
    report = {'schema': SCHEMA, 'pages': pages, 'envs': envs, 'reference': reference,
              'tile': {'width': tile_w, 'height': tile_h, 'gap': gap, 'fit': 'width, then crop or pad white'},
              'difference_definition': 'RGB MAE/RMSE (0-255) between tiles of the same page against the '
                                       'reference environment; a screen-level hint, not a pixel-exact gate',
              'missing': [{'page': p, 'env': e} for p in pages for e in envs if (p, e) not in tiles],
              'cells': cells}
    return report, (sheet_w, sheet_h, bytes(sheet)), tiles


def write(out, report, sheet, tiles):
    out = Path(out)
    if out.is_symlink():
        raise ValueError(f'{out} must not be a symbolic link')
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f'{out} must be a new or empty directory')
    for page, env in tiles:
        if any(not isinstance(n, str) or not _NAME.fullmatch(n) for n in (page, env)):
            raise ValueError('page and environment names must be plain path components')
    out.mkdir(parents=True, exist_ok=True)
    for (page, env), image in tiles.items():
        target = out / 'tiles' / page / f'{env}.png'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(encode_png(*image))
    (out / 'sheet.png').write_bytes(encode_png(*sheet))
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (out / 'index.html').write_text(browser_matrix_html(report), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('root', type=Path, help='browser-test-kit app-results tree')
    parser.add_argument('--out', '-o', '--output', type=Path, dest='out',
                        help='new directory for the sheet, tiles and report (required unless --list)')
    parser.add_argument('--page', action='append', help='page-name glob; repeat for OR')
    parser.add_argument('--env', action='append', help='environment-name glob; repeat for OR')
    parser.add_argument('--exclude-page', action='append', help='exclude page-name glob; repeat for OR')
    parser.add_argument('--exclude-env', action='append', help='exclude environment-name glob; repeat for OR')
    parser.add_argument('--list', action='store_true', help='list selected paths as JSON without decoding or writing images')
    parser.add_argument('--shot', default='width-384', help='screenshot stem (initial, width-320, width-384, ...)')
    parser.add_argument('--reference', help='environment id to compare against (default Linux-chromium-desktop)')
    parser.add_argument('--tile', default='160x320', help='tile WIDTHxHEIGHT (default on the 8 px grid; any size works)')
    parser.add_argument('--gap', type=int, default=GAP, help='pixels between tiles (default 8)')
    args = parser.parse_args(argv)
    if not args.list and args.out is None:
        parser.error('--out is required unless --list is used')
    if args.list and args.out is not None:
        parser.error('--list cannot be combined with --out')
    try:
        shots = find_shots(args.root, args.shot, pages=args.page or ('*',), environments=args.env or ('*',),
                           exclude_pages=args.exclude_page or (), exclude_environments=args.exclude_env or ())
        if args.list:
            print(json.dumps({'shots': [{'page': page, 'env': env, 'path': str(path)}
                                        for (page, env), path in shots.items()]}, ensure_ascii=True))
            return 0
        match = re.fullmatch(r'(\d+)x(\d+)', args.tile)
        if not match:
            raise ValueError('--tile must look like 160x320')
        report, sheet, tiles = build(shots, tile_w=int(match[1]), tile_h=int(match[2]),
                                     reference=args.reference, gap=args.gap)
        write(args.out, report, sheet, tiles)
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    print(json.dumps({'pages': len(report['pages']), 'envs': len(report['envs']), 'cells': len(report['cells']),
                      'missing': len(report['missing']), 'reference': report['reference'], 'out': str(args.out)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
