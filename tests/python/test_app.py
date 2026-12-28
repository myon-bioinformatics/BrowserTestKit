"""App comparison, digest and selection, and the offline Aoi replay preflight."""

import hashlib
import importlib.util
import json
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from btklib import app_comparison as comparison
from btklib import app_digest as digest
from btklib import browser_matrix as bm
from btklib.vendor_sources import cli_args


# ═══ · app comparison ════════════════════════════════════════════════════════════════════════════════════
# Offline coverage and evidence interpretation with the canonical codec.

def record(env='Linux', build='a', verdict='pass'):
    return {'env': {'os': env, 'browser': 'chromium', 'profile': 'desktop', 'browser_version': '1'},
            'target': {'adapter': 'p', 'url': 'https://example.test/', 'provenance': {'value': build}},
            'facts': {'viewport': {'device_pixel_ratio': 3 if env == 'macOS' else 1}},
            'layout': {'ok': True}, 'click': {'ok': True}, 'verdict': verdict,
            'samples': [{'width': 384, 'layout': {'ok': verdict == 'pass'}, 'click': {'ok': True}}]}


def report():
    return {'pages': ['p'], 'envs': ['Linux-chromium-desktop', 'macOS-chromium-desktop'],
            'reference': 'Linux-chromium-desktop', 'missing': [],
            'cells': [{'page': 'p', 'env': e, 'width': 384, 'height': 800, 'fit': {},
                       'difference': {'rgb_mae': 0}} for e in ['Linux-chromium-desktop', 'macOS-chromium-desktop']]}


def test_os_plan_keeps_missing_lanes_instead_of_inventing_observations():
    assert len(comparison.planned_envs(list(comparison.OS_NAMES))) == 15
    with pytest.raises(ValueError):
        comparison.planned_envs(['unknown'])
    r = comparison.annotate(report(), [record()], 'width-384')
    assert r['cells'][1]['observation'] is None
    assert r['cells'][1]['build_comparison'] == 'unknown'


def test_zero_pixel_difference_does_not_override_failed_click_or_layout_observation():
    r = comparison.annotate(report(), [record(), record('macOS', 'b', 'fail')], 'width-384')
    assert r['cells'][1]['difference']['rgb_mae'] == 0
    assert r['cells'][1]['observation']['verdict'] == 'fail'
    assert r['cells'][1]['observation']['shot_layout']['ok'] is False
    assert r['cells'][1]['build_comparison'] == 'different'
    assert r['observed_builds'] == ['a', 'b']
    assert 'not UI defects' in comparison.evidence_html(r)


def test_unknown_build_unmeasured_shot_and_duplicate_records_are_not_assumed_successful():
    r = comparison.annotate(report(), [record(build=None)], 'width-320')
    assert r['cells'][0]['build_comparison'] == 'unknown'
    assert r['cells'][0]['observation']['shot_click'] is None
    with pytest.raises(ValueError, match='ambiguous'):
        comparison.annotate(report(), [record(), record()], 'width-384')


def test_missing_screenshot_keeps_only_measured_observations():
    data = report()
    data['cells'] = data['cells'][:1]
    data['missing'] = [
        {'page': 'p', 'env': 'macOS-chromium-desktop'},
        {'page': 'p', 'env': 'Windows-chromium-desktop'},
    ]
    data['envs'].append('Windows-chromium-desktop')
    r = comparison.annotate(data, [record(), record('macOS', 'b', 'fail')], 'width-384')
    assert r['missing'][0]['observation']['verdict'] == 'fail'
    assert r['missing'][0]['observation']['build'] == 'b'
    assert r['missing'][0]['build_comparison'] == 'different'
    assert r['missing'][1]['observation'] is None
    assert r['missing'][1]['build_comparison'] == 'unknown'
    assert r['coverage'] == {'expected': 3, 'captured': 1, 'missing': 2}
    assert 'width' not in r['missing'][0] and 'difference' not in r['missing'][0]
    rendered = comparison.evidence_html(r)
    assert 'no screenshot' in rendered and 'unobserved' in rendered and '>fail<' in rendered


def test_evidence_html_escapes_observed_values():
    r = comparison.annotate(report(), [record(build='<script>alert(1)</script>')], 'initial')
    rendered = comparison.evidence_html(r)
    assert '<script>' not in rendered and '&lt;script&gt;' in rendered


# ═══ · app digest ════════════════════════════════════════════════════════════════════════════════════════
# app_digest: one small page per run; thumbnails shrink to a quarter until it fits.

def record_app_digest(adapter, os_name, verdict='pass', failed=()):
    return {'schema': 'btk-platform-facts/1', 'verdict': verdict,
            'env': {'id': f'{os_name}-chromium-desktop-headless', 'os': os_name, 'browser': 'chromium',
                    'profile': 'desktop'},
            'target': {'adapter': adapter, 'key': f'{adapter}-{os_name}', 'provenance': {'value': 'c' * 40}},
            'layout': {'ok': not failed, 'failed': list(failed)}, 'click': {'ok': True}, 'samples': []}


# A small local adapter; no published site is involved.
ADAPTER = {'schema': 'btk-platform-adapter/1', 'id': 'flutter-home', 'url': 'https://example.test/#/', 'elements': ['#a', '#b'],
           'click': {'target': '#a', 'observe': '#a', 'attribute': 'textContent', 'before': 'Off', 'after': 'On'}}


@pytest.fixture
def run(tmp_path):
    adapters = tmp_path / 'adapters'
    adapters.mkdir()
    for name in ('flutter-home', 'flutter-hub'):
        (adapters / f'{name}.json').write_text(json.dumps(dict(ADAPTER, id=name)), encoding='utf-8')
    results = tmp_path / 'app-results'
    for n, (adapter, verdict, failed) in enumerate([('flutter-home', 'pass', ()), ('flutter-hub', 'fail', ('overlap:#a:#b',))]):
        (results / 'x').mkdir(parents=True, exist_ok=True)
        (results / 'x' / f'{n}.json').write_text(json.dumps(record_app_digest(adapter, 'Linux', verdict, failed)), encoding='utf-8')
        shot = results / 'x' / adapter / 'Linux-chromium-desktop' / 'width-384.png'
        shot.parent.mkdir(parents=True)
        # Real deterministic high-entropy PNGs exercise the size limit without a fake encoder.
        rgba = random.Random(n).randbytes(64 * 128 * 4)
        shot.write_bytes(bm.encode_png(64, 128, rgba))
    return results, adapters


def test_digest_fits_one_page_and_quarters_thumbnails_until_it_fits(run, tmp_path, monkeypatch):
    import pysaiyanweboo

    monkeypatch.delattr(pysaiyanweboo, "render_document", raising=False)
    results, adapters = run
    big = digest.generate(results, tmp_path / 'big', runners=['ubuntu-26.04'], adapter_dir=adapters,
                          max_bytes=1_000_000, run_url='https://example.test/run')
    assert big['tile'] == [64, 128] and big['fits'] and big['pages'] == 2 and big['envs'] == 5 and big['passed'] == 1
    small = digest.generate(results, tmp_path / 'small', runners=['ubuntu-26.04'],
                            adapter_dir=adapters, max_bytes=50_000)
    assert small['tile'] == [32, 64] and small['fits'] and small['bytes'] <= 50_000  # a quarter of the pixels
    page = (tmp_path / 'big' / 'digest.html').read_text(encoding='utf-8')
    assert page.count('data:image/png;base64,') == 2 and 'overlap:#a:#b' in page and 'not run' in page
    assert 'builds cccccccccccc' in page and 'href="https://example.test/run"' in page
    md = (tmp_path / 'big' / 'summary.md').read_text(encoding='utf-8')
    assert md.startswith('<!-- platform-apps-digest -->') and '1/10 page x environment checks passed' in md
    assert '| flutter-hub | 0/5 | Linux-chromium-desktop (overlap:#a:#b);' in md
    with pytest.raises(ValueError, match='new or empty'):
        digest.generate(results, tmp_path / 'big', runners=['ubuntu-26.04'], adapter_dir=adapters)
    with pytest.raises(ValueError, match='max_bytes'):
        digest.generate(results, tmp_path / 'z', runners=['ubuntu-26.04'], adapter_dir=adapters,
                        max_bytes=10)


def test_digest_counts_only_planned_cells_and_reports_each_build(run, tmp_path):
    results, adapters = run
    (results / 'x' / 'outside.json').write_text(json.dumps(record_app_digest('unplanned-page', 'OtherOS')), encoding='utf-8')
    info = digest.generate(results, tmp_path / 'out', runners=['ubuntu-26.04'], adapter_dir=adapters)
    assert info['passed'] == 1
    page = (tmp_path / 'out' / 'digest.html').read_text(encoding='utf-8')
    assert 'build cccccccccccc' in page
    assert '1/10 page x environment checks passed' in (tmp_path / 'out' / 'summary.md').read_text()


def test_comparison_and_digest_share_one_environment_identity():
    first = record()
    first['env'].update(channel='chrome', id='Linux-chrome-desktop-headless', headless=True)
    first['layout']['failed'] = []
    first['samples'][0]['layout']['failed'] = []
    key = ('p', 'Linux-chrome-desktop')
    assert comparison.select_records([first], ['p'], [key[1]]) == [first]
    assert comparison.index_observations([first]) == {key: first}
    assert digest._cells([first])[key]['verdict'] == 'pass'
    data = report()
    data['envs'][0] = data['reference'] = data['cells'][0]['env'] = key[1]
    assert comparison.annotate(data, [first], 'width-384')['cells'][0]['observation']['verdict'] == 'pass'
    second = dict(first, env=dict(first['env'], id='Linux-chrome-desktop-headed', headless=False))
    for run in (lambda: comparison.annotate(data, [first, second], 'width-384'),
                lambda: digest._cells([first, second])):
        with pytest.raises(ValueError, match='ambiguous observations'):
            run()


def test_digest_reuses_measured_failures_including_library_checks():
    first = record_app_digest('flutter-home', 'Linux', 'fail', ('initial-overlap',))
    first['libs'] = {'ok': False, 'failed': ['sri_not_enforced']}
    first['click'] = {'ok': False}
    first['samples'] = [
        {'width': 320, 'layout': {'failed': ['clipped', 'overlap']}, 'click': {'ok': False}},
        {'width': 384, 'layout': {'failed': ['overflow']}, 'click': {'ok': True}},
    ]
    before = json.dumps(first, sort_keys=True)
    reasons = comparison.probe.failure_reasons(first)
    assert reasons == ['initial-overlap', 'sri_not_enforced', 'initial_click',
                       '320px:clipped', '320px:overlap', '320px:click', '384px:overflow']
    assert digest._cells([first])[('flutter-home', 'Linux-chromium-desktop')]['failures'] == reasons[:6]
    assert json.dumps(first, sort_keys=True) == before
    assert 'sri_not_enforced' in digest.summary_markdown(
        ['flutter-home'], ['Linux-chromium-desktop'], digest._cells([first]))


def test_digest_rejects_ambiguous_records():
    with pytest.raises(ValueError, match='ambiguous'):
        digest._cells([record_app_digest('flutter-home', 'Linux', 'fail'), record_app_digest('flutter-home', 'Linux', 'pass')])


# ═══ · app selection ═════════════════════════════════════════════════════════════════════════════════════
# Selected plans stay consistent across comparison and digest entry points.

def test_selection_reads_ids_from_an_adapter_set_file(tmp_path):
    shared = {key: ADAPTER[key] for key in ('elements', 'click')}
    entries = {name: {'url': f'https://example.test/#/{name}'} for name in
               ('flutter-home', 'flutter-http-request-draft', 'flutter-hub', 'portal-home')}
    directory = tmp_path / 'adapters'
    directory.mkdir()
    (directory / 'set.json').write_text(json.dumps({'schema': 'btk-platform-adapters/1', 'shared': shared, 'adapters': entries}),
                                        encoding='utf-8')
    pages, _ = comparison.select_targets(directory, ['ubuntu-26.04'])
    assert pages == ['flutter-home', 'flutter-http-request-draft', 'flutter-hub', 'portal-home']
    assert comparison.select_targets(directory, ['ubuntu-26.04'], pages=['flutter-ht*'])[0] == ['flutter-http-request-draft']
    with pytest.raises(ValueError, match='no selected adapters'):
        comparison.select_targets(directory, ['ubuntu-26.04'], pages=['set'])      # the file name is not a page


def adapters(root):
    root.mkdir()
    for name in ('flutter-home', 'portal-home'):
        (root / (name + '.json')).write_text(json.dumps(dict(ADAPTER, id=name)), encoding='utf-8')
    return root


def test_selected_plan_ors_deduplicates_and_defaults_to_all_adapters(tmp_path):
    directory = adapters(tmp_path / 'adapters')
    runners = ['ubuntu-26.04', 'ubuntu-26.04', 'windows-latest']
    pages, envs = comparison.select_targets(directory, runners)
    assert pages == ['flutter-home', 'portal-home'] and len(envs) == 10
    pages, envs = comparison.select_targets(directory, runners, pages=('portal-*', '*-home'),
                                            environments=('Linux-chromium-*', '*-firefox-*'))
    assert pages == ['flutter-home', 'portal-home']
    assert envs == ['Linux-chromium-desktop', 'Linux-chromium-pixel', 'Linux-firefox-desktop', 'Windows-firefox-desktop']
    with pytest.raises(ValueError, match='no selected'):
        comparison.select_targets(directory, runners, pages=('PORTAL-*',))


def test_excluded_adapter_is_not_loaded_and_selected_duplicate_id_is_rejected(tmp_path):
    directory = adapters(tmp_path / 'adapters')
    (directory / 'broken.json').write_text('invalid json')
    assert comparison.select_targets(directory, ['ubuntu-26.04'], pages=['flutter-*'])[0] == ['flutter-home']
    with pytest.raises(ValueError):
        comparison.select_targets(directory, ['ubuntu-26.04'])
    (directory / 'broken.json').unlink()
    (directory / 'flutter-duplicate.json').write_bytes((directory / 'flutter-home.json').read_bytes())
    with pytest.raises(ValueError, match='duplicate selected'):
        comparison.select_targets(directory, ['ubuntu-26.04'])


def test_records_are_selected_before_duplicate_detection():
    inside = {'target': {'adapter': 'flutter-home'}, 'env': {'os': 'Linux', 'browser': 'chromium', 'profile': 'desktop'}}
    outside = dict(inside, target={'adapter': 'other'})
    empty = dict(inside, target=None)
    assert comparison.select_records([outside, empty, inside, outside], ['flutter-home'], ['Linux-chromium-desktop']) == [inside]


@pytest.mark.parametrize('module', [comparison, digest])
def test_list_needs_no_records_or_images(tmp_path, monkeypatch, capsys, module):
    directory = adapters(tmp_path / 'adapters')
    (tmp_path / 'invalid.json').write_text('not records')
    def forbidden(*args, **kwargs):
        raise AssertionError('list must not generate anything')
    monkeypatch.setattr(module, 'generate', forbidden)
    args = [str(tmp_path), '--adapters', str(directory), '--runners-json', '["ubuntu-26.04"]',
            '--page', 'portal-*', '--env', '*-firefox-*', '--list']
    assert module.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {'pages': ['portal-home'], 'envs': ['Linux-firefox-desktop']}
    with pytest.raises(SystemExit) as error:
        module.main(args + ['--out', str(tmp_path / 'out')])
    assert error.value.code == 2
    with pytest.raises(SystemExit) as error:
        module.main(args + ['--ironmate', str(tmp_path)])
    assert error.value.code == 2


@pytest.mark.parametrize('module', [comparison, digest])
def test_adapter_directory_must_be_explicit(tmp_path, module, capsys):
    with pytest.raises(SystemExit) as error:
        module.main([str(tmp_path), '--runners-json', '["ubuntu-26.04"]', '--list'])
    assert error.value.code == 2
    assert '--adapters' in capsys.readouterr().err


def test_matrix_loader_rejects_shadow_copy(monkeypatch, tmp_path):
    from types import SimpleNamespace

    assert comparison.load_browser_matrix() is bm
    monkeypatch.setattr(__import__('btklib'), 'browser_matrix',
                        SimpleNamespace(__file__=str(tmp_path / 'browser_matrix.py')))
    with pytest.raises(ImportError, match='BrowserTestKit btklib directory'):
        comparison.load_browser_matrix()


@pytest.mark.parametrize('script', ['app_comparison.py', 'app_digest.py'])
def test_list_runs_without_site_packages(tmp_path, script):
    directory = adapters(tmp_path / 'adapters')
    result = cli_args.run_cli('btklib.' + Path(script).stem, tmp_path, '--adapters', directory,
                              '--runners-json', '["ubuntu-26.04"]', '--list', python_options=('-S', '-m'), cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['pages'] == ['flutter-home', 'portal-home']


@pytest.mark.parametrize('options', [{'pages': ('',)}, {'environments': ()}, {'pages': ()}])
def test_bad_or_empty_plans_are_errors(tmp_path, options):
    directory = adapters(tmp_path / 'adapters')
    with pytest.raises(ValueError):
        comparison.select_targets(directory, ['ubuntu-26.04'], **options)


# ═══ · blueprobe replay ══════════════════════════════════════════════════════════════════════════════════
# Offline replay preflight must reject bad evidence before importing the supplied blueprobe.py.

SCRIPT = ROOT / 'examples/replay_dom_with_blueprobe.py'
spec_blueprobe_replay = importlib.util.spec_from_file_location('btk_blueprobe_replay_test', SCRIPT)
module = importlib.util.module_from_spec(spec_blueprobe_replay)
spec_blueprobe_replay.loader.exec_module(module)


def test_rejects_changed_dom_before_blueprobe_import(tmp_path):
    path = tmp_path / 'dom.json'
    path.write_text(json.dumps({'schema': 'btk-browser-dom/1', 'source_kind': 'dom',
        'html': '<button>Add</button>', 'url': 'https://example.test/', 'html_sha256': '0' * 64}))
    result = cli_args.run_cli(SCRIPT, path, '--blueprobe', tmp_path / 'must-not-be-opened.py',
                              python_options=('-S',), timeout=5)
    assert result.returncode == 2
    assert 'hash-verified' in result.stderr
    assert 'No such file' not in result.stderr


def test_verified_snapshot_retains_original_bytes_identity(tmp_path):
    path = tmp_path / 'dom.json'
    html = '<button>日本語</button>'
    record = {'schema': 'btk-browser-dom/1', 'source_kind': 'dom', 'html': html,
              'url': 'https://example.test/', 'html_sha256': hashlib.sha256(html.encode()).hexdigest()}
    path.write_text(json.dumps(record))
    actual, digest = module.read_snapshot(path)
    assert actual == record
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('value', [None, [], {'schema': 'different'}])
def test_wrong_snapshot_shape_is_not_accepted(tmp_path, value):
    path = tmp_path / 'dom.json'
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='hash-verified'):
        module.read_snapshot(path)


def test_supplied_file_without_the_blueprobe_api_is_rejected(tmp_path):
    path = tmp_path / 'other.py'
    path.write_text('VALUE = 1\n')
    with pytest.raises(ValueError, match='lacks the required BlueProbe observation API'):
        module.load_blueprobe(path)


def test_replay_records_which_blueprobe_copy_produced_the_result(tmp_path):
    html = '<button>Add</button>'
    snapshot = tmp_path / 'dom.json'
    snapshot.write_text(json.dumps({'schema': 'btk-browser-dom/1', 'source_kind': 'dom', 'html': html,
        'url': 'https://example.test/', 'html_sha256': hashlib.sha256(html.encode()).hexdigest()}))
    stub = tmp_path / 'blueprobe.py'  # Explicit text search must not run the accessibility observer.
    stub.write_text("""def observe_accessibility(capture):
    raise AssertionError('text search must not perform another DOM parse')


def observe_resources(capture):
    raise AssertionError('text search must not perform a resource parse')


def new_report():
    return {'records': [], 'unknown': []}


def inspect(source, pages, records_out=None):
    rows = []
    for key, url, group, html in pages:
        report = source.parse(html, url)
        if records_out is not None:
            records_out.extend(report['records'])
        rows.append({'group': group, 'records': len(report['records']), 'unknown': len(report['unknown'])})
    return rows
""")
    result = module.replay(snapshot, stub, 'Add')
    assert result['schema'] == 'btk-dom-replay/1'
    assert result['blueprobe_sha256'] == hashlib.sha256(stub.read_bytes()).hexdigest()
    assert result['groups'] == [{'group': 'saved-dom', 'records': 1, 'unknown': 0}] and len(result['hits']) == 1
    assert result['live_page_executed'] is False


def test_replay_resource_observations_are_opt_in_and_reuse_validated_receipt(tmp_path):
    html = '<main id="page"><button aria-controls="page">Open</button></main>'
    snapshot = tmp_path / 'dom.json'
    snapshot.write_text(json.dumps({'schema': 'btk-browser-dom/1', 'source_kind': 'dom',
        'html': html, 'url': 'https://example.test/', 'html_sha256': hashlib.sha256(html.encode()).hexdigest()}))
    stub = tmp_path / 'observer.py'
    stub.write_text("""def new_report():
    raise AssertionError('text search must not run')


def inspect(*args, **kwargs):
    raise AssertionError('text search must not run')


def observe_accessibility(capture):
    return {'received_html': capture['html']}


def observe_resources(capture):
    return {'received_html': capture['html']}
""")
    default = module.replay(snapshot, stub)
    assert default['accessibility'] == {'received_html': html}
    assert 'resources' not in default
    combined = module.replay(snapshot, stub, include_resources=True)
    assert combined == {**default, 'resources': {'received_html': html}}
    with pytest.raises(ValueError, match='cannot be combined'):
        module.replay(snapshot, stub, 'Open', include_resources=True)
    rejected = cli_args.run_cli(SCRIPT, snapshot, '--blueprobe', stub, '--find', 'Open', '--include-resources',
                                python_options=('-S',), timeout=5)
    assert rejected.returncode == 2
