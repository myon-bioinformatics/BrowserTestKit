"""Keep runtime, distribution, and development on the same Python floor, and installed modules working for consumers."""
import importlib.util, json, subprocess, sys, zipfile
from pathlib import Path
import tomllib

import pytest

from btklib.json_structure import parse_toon
from btklib.vendor_sources import cli_args
import fleet_check

ROOT = Path(__file__).resolve().parents[2]


def test_metadata_has_one_runtime_floor():
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    assert project['project']['requires-python'] == '>=3.12'
    assert project['project'].get('dependencies', []) == []
    assert project['project'].get('optional-dependencies', {}) == {}
    assert 'pillow' not in str(project['dependency-groups']['dev'])
    assert 'pytest>=9.0.3' in project['dependency-groups']['dev']
    # pyproject.toml's groups (resolved in uv.lock) are the only dependency list; no requirements-*.txt copies.
    assert not list(ROOT.glob('requirements*.txt'))


def test_lock_has_no_pillow():
    lock = tomllib.loads((ROOT / 'uv.lock').read_text())
    assert lock["requires-python"] == ">=3.12"
    assert lock.get("supported-markers", []) == []
    names = {package['name'] for package in lock['package']}
    assert 'pillow' not in names
    for package in lock['package']:
        version = tuple(map(int, package['version'].split('.')))
        if package['name'] == 'pytest':
            assert version >= (9, 0, 3)


def test_built_wheel_metadata_when_present():
    from email.parser import Parser
    import zipfile

    wheels = list((ROOT / 'dist').glob('*.whl'))
    if not wheels:
        import pytest
        pytest.skip('Run uv build first to inspect the distributable metadata')
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            path = next(p for p in archive.namelist() if p.endswith('.dist-info/METADATA'))
            metadata = Parser().parsestr(archive.read(path).decode())
            backend = next(p for p in archive.namelist()
                           if p.endswith('/share/browsertestkit/png/png.py'))
            license_path = backend.rsplit('/', 1)[0] + '/png-LICENSE'
            assert archive.read(backend) == (ROOT / 'vendor/png.py').read_bytes()
            assert archive.read(license_path) == (ROOT / 'vendor/png-LICENSE').read_bytes()
            observer = next(p for p in archive.namelist()
                            if p.endswith('/share/browsertestkit/yourself/yourself.py'))
            observer_license = observer.rsplit('/', 1)[0] + '/yourself-LICENSE'
            assert archive.read(observer) == (ROOT / 'vendor/yourself.py').read_bytes()
            assert archive.read(observer_license) == (ROOT / 'vendor/yourself-LICENSE').read_bytes()
        assert metadata['Requires-Python'] == '>=3.12'
        assert metadata.get_all('Requires-Dist') is None


@pytest.mark.parametrize('layout', ['target', 'prefix'])
def test_built_wheel_image_diff_outside_checkout(tmp_path, layout):
    """Install the actual wheel and exercise PNGs, not just --help, without PIL."""
    import subprocess
    import sys
    import sysconfig

    wheels = sorted((ROOT / 'dist').glob('*.whl'))
    if not wheels:
        pytest.skip('Run uv build first to exercise the installed CLI')
    for index, wheel in enumerate(wheels):
        target = tmp_path / f'installed-{index}'
        subprocess.run(['uv', 'pip', 'install', '--python', sys.executable, '--no-deps', '--no-index',
                        '--' + layout, str(target), str(wheel)],
                       check=True, capture_output=True, timeout=60)
        module_path = target if layout == 'target' else sysconfig.get_path(
            'purelib', vars={'base': str(target), 'platbase': str(target)})
        # -S bypasses site packages; only the distribution just installed is visible.
        env = cli_args.build_env({'PYTHONPATH': str(module_path)})
        fixtures = ROOT / 'tests/fixtures/image_diff'
        golden = parse_toon((fixtures / 'golden.toon').read_text(encoding='utf-8'))
        for name, left, right in [('identical', 'identical_a.png', 'identical_b.png'),
                                  ('red_rect', 'red_rect_a.png', 'red_rect_b.png')]:
            result = cli_args.run_cli('btklib.image_diff', fixtures / left, fixtures / right,
                                      python_options=('-S', '-m'), cwd=tmp_path, env=env, timeout=30)
            assert result.returncode == golden[name]['returncode'], result.stderr
            assert result.stdout.strip() == golden[name]['stdout']
            assert result.stderr == ''
        program = (
            'from btklib import image_backend, image_diff, browser_matrix; '
            'from pathlib import Path; import sys; '
            'backend = image_backend.load_backend(); '
            'assert backend is image_diff.load_backend() is browser_matrix.load_backend(); '
            'image = image_diff.load(sys.argv[1]); '
            'w, h, rows = browser_matrix.decode_png(Path(sys.argv[1]).read_bytes()); '
            'assert image.size == (w, h) and image.tobytes() == b"".join(rows)'
        )
        result = cli_args.run_cli('-c', program, fixtures / 'identical_a.png',
                                  python_options=('-S',), cwd=tmp_path, env=env, timeout=30)
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('layout', ['target', 'prefix'])
def test_built_wheel_resource_meter_outside_checkout(tmp_path, layout):
    """Exercise the packaged observation provider under -S and both wheel layouts."""
    import sysconfig

    wheels = sorted((ROOT / 'dist').glob('*.whl'))
    if not wheels:
        pytest.skip('Run uv build first to exercise the installed meter')
    target = tmp_path / 'installed'
    install = cli_args.run_command(cli_args.Command((
        'uv', 'pip', 'install', '--python', sys.executable, '--no-deps', '--no-index',
        '--' + layout, str(target), str(wheels[-1]))), timeout=60)
    assert install.returncode == 0, install.stderr
    module_path = target if layout == 'target' else sysconfig.get_path(
        'purelib', vars={'base': str(target), 'platbase': str(target)})
    env = cli_args.build_env({'PYTHONPATH': str(module_path)})
    output = tmp_path / 'measurement.json'
    for code in (0, 7):
        result = cli_args.run_cli('btklib.nano_resources', output, '--',
                                  sys.executable, '-S', '-c', f'raise SystemExit({code})',
                                  python_options=('-S', '-m'), cwd=tmp_path, env=env, timeout=30)
        assert result.returncode == code, result.stderr
        report = json.loads(output.read_text())
        assert report['returncode'] == code
        if sys.platform in ('linux', 'darwin'):
            assert report['peak_process_rss_bytes']['value'] > 0
            assert report['cpu_seconds']['status'] == 'measured'
    program = (
        'from btklib import evidence_gif, nano_resources, vendor_sources; '
        'import sys; '
        'assert evidence_gif.cli_args is nano_resources.cli_args is vendor_sources.cli_args; '
        'assert "_btklib_cli_args" not in sys.modules'
    )
    result = cli_args.run_cli('-c', program, python_options=('-S',), cwd=tmp_path, env=env, timeout=30)
    assert result.returncode == 0, result.stderr


def test_removed_shared_tools_are_not_reintroduced_by_layout_migration():
    """Consolidating specialists into btklib must preserve the #153 deletions."""
    import json

    removed = {
        'app_digest_comment.py', 'fetch_member.py', 'gh_identity.py',
        'gh_ops.py', 'git_commit.py', 'publish_check.py', 'py_matrix.py',
        'pytest_brief.py', 'recreate_locked_vendor.py', 'repo_overview.py',
        'btk_checkout.py',
    }
    for directory in ('scripts', 'btklib'):
        assert not {p.name for p in (ROOT / directory).glob('*.py')} & removed
    lock = json.loads((ROOT / 'vendor.lock.json').read_text())
    assert not {Path(entry['destination']).name for entry in lock['files']} & removed


# Only the root single-file module and btklib package are distributed.
# check_png, check_evidence, check_capture_evidence, write_capture_evidence, probe_capture_rejections, page_inspect
# are btk.py now (check-png, ..., observe): their files were removed on purpose. fetch/plan/js-search/pw-test
# live in btklib (archive_fetch, install_plan, js_search, pw_test) since #447.
SPECIALISTS = ('app_comparison app_digest btk_events evidence_board image_backend image_diff jsonl_digest '
          'mirror_check page_text platform_adapter platform_probe pytest_btk_events terminal_browser').split()


def test_canonical_modules_are_distributed():
    assert (ROOT / 'btk.py').is_file() and not (ROOT / 'tools').exists()
    for name in SPECIALISTS:
        assert (ROOT / 'btklib' / (name + '.py')).is_file(), name
    for wheel in (ROOT / 'dist').glob('*.whl'):
        with zipfile.ZipFile(wheel) as archive:
            assert {'btk.py', 'btklib/__init__.py'} | {'btklib/' + name + '.py' for name in SPECIALISTS} <= set(archive.namelist())
            assert not {name + '.py' for name in SPECIALISTS} & set(archive.namelist())


@pytest.mark.parametrize('runtime', ['python', 'node'])
def test_inspection_runs_current_privacy_and_error_contract(tmp_path, runtime):
    # Node runs btk.py through vendor/py_launch.cjs (page_inspect.py/.cjs and btk.cjs are gone).
    script = ROOT / 'btk.py'
    options = {'env': cli_args.build_env({'PYTHON': sys.executable, 'BTK_PYTHON': sys.executable}), 'timeout': 60}
    if runtime == 'python':
        run = lambda *args: cli_args.run_cli(script, *args, **options)
    else:
        node = fleet_check.node()
        assert node, 'Node 26+ is required for the launcher entry'
        run = lambda *args: cli_args.run_node(ROOT / 'vendor' / 'py_launch.cjs', '--env-var', 'BTK_PYTHON', '--site',
                                              script, *args, node=node, **options)
    snapshot = {'schema': 'btk-page-observe/1', 'elements': [],
                'url': 'http://127.0.0.1:8765/a?token=private-value#private-fragment'}
    path = tmp_path / 'old.json'
    path.write_text(json.dumps(snapshot))
    done = run('compare', path, path, '--json')
    assert done.returncode == 0 and json.loads(done.stdout)['left_url'] == 'http://127.0.0.1:8765/a'
    assert 'private-value' not in done.stdout + done.stderr
    assert 'private-fragment' not in done.stdout + done.stderr
    assert run('unknown', '--json').returncode == 2


def test_python_api_including_private_helpers():
    spec = importlib.util.spec_from_file_location('btk_inspect', ROOT / 'btk.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tree = {'shadowRoots': [{'shadowRootType': 'open'}, {'shadowRootType': 'closed'},
                            {'shadowRootType': 'user-agent'}]}
    assert module.count_shadow_roots(tree) == {
        'open': 1, 'closed': 1, 'user_agent': 1, 'count': 2, 'truncated': False}
    assert module.parse_step('goto:http://127.0.0.1:8765/a?q=secret')['url'].endswith('?q=secret')


def test_installed_canonical_modules_outside_checkout(tmp_path):
    wheels = sorted((ROOT / 'dist').glob('*.whl'))
    if not wheels:
        pytest.skip('Build the wheel first to exercise installed package')
    target = tmp_path / 'installed'
    subprocess.run(['uv', 'pip', 'install', '--python', sys.executable, '--no-deps', '--no-index',
                    '--target', str(target), str(wheels[-1])], check=True,
                   capture_output=True, timeout=60)
    env = cli_args.build_env({'PYTHONPATH': str(target)})
    for name in SPECIALISTS:
        done = cli_args.run_cli('btklib.' + name, '--help', python_options=('-S', '-m'), cwd=tmp_path, env=env, timeout=60)
        assert done.returncode == 0, (name, done.stderr)
    snapshot = tmp_path / 'snapshot.json'
    snapshot.write_text(json.dumps({'schema': 'btk-page-observe/1', 'elements': [],
                                   'url': 'http://127.0.0.1:8765/?q=private-value'}))
    done = cli_args.run_cli('btk', 'compare', snapshot, snapshot, '--json',
                            python_options=('-S', '-m'), cwd=tmp_path, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)['left_url'] == 'http://127.0.0.1:8765/'
    assert 'private-value' not in done.stdout


def test_root_btk_runs_without_the_package(tmp_path):
    script = tmp_path / "btk.py"
    script.write_bytes((ROOT / "btk.py").read_bytes())
    assert not (tmp_path / "btklib").exists()
    env = cli_args.build_env({"PYTHONPATH": ""})
    result = cli_args.run_cli(script, "operations", "--json", python_options=("-I", "-S"), cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["ok"] is True
    assert "scenario" not in {row["name"] for row in json.loads(result.stdout)["items"]}
