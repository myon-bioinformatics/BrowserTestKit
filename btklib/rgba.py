"""Standalone RGBA comparison and thumbnail sampling for screenshot and image reports."""

import math

BACKGROUND = (255, 255, 255, 255)


def metrics(reference, candidate, background=(255, 255, 255)):
    """Compare two (width, height, packed RGBA) images, compositing RGB and measuring alpha separately."""
    for image in (reference, candidate):
        if (not isinstance(image, (tuple, list)) or len(image) != 3
                or any(type(d) is not int or d <= 0 for d in image[:2])
                or not isinstance(image[2], (bytes, bytearray)) or len(image[2]) != image[0] * image[1] * 4):
            raise ValueError('expected nonempty RGBA image with four bytes per pixel')
    if reference[0] != candidate[0] or reference[1] != candidate[1]:
        raise ValueError('images must have identical dimensions')
    if len(background) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in background):
        raise ValueError('background needs three integer bytes')
    a, b = reference[2], candidate[2]
    count = reference[0] * reference[1]
    if a == b:
        return {'rgb_mae': 0.0, 'rgb_rmse': 0.0, 'alpha_mae': 0.0,
                'exact_rgba_pixels': count, 'pixels': count}
    absolute = squared = alpha_error = exact = 0
    for i in range(0, len(a), 4):
        if a[i:i + 4] == b[i:i + 4]:
            exact += 1
            continue
        aa, ba = a[i + 3], b[i + 3]
        if aa == ba == 0:
            # Both pixels composite to the background, but their raw RGBA differ.
            continue
        alpha_error += abs(aa - ba)
        for c in range(3):
            av = (a[i + c] * aa + background[c] * (255 - aa) + 127) // 255
            bv = (b[i + c] * ba + background[c] * (255 - ba) + 127) // 255
            d = av - bv
            absolute += abs(d)
            squared += d * d
    return {'rgb_mae': absolute / (count * 3), 'rgb_rmse': math.sqrt(squared / (count * 3)),
            'alpha_mae': alpha_error / count, 'exact_rgba_pixels': exact, 'pixels': count}


def tile(width, height, rows, tile_w, tile_h):
    """Sample RGBA scanlines or packed bytes to the requested width, then crop or pad white.

    Callers set their own pixel budgets. Only sampled rows need views into packed data.
    """
    if any(type(d) is not int or d <= 0 for d in (width, height, tile_w, tile_h)):
        raise ValueError('image and tile dimensions must be positive integers')
    stride = width * 4
    packed = memoryview(rows) if isinstance(rows, (bytes, bytearray)) else None
    if packed is not None:
        if len(packed) != height * stride:
            raise ValueError('expected four bytes per RGBA pixel')
    elif (not isinstance(rows, (list, tuple)) or len(rows) != height or
          any(not isinstance(row, (bytes, bytearray)) or len(row) != stride for row in rows)):
        raise ValueError('expected one full RGBA row per scanline')
    if type(rows) is bytes and tile_w == width and tile_h == height:
        return tile_w, tile_h, rows  # validated immutable packed data; no copy
    if tile_w == width:
        # No scaling: each sampled pixel is exactly the original pixel.
        copied = min(height, tile_h)
        pixels = (bytes(packed[:copied * stride]) if packed is not None
                  else b''.join(rows[:copied]))
        return tile_w, tile_h, pixels + bytes(BACKGROUND) * (width * (tile_h - copied))
    scaled_h = max(1, round(height * tile_w / width))
    out = bytearray(bytes(BACKGROUND) * (tile_w * tile_h))
    for ty in range(min(tile_h, scaled_h)):
        y0, y1 = ty * height // scaled_h, max(ty * height // scaled_h + 1, (ty + 1) * height // scaled_h)
        ys = range(y0, y1, max(1, (y1 - y0) // 4))  # at most ~4 rows per tile pixel
        lines = [rows[y] if packed is None else packed[y * stride:(y + 1) * stride] for y in ys]
        for tx in range(tile_w):
            x0, x1 = tx * width // tile_w, max(tx * width // tile_w + 1, (tx + 1) * width // tile_w)
            xs = range(x0, x1, max(1, (x1 - x0) // 4))
            total, n = [0, 0, 0, 0], len(lines) * len(xs)
            for row in lines:
                for x in xs:
                    i = x * 4
                    for c in range(4):
                        total[c] += row[i + c]
            o = (ty * tile_w + tx) * 4
            out[o:o + 4] = bytes((v + n // 2) // n for v in total)
    return tile_w, tile_h, bytes(out)
