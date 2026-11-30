"""App-owned selectors and postconditions; browser/OS facts stay in platform_facts.js.

JSON adapters are trusted test configuration, not code supplied by the target page.
"""
from __future__ import annotations

import hashlib, json
from pathlib import Path; from urllib.parse import urljoin, urlsplit


LAYOUT_JS = r"""cfg => {
  const failed = [], boxes = [], overlaps = [], unmatched = [], occlusions = [];
  const de = document.documentElement;
  if (de.scrollWidth > de.clientWidth + .5) failed.push('horizontal_overflow');
  for (const selector of cfg.elements) {
    const found = document.querySelectorAll(selector);
    if (found.length !== 1) {
      failed.push('missing_or_ambiguous:' + selector);
      unmatched.push({selector, count: found.length});
      continue;
    }
    const e = found[0], r = e.getBoundingClientRect(), style = getComputedStyle(e);
    if (r.width <= 0 || r.height <= 0 || style.visibility === 'hidden' || style.display === 'none')
      failed.push('invisible:' + selector);
    if (r.left < -.5 || r.right > innerWidth + .5 || r.top < -.5 || r.bottom > innerHeight + .5)
      failed.push('outside:' + selector);
    // Invisible Flutter accessibility labels do not share the painted glyph geometry.
    if (!cfg.flutter_semantics && e.scrollWidth > e.clientWidth + .5) failed.push('clipped:' + selector);
    boxes.push({selector, x:r.x, y:r.y, width:r.width, height:r.height});
  }
  for (let i=0;i<boxes.length;i++) for(let j=i+1;j<boxes.length;j++) {
    const a=boxes[i], b=boxes[j];
    const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
    const width = Math.min(a.x+a.width, b.x+b.width) - x;
    const height = Math.min(a.y+a.height, b.y+b.height) - y;
    if (width > .5 && height > .5) {
      failed.push('overlap:' + a.selector + ':' + b.selector);
      overlaps.push({selectors:[a.selector, b.selector], x, y, width, height});
    }
  }
  for (const selector of cfg.targets) {
    const e=document.querySelector(selector);
    if (!e) continue;
    if (cfg.flutter_semantics) continue;
    const r = e.getBoundingClientRect(), blocked = [];
    for (const fx of [.15, .5, .85]) for (const fy of [.25, .75]) {
      const x = r.x + r.width * fx, y = r.y + r.height * fy;
      const hit = document.elementFromPoint(x, y);
      if (!e.contains(hit)) blocked.push({x, y, blocker: hit && (hit.id ? '#' + hit.id : hit.localName)});
    }
    if (blocked.length) {
      failed.push('occluded:' + selector);
      occlusions.push({selector, blocked});
    }
  }
  return {ok:failed.length===0, failed, boxes, overlaps, unmatched, occlusions};
}"""


# Keep the first geometry for each failure, even when the page recovers before the screenshot.
FRAME_LAYOUT_JS = """async cfg => {
  const inspect = (""" + LAYOUT_JS + """);
  const witnesses = new Map();
  let first, frame = 0, elapsed_ms = 0, start;
  do {
    const now = await new Promise(requestAnimationFrame);
    start ??= now;
    elapsed_ms = now - start;
    frame++;
    const sample = inspect(cfg);
    first ??= sample;
    const baseline = cfg.reference ?? first.boxes;
    const shifts = [];
    for (const box of sample.boxes) {
      const expected = baseline.find(b => b.selector === box.selector);
      if (expected && ['x', 'y', 'width', 'height'].some(k => Math.abs(box[k] - expected[k]) > 1)) {
        sample.failed.push('shift:' + box.selector);
        shifts.push({expected, actual: box});
      }
    }
    for (const reason of sample.failed) {
      if (!witnesses.has(reason)) witnesses.set(reason, {reason, frame, elapsed_ms, affected_frames: 0,
        overlaps: sample.overlaps.filter(o => reason === 'overlap:' + o.selectors.join(':')),
        occlusions: sample.occlusions.filter(o => reason === 'occluded:' + o.selector),
        shifts: shifts.filter(s => reason === 'shift:' + s.actual.selector),
        unmatched: sample.unmatched.filter(u => reason === 'missing_or_ambiguous:' + u.selector)});
      const event = witnesses.get(reason);
      event.last_frame = frame;
      event.affected_frames++;
    }
  } while (elapsed_ms < cfg.duration_ms);
  const events = [...witnesses.values()];
  return {ok: !events.length, failed: [...witnesses.keys()], frames: frame, elapsed_ms, events,
    boxes: first.boxes, overlaps: events.flatMap(e => e.overlaps), unmatched: events.flatMap(e => e.unmatched)};
}"""


def layout_checkpoint(page, selectors, *, duration_ms=250, reference=None):
    """Sample each animation frame, optionally comparing to boxes from a previous checkpoint at this viewport."""
    if type(duration_ms) is not int or not 0 < duration_ms <= 60000:
        raise ValueError("duration_ms must be an integer from 1 to 60000")
    return page.evaluate(FRAME_LAYOUT_JS, {"elements": selectors, "targets": selectors,
                                          "duration_ms": duration_ms, "reference": reference})


def load_adapters(path: str | Path) -> dict[str, dict]:
    """Every adapter in one JSON file, by id: a single ``btk-platform-adapter/1`` object, or a set.

    A set (``btk-platform-adapters/1``) keeps pages that differ only by URL in one file: ``shared`` holds the common
    fields and ``adapters`` maps each id to what differs. Each resolved adapter is the same object a file of its own
    would hold, so its target identity does not depend on which form it is written in."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(data, dict) and data.get('schema') == 'btk-platform-adapters/1':
        shared, entries = data.get('shared', {}), data.get('adapters')
        if (not isinstance(shared, dict) or not isinstance(entries, dict) or not entries
                or not all(isinstance(name, str) and isinstance(entry, dict) for name, entry in entries.items())):
            raise ValueError('adapter set needs a shared object and a nonempty adapters object')
        return {name: _validated({**shared, **entry, 'schema': 'btk-platform-adapter/1', 'id': name}) for name, entry in entries.items()}
    config = _validated(data)
    return {config['id']: config}


def load_adapter(path: str | Path) -> dict:
    """One adapter: a single-adapter file, or ``FILE#ID`` for one adapter of a set."""
    source, _, wanted = str(path).partition('#')
    found = load_adapters(source)
    if wanted:
        if wanted not in found:
            raise ValueError(f'no adapter {wanted!r} in {source}')
        return found[wanted]
    if len(found) != 1:
        raise ValueError(f'{source} holds {len(found)} adapters; name one as {source}#ID')
    return next(iter(found.values()))


def _validated(config) -> dict:
    if not isinstance(config, dict):
        raise ValueError('adapter must be a JSON object')
    if config.get('schema') != 'btk-platform-adapter/1':
        raise ValueError('adapter needs schema btk-platform-adapter/1')
    if not isinstance(config.get('id'), str) or not config['id'].replace('-', '').isalnum():
        raise ValueError('adapter id must be alphanumeric with optional hyphens')
    if not config.get('elements') or not all(isinstance(s, str) and s for s in config['elements']):
        raise ValueError('adapter elements must be nonempty selectors')
    click = config.get('click', {})
    if not isinstance(click, dict) or not all(isinstance(click.get(k), str) and click[k] for k in ('target', 'observe', 'attribute')):
        raise ValueError('click needs target, observe and attribute strings')
    if any(k not in click or (click[k] is not None and not isinstance(click[k], str)) for k in ('before', 'after')):
        raise ValueError('click before/after must be strings or null (absent attribute)')
    if click['before'] == click['after']:
        raise ValueError('click must have distinct before and after states')
    bindings = config.get('bindings', {})
    if not isinstance(bindings, dict) or any(not isinstance(name, str) or not name.isalnum() or
        not isinstance(binding, dict) or not all(isinstance(binding.get(k), str) for k in ('selector', 'text'))
        for name, binding in bindings.items()):
        raise ValueError('bindings need alphanumeric names, CSS selectors and exact text')
    if click['target'] not in config['elements']:
        raise ValueError('click target must be a layout element')
    validate_url(config.get('url', ''))
    provenance = config.get('provenance')
    if provenance is not None:
        source, field = (provenance.get('path'), provenance.get('field')) if isinstance(provenance, dict) else (None, None)
        if (not isinstance(source, str) or not source or source.startswith('/') or '..' in source.split('/')
                or urlsplit(source).scheme or urlsplit(source).netloc):
            raise ValueError('provenance path must be a relative same-site path')
        if not isinstance(field, list) or not field or not all(isinstance(k, str) and k for k in field):
            raise ValueError('provenance field must be a nonempty list of keys')
    return config


def validate_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('target URL must be HTTP(S), without credentials')
    return url


def target_identity(config: dict, url: str) -> dict:
    digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    return {'adapter': config['id'], 'url': url, 'config_sha256': digest,
            'key': config['id'] + '-' + hashlib.sha256((digest + url).encode()).hexdigest()[:12]}


def read_provenance(page, config: dict, url: str) -> dict | None:
    """Which build the page came from, read from a same-site JSON file the app publishes.

    Reported, never gating: a missing file or field is ``value: None`` with the reason,
    so a deployment without metadata still yields its layout and click observations.
    """
    spec = config.get('provenance')
    if not spec:
        return None
    target = urljoin(url.split('#', 1)[0], spec['path'])
    out = {'url': target, 'field': spec['field'], 'status': None, 'value': None, 'error': None}
    try:
        response = page.request.get(target, timeout=15000)
        out['status'] = response.status
        if not response.ok:
            out['error'] = 'http_status'
            return out
        value = json.loads(response.body())
        for key in spec['field']:
            value = value.get(key) if isinstance(value, dict) else None
        out['value'] = value if isinstance(value, (str, int, float, bool)) else None
        if out['value'] is None:
            out['error'] = 'field_missing'
    except Exception as exc:  # network, JSON or Playwright errors are part of the observation
        out['error'] = type(exc).__name__
    return out


def prepare(page, config: dict):
    if config.get('flutter_semantics'):
        page.wait_for_selector('flt-glass-pane', state='attached', timeout=60000)
        # Android Flutter uses a full-screen activation placeholder and accepts
        # only an input event at its centre. HTMLElement.click() has offset 0,0;
        # repeatedly polling with it eventually exhausts Flutter's attempt budget.
        page.wait_for_function("""() => !!document.querySelector('flt-semantics') ||
          !!document.querySelector('flt-semantics-placeholder[aria-label="Enable accessibility"]')""", timeout=60000)
        if not page.locator('flt-semantics').count():
            placeholder = page.locator('flt-semantics-placeholder[aria-label="Enable accessibility"]')
            box = placeholder.bounding_box()
            if box and box['width'] > 1 and box['height'] > 1:
                x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
                touch = page.evaluate('navigator.maxTouchPoints > 0')
                (page.touchscreen.tap if touch else page.mouse.click)(x, y)
            else:
                # Desktop Flutter puts a 1px accessibility placeholder off-screen.
                placeholder.evaluate('(e) => e.click()')
        page.wait_for_selector('flt-semantics', state='attached', timeout=60000)
    bind_elements(page, config)
    for selector in config['elements']:
        page.locator(selector).wait_for(state='visible')
    settle(page)


def bind_elements(page, config):
    # Declarative exact text binding for Flutter semantics which lacks stable ids.
    for name, binding in config.get('bindings', {}).items():
        page.wait_for_function("""b => [...document.querySelectorAll(b.selector)]
          .filter(e => e.textContent.trim() === b.text).length === 1""", arg=binding)
        page.evaluate("""b => {
          document.querySelectorAll('[data-btk-probe="' + b.name + '"]').forEach(e => e.removeAttribute('data-btk-probe'));
          [...document.querySelectorAll(b.selector)].filter(e => e.textContent.trim() === b.text)[0]
            .setAttribute('data-btk-probe', b.name);
        }""", {**binding, 'name': name})


def settle(page):
    # Flutter resizes asynchronously; wait for frames as well as its semantics rebuild.
    page.evaluate('() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
    page.wait_for_timeout(80)


def layout(page, config: dict) -> dict:
    bind_elements(page, config)
    return page.evaluate(LAYOUT_JS, {**config, 'targets': [config['click']['target']]})


def click_check(page, config: dict, touch: bool) -> dict:
    click = config['click']
    target, observed = page.locator(click['target']), page.locator(click['observe'])
    before = observed.inner_text() if click['attribute'] == 'textContent' else observed.get_attribute(click['attribute'])
    box = target.bounding_box()
    if not box:
        return {'ok': False, 'count': 0, 'input': 'touch' if touch else 'mouse', 'point': [], 'before': before}
    x, y = int(box['x'] + box['width']/2), int(box['y'] + box['height']/2)
    (page.touchscreen.tap if touch else page.mouse.click)(x, y)
    from playwright.sync_api import TimeoutError
    try:
        page.wait_for_function("c => {const e=document.querySelector(c.observe); return e && (c.attribute==='textContent' ? e.textContent : e.getAttribute(c.attribute)) === c.after;}",
                               arg=click, timeout=3000)
    except TimeoutError:
        pass
    after = observed.inner_text() if click['attribute'] == 'textContent' else observed.get_attribute(click['attribute'])
    return {'ok': before == click['before'] and after == click['after'], 'count': int(after == click['after']),
            'before': before, 'after': after, 'input': 'touch' if touch else 'mouse', 'point': [x, y]}


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('adapter', nargs='?', help='validate a btk-platform-adapter/1 JSON file')
    args = parser.parse_args(argv)
    if args.adapter:
        config = load_adapter(args.adapter)
        print(config['id'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
