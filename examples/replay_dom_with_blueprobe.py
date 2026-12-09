"""Reinspect a saved BTK DOM capture with an explicitly supplied blueprobe.py.

Offline only. Reuse BlueProbe's combined accessibility observer; --include-resources
adds its combined ID-reference and asset observations to the same receipt.
--find uses the existing BTK text search instead. Supply a trusted BlueProbe checkout
(including its vendored xprobe for names), not arbitrary untrusted Python code.
Nothing is downloaded, and the file is not imported until the snapshot is verified.
"""
import argparse, hashlib, importlib.util, json, sys
from pathlib import Path; from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btklib.page_text import find_elements


def read_snapshot(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('snapshot exceeds two million bytes')
    record = json.loads(raw)
    if (not isinstance(record, dict) or record.get('schema') != 'btk-browser-dom/1' or record.get('source_kind') != 'dom'
            or not isinstance(record.get('html'), str) or not isinstance(record.get('url'), str)
            or not record['url'] or hashlib.sha256(record['html'].encode()).hexdigest() != record.get('html_sha256')):
        raise ValueError('expected a hash-verified btk-browser-dom/1 capture')
    return record, hashlib.sha256(raw).hexdigest()


def load_blueprobe(path):
    path = Path(path).resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()  # Recorded in the result: which copy produced it.
    name = '_btk_blueprobe_' + digest
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    module = sys.modules[name]
    if not all(callable(getattr(module, key, None)) for key in ('new_report', 'inspect', 'observe_accessibility', 'observe_resources')):
        raise ValueError('the supplied file lacks the required BlueProbe observation API')
    return module, digest


def replay(snapshot, blueprobe_path, query=None, *, include_resources=False):
    if query is not None and include_resources:
        raise ValueError('resource observations cannot be combined with text search')
    record, snapshot_sha = read_snapshot(snapshot)
    blueprobe, blueprobe_sha = load_blueprobe(blueprobe_path)
    result = {'schema': 'btk-dom-replay/1', 'scope': 'historical-static-dom',
              'snapshot_sha256': snapshot_sha, 'blueprobe_sha256': blueprobe_sha,
              'html_sha256': record['html_sha256'], 'url': record['url'],
              'captured_at': record.get('captured_at'),
              'live_page_executed': False, 'operability_verified': False}
    if query is None:
        result['accessibility'] = blueprobe.observe_accessibility(record)
        if include_resources:
            result['resources'] = blueprobe.observe_resources(record)
        return result
    unknown = []
    def parse(html, url):
        report = blueprobe.new_report()
        matches = find_elements(html, query, url=url, limit=1000)
        for index, match in enumerate(matches):
            report['records'].append({'key': str(index), 'raw': match})
        if not matches:
            item = {'raw': query, 'reason': 'no_static_match; live presence is unknown'}
            report['unknown'].append(item)
            unknown.append(item)
        if len(matches) == 1000:
            item = {'raw': query, 'reason': 'static hit limit reached; remaining coverage unknown'}
            report['unknown'].append(item)
            unknown.append(item)
        return report
    hits = []
    rows = blueprobe.inspect(SimpleNamespace(parse=parse),
        [(snapshot_sha, record['url'], 'saved-dom', record['html'])], records_out=hits)
    return {**result, 'query': query, 'groups': rows, 'hits': hits, 'unknown': unknown}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--blueprobe', type=Path, required=True, help='path to blueprobe.py in a trusted checkout')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--find', help='search static text instead of observing accessibility')
    mode.add_argument('--include-resources', action='store_true',
                      help='also observe explicit ID references and asset URLs')
    args = parser.parse_args(argv)
    try:
        result = replay(args.snapshot, args.blueprobe, args.find, include_resources=args.include_resources)
    except (OSError, ValueError, ImportError) as error:
        parser.exit(2, str(error) + '\n')
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
