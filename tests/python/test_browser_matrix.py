"""Tests for btklib/browser_matrix.py transferred from Ironmate and built-in app_comparison/app_digest integration."""
from __future__ import annotations

import json, subprocess, sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from btklib import app_comparison, app_digest, browser_matrix as bm, rgba
from btklib.vendor_sources import cli_args


def _solid_png(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    return bm.encode_png(width, height, bytes(rgba) * (width * height))


def _write_shot(root: Path, page: str, env: str, png: bytes, shot: str = 'width-384') -> Path:
    path = root / page / env / f'{shot}.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


def test_image_consumers_use_one_locked_backend(tmp_path, monkeypatch):
    from btklib import image_backend, image_diff

    backend = image_backend.load_backend()
    assert bm.load_backend() is image_diff.load_backend() is backend
    assert Path(backend.__file__).resolve() == ROOT / "vendor/pillow_min/pillow_min.py"
    raw = _solid_png(2, 2, (1, 2, 3, 255))
    image_path = tmp_path / "input.png"
    image_path.write_bytes(raw)
    assert b"".join(bm.decode_png(raw)[2]) == image_diff.load(str(image_path)).tobytes()
    monkeypatch.setattr(image_backend, "_backend_path", lambda: tmp_path / "missing.py")
    with pytest.raises(ValueError, match="vendored pillow_min.py is missing"):
        bm.decode_png(raw)
    with pytest.raises(ValueError, match="vendored pillow_min.py is missing"):
        image_diff.load(str(image_path))


def test_matrix_png_codec_delegates_without_changing_pixels_or_wire_format(monkeypatch):
    backend = bm.load_backend()
    rgba = bytes([255, 0, 127, 0, 0, 128, 255, 64, 1, 2, 3, 255, 7, 8, 9, 128])
    expected = backend.encode_png(backend.Image.frombytes("RGBA", (2, 2), rgba),
                                  compress_level=9)
    # Independently inspect the format rather than relying on two calls to the same encoder.
    import struct
    import zlib
    assert expected[:8] == b"\x89PNG\r\n\x1a\n"
    chunks = []
    offset = 8
    while offset < len(expected):
        length = struct.unpack_from(">I", expected, offset)[0]
        kind = expected[offset + 4:offset + 8]
        body = expected[offset + 8:offset + 8 + length]
        crc = struct.unpack_from(">I", expected, offset + 8 + length)[0]
        assert crc == zlib.crc32(kind + body)
        chunks.append((kind, body))
        offset += 12 + length
    assert [kind for kind, _ in chunks] == [b"IHDR", b"IDAT", b"IEND"]
    assert chunks[0][1] == struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0)
    assert zlib.decompress(chunks[1][1]) == b"\x00" + rgba[:8] + b"\x00" + rgba[8:]
    with patch.object(backend, "encode_png", wraps=backend.encode_png) as encode:
        assert bm.encode_png(2, 2, rgba) == expected
        assert encode.call_args.kwargs == {"compress_level": 9}
    with patch.object(backend, "decode_png_rgba", wraps=backend.decode_png_rgba) as decode:
        assert bm.decode_png(expected, max_pixels=4) == (2, 2, [rgba[:8], rgba[8:]])
        decode.assert_called_once_with(expected, max_pixels=4)
    for limit in (0, -1, True, None):
        with pytest.raises(ValueError, match="max_pixels"):
            bm.decode_png(expected, max_pixels=limit)
    with pytest.raises(ValueError):
        bm.decode_png(expected[:-5])
    with pytest.raises(ValueError):
        bm.encode_png(2, 2, rgba[:-1])


def test_encode_decode_png_and_metrics_roundtrip():
    red = (4, 4, bytes((255, 0, 0, 255)) * 16)
    blue = (4, 4, bytes((0, 0, 255, 255)) * 16)
    raw = bm.encode_png(*red)
    w, h, rows = bm.decode_png(raw)
    assert (w, h) == (4, 4)
    assert b''.join(rows) == red[2]
    same = rgba.metrics(red, red)
    assert same['rgb_mae'] == 0.0 and same['rgb_rmse'] == 0.0 and same['exact_rgba_pixels'] == 16
    diff = rgba.metrics(red, blue)
    assert diff['rgb_mae'] == pytest.approx(170.0)
    assert diff['exact_rgba_pixels'] == 0
    with pytest.raises(ValueError, match='PNG'):
        bm.decode_png(b'not a png')
    with pytest.raises(ValueError, match='limit'):
        bm.decode_png(raw, max_pixels=4)


def test_rgba_works_as_a_single_file_without_backend(tmp_path):
    source = tmp_path / 'rgba.py'
    source.write_bytes(Path(rgba.__file__).read_bytes())
    code = """
import runpy, sys
api = runpy.run_path(sys.argv[1])
pixel = api['tile'](1, 1, bytes((255, 0, 0, 128)), 1, 1)
diff = api['metrics'](pixel, (1, 1, bytes((0, 0, 0, 255))), (0, 0, 0))
assert diff['rgb_mae'] == 128 / 3 and diff['alpha_mae'] == 127
assert 'btklib' not in sys.modules
"""
    result = cli_args.run_cli('-c', code, source, python_options=('-I', '-S'), cwd=tmp_path, timeout=10)
    assert result.returncode == 0, result.stderr


def test_rgba_flat_and_row_tiles_keep_alpha_rounding_crop_and_padding():
    red, blue = bytes((255, 0, 0, 0)), bytes((0, 0, 255, 255))
    rows = [red + blue, blue + red]
    packed = b''.join(rows)
    for data in (rows, packed, bytearray(packed), tuple(bytearray(row) for row in rows)):
        assert rgba.tile(2, 2, data, 1, 2) == (1, 2, bytes((128, 0, 128, 128)) + b'\xff' * 4)
        assert rgba.tile(2, 2, data, 2, 1) == (2, 1, rows[0])
        assert rgba.tile(2, 2, data, 2, 2) == (2, 2, packed)
        assert rgba.tile(2, 2, data, 2, 3) == (2, 3, packed + b'\xff' * 8)
        assert (bytes(data) if isinstance(data, (bytes, bytearray)) else b''.join(data)) == packed
    assert rgba.tile(2, 2, packed, 2, 2)[2] is packed
    mutable = bytearray(packed)
    snapshot = rgba.tile(2, 2, mutable, 2, 2)[2]
    mutable[0] ^= 255
    assert type(snapshot) is bytes and snapshot == packed
    for data in (packed[:-1], packed + red, rows[:-1], [rows[0], red]):
        with pytest.raises(ValueError, match='RGBA'):
            rgba.tile(2, 2, data, 2, 1)
        with pytest.raises(ValueError, match='RGBA'):
            rgba.tile(2, 2, data, 2, 2)
    with pytest.raises(ValueError, match='dimensions'):
        rgba.tile(2, 2, packed, 0, 1)
    with pytest.raises(ValueError, match='RGBA'):
        rgba.metrics((2, 2, packed), (2, 2, packed[:-1]))
    with pytest.raises(ValueError, match='dimensions'):
        rgba.metrics((2, 2, packed), (1, 4, packed))
    with pytest.raises(ValueError, match='background'):
        rgba.metrics((2, 2, packed), (2, 2, packed), (0, 0, 256))


def test_find_shots_filters_excludes_and_rejects_duplicates(tmp_path):
    p = _solid_png(32, 32, (10, 20, 30, 255))
    _write_shot(tmp_path / 'a', 'flutter-home', 'Linux-chromium-desktop', p)
    _write_shot(tmp_path / 'a', 'flutter-home', 'macOS-webkit-desktop', p)
    _write_shot(tmp_path / 'a', 'portal-home', 'Linux-chromium-desktop', p)
    shots = bm.find_shots(tmp_path, 'width-384', pages=('flutter-*',), exclude_environments=('macOS-*',))
    assert list(shots.keys()) == [('flutter-home', 'Linux-chromium-desktop')]

    _write_shot(tmp_path / 'b', 'flutter-home', 'Linux-chromium-desktop', p)
    with pytest.raises(ValueError, match='two screenshots'):
        bm.find_shots(tmp_path, 'width-384', pages=('flutter-*',))
    # Excluded duplicates do not trigger an error.
    assert list(bm.find_shots(tmp_path, 'width-384', exclude_pages=('flutter-*',)).keys()) == [
        ('portal-home', 'Linux-chromium-desktop')
    ]


def test_build_and_write_creates_sheet_tiles_report_and_html(tmp_path):
    root = tmp_path / 'results'
    _write_shot(root, 'home', 'Linux-chromium-desktop', _solid_png(32, 64, (255, 0, 0, 255)))
    _write_shot(root, 'home', 'macOS-webkit-desktop', _solid_png(32, 32, (0, 0, 255, 255)))
    shots = bm.find_shots(root)
    with patch.object(rgba, 'tile', wraps=rgba.tile) as tile, patch.object(rgba, 'metrics', wraps=rgba.metrics) as metrics:
        report, sheet, tiles = bm.build(
            shots,
            tile_w=16,
            tile_h=32,
            expected_pages=('home', 'missing-page'),
            expected_envs=('Linux-chromium-desktop', 'macOS-webkit-desktop'),
        )
        assert tile.call_count == metrics.call_count == 2
    assert report['cells'][1]['difference']['rgb_mae'] == 170.0
    assert report['schema'] == 'btk-browser-matrix/1'
    assert report['reference'] == 'Linux-chromium-desktop'
    assert len(report['cells']) == 2
    assert len(report['missing']) == 2
    assert sheet[0] == 2 * 16 + 3 * bm.GAP
    assert sheet[1] == 2 * 32 + 3 * bm.GAP

    out = tmp_path / 'matrix'
    bm.write(out, report, sheet, tiles)
    assert (out / 'sheet.png').is_file()
    assert (out / 'tiles' / 'home' / 'Linux-chromium-desktop.png').is_file()
    saved_report = json.loads((out / 'report.json').read_text(encoding='utf-8'))
    assert saved_report['reference'] == 'Linux-chromium-desktop'
    html_text = (out / 'index.html').read_text(encoding='utf-8')
    assert 'tiles/home/Linux-chromium-desktop.png' in html_text
    assert 'no screenshot' in html_text

    with pytest.raises(ValueError, match='new or empty'):
        bm.write(out, report, sheet, tiles)


def test_evidence_index_is_independent_of_installed_pswb(monkeypatch):
    from types import SimpleNamespace

    report = {
        'schema': bm.SCHEMA,
        'pages': ['A<&', 'missing'],
        'envs': ['reference', 'other'],
        'reference': 'reference',
        'tile': {'width': 16},
        'cells': [
            {'page': 'A<&', 'env': 'reference', 'difference': None, 'width': 16, 'height': 32},
            {'page': 'A<&', 'env': 'other', 'difference': {'rgb_mae': 12.34}, 'width': 16, 'height': 32},
        ],
    }
    monkeypatch.setitem(sys.modules, 'pysaiyanweboo', None)
    expected = bm.browser_matrix_html(report)
    assert 'A&lt;&amp;' in expected and 'MAE 12.3' in expected
    assert 'no screenshot' in expected
    def forbidden(*args):
        raise AssertionError('retired renderer must never be invoked')
    monkeypatch.setitem(sys.modules, 'pysaiyanweboo',
                        SimpleNamespace(browser_matrix_html=forbidden))
    assert bm.browser_matrix_html(report) == expected


def test_cli_runs_under_stdlib_only_minus_s(tmp_path):
    root = tmp_path / 'results'
    _write_shot(root, 'home', 'Linux-chromium-desktop', _solid_png(32, 32, (12, 34, 56, 255)))
    listed = subprocess.run(
        [sys.executable, '-S', str(ROOT / 'btklib' / 'browser_matrix.py'), str(root), '--list'],
        capture_output=True, text=True, check=False,
    )
    assert listed.returncode == 0, listed.stderr
    assert len(json.loads(listed.stdout)['shots']) == 1

    out = tmp_path / 'out'
    built = subprocess.run(
        [sys.executable, '-S', str(ROOT / 'btklib' / 'browser_matrix.py'), str(root), '--out', str(out), '--tile', '16x16'],
        capture_output=True, text=True, check=False,
    )
    assert built.returncode == 0, built.stderr
    summary = json.loads(built.stdout)
    assert summary['cells'] == 1 and summary['missing'] == 0
    assert (out / 'index.html').is_file() and (out / 'sheet.png').is_file()


def test_app_comparison_and_app_digest_work_without_ironmate_checkout(tmp_path):
    adapters = tmp_path / 'adapters'
    adapters.mkdir()
    adapter = {
        'schema': 'btk-platform-adapter/1',
        'id': 'flutter-home',
        'url': 'https://example.test/#/',
        'elements': ['#a'],
        'click': {'target': '#a', 'observe': '#a', 'attribute': 'textContent', 'before': 'Off', 'after': 'On'},
    }
    (adapters / 'flutter-home.json').write_text(json.dumps(adapter), encoding='utf-8')

    results = tmp_path / 'app-results'
    record = {
        'schema': 'btk-platform-facts/1',
        'verdict': 'pass',
        'observed_at': '2026-12-01T00:00:00Z',
        'env': {'id': 'Linux-chromium-desktop-headless', 'os': 'Linux', 'browser': 'chromium',
                'profile': 'desktop', 'browser_version': '135'},
        'target': {'adapter': 'flutter-home', 'key': 'flutter-home-Linux', 'url': 'https://example.test/#/',
                   'provenance': {'value': 'a' * 40}},
        'facts': {'viewport': {'width': 384, 'height': 800, 'device_pixel_ratio': 1}},
        'layout': {'ok': True, 'failed': []},
        'click': {'ok': True},
        'samples': [{'width': 384, 'layout': {'ok': True, 'failed': []}, 'click': {'ok': True}}],
    }
    (results / 'r').mkdir(parents=True)
    (results / 'r' / 'record.json').write_text(json.dumps(record), encoding='utf-8')
    _write_shot(results / 'r', 'flutter-home', 'Linux-chromium-desktop', _solid_png(32, 64, (40, 120, 200, 255)))

    comp_out = tmp_path / 'comparison'
    comp_report = app_comparison.generate(
        results, comp_out, runners=['ubuntu-26.04'], adapter_dir=adapters,
    )
    assert comp_report['coverage']['captured'] == 1
    assert (comp_out / 'sheet.png').is_file()
    assert 'Capture evidence' in (comp_out / 'index.html').read_text(encoding='utf-8')

    digest_out = tmp_path / 'digest'
    digest_info = app_digest.generate(
        results, digest_out, runners=['ubuntu-26.04'], adapter_dir=adapters,
    )
    assert digest_info['passed'] == 1 and digest_info['fits']
    assert 'data:image/png;base64,' in (digest_out / 'digest.html').read_text(encoding='utf-8')
