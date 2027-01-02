"""Route trails: shared navigation, execution, URL contracts and real-browser runs."""

import asyncio, copy, importlib.util, json, subprocess, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from btklib.vendor_sources import cli_args
from btklib.json_structure import parse_toon
import fleet_check

ROOT = Path(__file__).resolve().parents[2]


# minimum=0: any Node starts vendor/py_launch.cjs, which enforces its own Node floor.
@pytest.mark.skipif(not fleet_check.node(minimum=0), reason="node unavailable")
@pytest.mark.parametrize("tool,invalid", [("route_trail", False), ("route_trail", True),
                                         ("hit_probe", False), ("hit_probe", True)])
def test_node_launcher_preserves_python_cli(tool, invalid, tmp_path):
    """The replacement Node entry point preserves output, errors and exit codes."""
    if tool == "route_trail":
        args = ["🦄" if invalid else "🏠 ↔ 🗺", "--registry",
                str(ROOT / "fixtures/route_trail.toon"), "--json"]
    else:
        saved = tmp_path / "map.json"
        saved.write_text(json.dumps({"map": ["110", "110"]}), encoding="utf-8")
        args = ["factorize", str(saved), "--rank", "0" if invalid else "2"]
    script = ROOT / "btklib" / f"{tool}.py"
    env = cli_args.build_env({"BTK_PYTHON": sys.executable})
    direct = cli_args.run_cli(script, *args, python_options=("-S",), env=env, timeout=30)
    bridged = cli_args.run_command(cli_args.node_command(ROOT / "vendor/py_launch.cjs", "--env-var", "BTK_PYTHON", script, *args,
                                                         node=fleet_check.node(minimum=0), probe=False), env=env, timeout=30)
    assert direct.returncode == (2 if invalid else 0)
    assert (bridged.returncode, bridged.stdout, bridged.stderr) == (
        direct.returncode, direct.stdout, direct.stderr)


# ═══ · route trail ═══════════════════════════════════════════════════════════════════════════════════════

spec = importlib.util.spec_from_file_location("route_trail", ROOT / "btklib" / "route_trail.py")
route_trail = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(route_trail)

ROUTE_FIXTURE = ROOT / "fixtures" / "route_trail.toon"
CATALOG = parse_toon(ROUTE_FIXTURE.read_text(encoding="utf-8"))
LEGACY_JSON = json.dumps({row["route"]: row["emoji"] for row in CATALOG["pages"]}, ensure_ascii=False)
REGISTRY = route_trail.load_registry(LEGACY_JSON)
DART = """const pageEmojis = <String, String>{
  '/': '🏠',
  '/hub': '🗺️',
  '/screen1': '🌍',
};
const pageRouteAliases = <String, String>{
  '/old-hub': '/hub',
};"""


@pytest.mark.parametrize(("trail", "routes"), [
    ("🏠 → 🗺", ["/", "/hub"]),
    ("🏠 ↔ 🗺", ["/", "/hub", "/"]),
    ("🏠→🗺→🌍↔🕒", ["/", "/hub", "/screen1", "/tools/time", "/screen1"]),
    ("🏠 -> 🗺 <-> 🌍", ["/", "/hub", "/screen1", "/hub"]),
    ("🗺", ["/hub"]),
])
def test_trail_grammar(trail, routes):
    assert [r["route"] for r in route_trail.resolve(trail, REGISTRY)] == routes


def test_one_native_catalog_preserves_both_registry_contracts():
    native = route_trail.load_registry(ROUTE_FIXTURE.read_text(), name=str(ROUTE_FIXTURE))
    assert native == route_trail.load_registry(json.dumps(CATALOG))
    assert route_trail.load_registry(ROUTE_FIXTURE.read_text()) == native
    for trail in ("🏠→🗺", "🏠↔🗺", "🗺️→🌍→🕒", "🏠→🗺→🌍↔🕒"):
        for hashing in (True, False):
            rich = route_trail.resolve(trail, native, hash_routing=hashing)
            legacy = route_trail.resolve(trail, REGISTRY, hash_routing=hashing)
            assert [{key: row[key] for key in ("emoji", "route", "url")} for row in rich] == legacy
    assert route_trail.resolve("@home↔@hub", native) == route_trail.resolve("🏠↔🗺", native)
    assert not (ROOT / "fixtures/route_trail_registry.json").exists()
    assert not (ROOT / "fixtures/route_trail_execution.json").exists()


@pytest.mark.parametrize("text", ["schema: wrong\npages[0]:\n", "schema: route-trail/1\npages[2]:\n", "schema: route-trail/1\nschema: route-trail/1\npages[0]:\n"])
def test_malformed_native_catalog_is_not_a_legacy_map(text):
    with pytest.raises(ValueError):
        route_trail.load_registry(text, name="bad.toon")


def test_variation_selector_is_ignored_both_ways():
    """EMOJI_VARIATION_SELECTOR: a typed 🗺 (no U+FE0F) must find the registered 🗺️, and vice versa."""
    assert "️" in "🗺️" and "️" not in "🗺"
    assert route_trail.resolve("🗺", REGISTRY)[0]["route"] == route_trail.resolve("🗺️", REGISTRY)[0]["route"]


def test_urls_for_hash_and_path_routing():
    assert route_trail.resolve("🏠→🗺", REGISTRY, base="https://x.github.io/app/")[1]["url"] == "https://x.github.io/app/#/hub"
    assert route_trail.resolve("🗺", REGISTRY, base="https://x/app/", hash_routing=False)[0]["url"] == "https://x/app/hub"


def test_dart_map_literal_and_alias_values_are_skipped():
    registry = route_trail.load_registry(DART)
    assert registry == {"🏠": "/", "🗺": "/hub", "🌍": "/screen1"}
    assert route_trail.load_registry(DART, map_name="pageEmojis") == registry
    with pytest.raises(ValueError, match="map not found"):
        route_trail.load_registry(DART, map_name="missing")


@pytest.mark.parametrize(("text", "message"), [
    ('{"/a": "🗺", "/b": "🗺️"}', "two routes"),   # collide once the selector is removed
    ('{"a": "b"}', "/route"),
    ("no pairs here", "no /route"),
])
def test_bad_registries(text, message):
    with pytest.raises(ValueError, match=message):
        route_trail.load_registry(text)


@pytest.mark.parametrize(("text", "options", "message"), [
    ('{"/a":"🏠","/a":"🌍"}', {}, "duplicate JSON key"),
    ('{"map":{"/a":"🏠","/a":"🌍"}}', {"map_name": "map"}, "duplicate JSON key"),
    (r'{"/a":"\ud800"}', {}, "unpaired surrogate"),
    ('{"map":{"/a":"🏠"},"ignored":NaN}', {"map_name": "map"}, "non-finite"),
    ('{"map":{"/a":"🏠"},"ignored":1e999}', {"map_name": "map"}, "non-finite"),
    ('[{"/a":"🏠"}]', {"name": "bad.json"}, "must be an object"),
])
def test_json_registry_rejects_ambiguous_input(text, options, message):
    with pytest.raises(ValueError, match=message):
        route_trail.load_registry(text, **options)


@pytest.mark.parametrize(("trail", "message"), [
    ("🏠 → 🦄", "unknown page emoji: 🦄"),
    ("→ 🏠", "alternate"),
    ("🏠 → ", "alternate"),
    ("🏠 →→ 🗺", "alternate"),
])
def test_bad_trails(trail, message):
    with pytest.raises(ValueError, match=message):
        route_trail.resolve(trail, REGISTRY)


@pytest.mark.parametrize("native", [False, True])
def test_cli(tmp_path, capsys, native):
    if native:
        registry = str(ROUTE_FIXTURE)
    else:
        saved = tmp_path / "legacy.json"
        saved.write_text(LEGACY_JSON, encoding="utf-8")
        registry = str(saved)
    assert route_trail.main(["🏠 ↔ 🗺", "--registry", registry, "--base", "https://x/"]) == 0
    assert capsys.readouterr().out.splitlines() == ["https://x/#/", "https://x/#/hub", "https://x/#/"]
    assert route_trail.main(["🗺", "--registry", registry, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["route"] == "/hub"
    assert route_trail.main(["🦄", "--registry", registry]) == 2
    assert "unknown page emoji" in capsys.readouterr().err


# ═══ · route trail browser ═══════════════════════════════════════════════════════════════════════════════
# Real browsers exercise shared navigation, readiness and resumable execution.

BASE = (ROOT / "fixtures" / "route_trail_delayed.html").as_uri()
BROWSER_CASES = (
    pytest.param("chromium", None, id="desktop-chromium"),
    pytest.param("firefox", None, id="desktop-firefox"),
    pytest.param("webkit", None, id="desktop-webkit"),
    pytest.param("chromium", "Pixel 7", id="mobile-chromium-pixel-7"),
    pytest.param("webkit", "iPhone 13", id="mobile-webkit-iphone-13"),
)


def registry():
    return route_trail.load_registry((ROOT / "fixtures" / "route_trail.toon").read_text())


@pytest.mark.browser
@pytest.mark.parametrize(("browser_name", "device_name"), BROWSER_CASES)
def test_walk_resume_and_failure(browser_name, device_name, tmp_path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        try:
            page = browser.new_page(**(pw.devices[device_name] if device_name else {}))
            def check(page, step):
                assert page.url == step["url"]
                assert page.locator("#page").inner_text() == step["ready"]["text"]
                assert page.locator("#visits").inner_text() == str(step["index"] + 1)
                page.screenshot(path=str(tmp_path / f"{step['index']:03}.png"), full_page=True)
            iterator = route_trail.walk_steps(page, "🏠 → @hub → 🌍 → 🏠", registry(), base=BASE,
                check=check)
            first = next(iterator)
            assert first["index"] == 0
            page.evaluate("window.retained = 42")
            steps = [first, *iterator]
            assert [s["route"] for s in steps] == ["/", "/hub", "/screen1", "/"]
            assert all(s["verification"] == "url+marker" for s in steps)
            assert page.evaluate("window.retained") == 42
            assert page.locator("#visits").inner_text() == "4"
            shots = sorted(tmp_path.glob("*.png"))
            assert len(shots) == 4
            assert all(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in shots)
            identities = [page.locator("#page").inner_text().split(maxsplit=1)[0],
                          page.title().rsplit(maxsplit=1)[-1]]
            for displayed_emoji in identities:  # Leading and trailing title conventions.
                assert route_trail.resolve(displayed_emoji, registry(), base=BASE)[0]["url"] == page.url
            bad = registry()
            bad["@hub"]["ready"]["text"] = "Never rendered"
            with pytest.raises(route_trail.TrailExecutionError) as err:
                route_trail.walk(page, "@home → @hub → @world", bad, base=BASE, timeout_ms=250)
            receipt = err.value.receipt
            assert receipt["schema"] == "route-trail-run/1" and not receipt["ok"]
            assert receipt["completed"] == 1 and receipt["total"] == 3
            assert [s["route"] for s in receipt["steps"]] == ["/"]
            assert receipt["steps"][0]["observed_url"] == BASE + "#/"
            assert receipt["error"]["index"] == 1
            assert receipt["error"]["route"] == "/hub"
            assert receipt["error"]["phase"] == "ready"
            assert page.url.endswith("#/hub")
        finally:
            browser.close()


@pytest.mark.browser
@pytest.mark.parametrize(("browser_name", "device_name"), BROWSER_CASES)
def test_async_walk(browser_name, device_name, tmp_path):
    from playwright.async_api import async_playwright
    async def run():
        async with async_playwright() as pw:
            browser = await getattr(pw, browser_name).launch()
            try:
                page = await browser.new_page(**(pw.devices[device_name] if device_name else {}))
                async def check(page, step):
                    await asyncio.sleep(0)
                    assert page.url == step["url"]
                    assert await page.locator("#page").inner_text() == step["ready"]["text"]
                    assert await page.locator("#visits").inner_text() == str(step["index"] + 1)
                    if step["index"] == 0:
                        await page.evaluate("window.retained = 42")
                    assert await page.evaluate("window.retained") == 42
                    await page.screenshot(path=str(tmp_path / f"{step['index']:03}.png"), full_page=True)
                result = await route_trail.awalk(page, "🏠 ↔ 🗺️", registry(), base=BASE, check=check)
                assert result["ok"] and result["completed"] == 3
                route_trail.validate_receipt(route_trail.resolve("🏠 ↔ 🗺️", registry(), base=BASE), result)
                assert [s["route"] for s in result["steps"]] == ["/", "/hub", "/"]
                assert all(s["verification"] == "url+marker" for s in result["steps"])
                shots = sorted(tmp_path.glob("*.png"))
                assert len(shots) == 3
                assert all(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in shots)
                bad = registry()
                bad["@hub"]["ready"]["text"] = "Never rendered"
                with pytest.raises(route_trail.TrailExecutionError) as err:
                    await route_trail.awalk(page, "@home → @hub → @world", bad, base=BASE, timeout_ms=250)
                receipt = err.value.receipt
                assert receipt["schema"] == "route-trail-run/1" and not receipt["ok"]
                assert receipt["completed"] == 1 and receipt["total"] == 3
                assert [s["route"] for s in receipt["steps"]] == ["/"]
                assert receipt["steps"][0]["observed_url"] == BASE + "#/"
                assert receipt["error"]["index"] == 1
                assert receipt["error"]["route"] == "/hub"
                assert receipt["error"]["phase"] == "ready"
                assert page.url.endswith("#/hub")
            finally:
                await browser.close()
    asyncio.run(run())


@pytest.mark.browser
@pytest.mark.parametrize("backend", ("python", "python-async"))
def test_cli_run_from_stdlib_parent(backend):
    child = cli_args.run_cli(ROOT / "btklib/route_trail.py", "🏠 ↔ 🌍",
                             "--registry", ROOT / "fixtures/route_trail.toon", "--base", BASE,
                             "--run", "--backend", backend, "--json", python_options=("-S",), timeout=30)
    assert child.returncode == 0, child.stdout + child.stderr
    result = json.loads(child.stdout)
    route_trail.validate_receipt(route_trail.resolve("🏠 ↔ 🌍", registry(), base=BASE), result)
    assert result["ok"] and result["completed"] == 3
    assert all(s["verification"] == "url+marker" for s in result["steps"])


@pytest.mark.browser
@pytest.mark.parametrize("backend", ("python", "python-async"))
def test_run_plan_viewport_and_page_checks(tmp_path, backend):
    """🩺 A phone-sized page: an uncaught page error or content wider than the window fails that step (opt-in)."""
    pages = {"ok": "<p>ok</p>", "wide": '<div style="width:2000px">wide</div>',
             "broken": '<p>broken</p><script>throw new Error("boom")</script>'}
    steps = {}
    for name, body in pages.items():
        (tmp_path / f"{name}.html").write_text(f"<!doctype html><meta name=viewport content='width=device-width'>{body}")
        steps[name] = {"emoji": name[0], "route": "/" + name, "url": (tmp_path / f"{name}.html").as_uri()}
    phone = {"width": 390, "height": 844}
    plan = lambda *names: [dict(steps[n]) for n in names]
    assert route_trail.run_plan(plan("ok", "wide", "broken"), backend=backend, viewport=phone)["ok"]   # off by default
    passed = route_trail.run_plan(plan("ok"), backend=backend, viewport=phone, page_checks=True)
    assert passed["ok"] and passed["completed"] == 1
    for name, message in (("wide", "horizontal overflow: "), ("broken", "page error: ")):
        failed = route_trail.run_plan(plan("ok", name), backend=backend, viewport=phone, page_checks=True)
        assert (failed["ok"], failed["completed"], failed["error"]["index"], failed["error"]["phase"]) == (False, 1, 1, "verify")
        assert failed["error"]["message"].startswith(message), failed["error"]
    assert "390px window" in route_trail.run_plan(plan("wide"), backend=backend, viewport=phone,
                                                  page_checks=True)["error"]["message"]


@pytest.mark.parametrize("viewport", ("wide", "390", "390x", "x844"))
def test_cli_rejects_a_malformed_viewport(viewport):
    child = cli_args.run_cli(ROOT / "btklib/route_trail.py", "🏠", "--registry", ROOT / "fixtures/route_trail.toon",
                             "--run", "--viewport", viewport, "--page-checks", python_options=("-S",), timeout=30)
    assert child.returncode == 2 and "--viewport must be WxH" in child.stderr


@pytest.mark.parametrize("bad", [{"width": 0, "height": 800}, {"width": 390}, {"width": 390.0, "height": 800}, [390, 800]])
def test_run_plan_rejects_bad_viewport_before_the_runtime(monkeypatch, bad):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("runtime started"))
    step = {"emoji": "🏠", "route": "/", "url": BASE}
    with pytest.raises(ValueError, match="viewport"):
        route_trail.run_plan([step], viewport=bad)
    with pytest.raises(ValueError, match="page_checks"):
        route_trail.run_plan([step], page_checks="yes")


@pytest.mark.parametrize(("field", "bad", "message"), [
    ("backend", "unknown", "invalid backend"),
    ("backend", [], "invalid backend"),
    ("backend", {}, "invalid backend"),
    ("browser", "unknown", "invalid backend"),
    ("browser", [], "invalid backend"),
    ("page_checks", None, "page_checks"),
    ("page_checks", "true", "page_checks"),
    ("page_checks", 1, "page_checks"),
])
def test_worker_and_parent_reject_invalid_runtime_options_before_dispatch(monkeypatch, field, bad, message):
    import builtins

    original_import = builtins.__import__

    def guard(name, *args, **kwargs):
        if name.startswith("playwright"):
            pytest.fail("invalid options reached browser import")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("runtime started"))
    steps = [{"emoji": "🏠", "route": "/", "url": BASE}]
    request = {"backend": "python", "browser": "chromium", "steps": steps,
               "timeout_ms": 1000, field: bad}
    with pytest.raises(ValueError, match=message):
        route_trail._worker(request)
    with pytest.raises(ValueError, match=message):
        route_trail.run_plan(steps, **{field: bad})


@pytest.mark.parametrize(("backend", "failure"), [
    ("python", None),
    ("python", ValueError),
    ("python", KeyboardInterrupt),
    ("python-async", None),
    ("python-async", ValueError),
    ("python-async", KeyboardInterrupt),
    ("python-async", asyncio.CancelledError),
])
def test_worker_closes_browser_before_exiting_playwright(monkeypatch, backend, failure):
    events = []
    navigation_error = failure("navigation interrupted") if failure else None

    def close():
        events.append("close")
        raise OSError("close failed")

    is_async = backend == "python-async"
    call = AsyncMock if is_async else Mock
    page = SimpleNamespace(url=BASE, goto=call(return_value=None, side_effect=navigation_error), wait_for_url=call())
    browser = SimpleNamespace(new_page=call(return_value=page), close=call(side_effect=close))
    playwright = SimpleNamespace(chromium=SimpleNamespace(launch=call(return_value=browser)))
    context = MagicMock()
    if is_async:
        context.__aenter__.return_value = playwright
        context.__aexit__.side_effect = lambda *exc: events.append("exit")
        api = SimpleNamespace(async_playwright=Mock(return_value=context))
        monkeypatch.setitem(sys.modules, "playwright.async_api", api)
    else:
        context.__enter__.return_value = playwright
        context.__exit__.side_effect = lambda *exc: events.append("exit")
        api = SimpleNamespace(sync_playwright=Mock(return_value=context))
        monkeypatch.setitem(sys.modules, "playwright.sync_api", api)

    steps = [{"emoji": "🏠", "route": "/", "url": BASE}]
    request = {"backend": backend, "browser": "chromium", "steps": steps, "timeout_ms": 1000}
    if failure in (KeyboardInterrupt, asyncio.CancelledError):
        with pytest.raises(failure) as raised:
            route_trail._worker(request)
        assert raised.value is navigation_error
    else:
        receipt = route_trail.validate_receipt(steps, route_trail._worker(request))
        assert receipt["ok"] is False
        if failure is None:
            assert receipt["completed"] == 1
            assert receipt["error"] == {"phase": "cleanup", "message": "close failed"}
        else:
            assert receipt["completed"] == 0
            assert receipt["error"]["phase"] == "navigate"
            assert receipt["error"]["message"] == "navigation interrupted"
            assert receipt["cleanup_error"] == "close failed"
    assert events == ["close", "exit"]


# ═══ · route trail execution ═════════════════════════════════════════════════════════════════════════════

spec_route_trail_execution=importlib.util.spec_from_file_location('trail_execution',ROOT/'btklib/route_trail.py')
m=importlib.util.module_from_spec(spec_route_trail_execution);spec_route_trail_execution.loader.exec_module(m)
# CATALOG is loaded once from the canonical native fixture above.
REG=m.load_registry(json.dumps(CATALOG))
LEGACY={'🏠':'/','🗺':'/hub'}
class Page:
    def __init__(self):self.url='about:blank';self.visits=[]
    def goto(self,url,**kwargs):self.url=url;self.visits.append(url)
    def wait_for_url(self,predicate,**kwargs):assert predicate(self.url)
class AsyncPage(Page):
    async def goto(self,url,**kwargs):return super().goto(url,**kwargs)
    async def wait_for_url(self,predicate,**kwargs):return super().wait_for_url(predicate,**kwargs)

def test_ids_and_emojis_produce_identical_plans_and_keep_metadata():
    a=m.resolve('@home ↔ @hub',REG);b=m.resolve('🏠 ↔ 🗺',REG)
    assert a==b and [r['id'] for r in a]==['home','hub','home']
    assert a[1]['title']=='Hub' and a[1]['ready']['text']=='🗺️ Hub'
    a[0]['ready']['text']='mutated'
    assert a[2]['ready']['text']=='🏠 Home' and REG['@home']['ready']['text']=='🏠 Home'

@pytest.mark.parametrize('mutation',[
 lambda d:d['pages'].append(copy.deepcopy(d['pages'][0])),
 lambda d:d['pages'][1].update(emoji='🏠️'),
 lambda d:d['pages'][1].update(id='home'),
 lambda d:d['pages'][1].update(ready={'selector':'#page','script':'bad'}),
 lambda d:d['pages'][1].update(ready={'selector':''}),
 lambda d:d.update(unknown=True),
 lambda d:d['pages'][0].update(id='not an id'),
])
def test_invalid_catalogs_rejected(mutation):
    d=copy.deepcopy(CATALOG);mutation(d)
    with pytest.raises(ValueError):m.load_registry(json.dumps(d))

def test_full_plan_validation_precedes_navigation():
    p=Page()
    with pytest.raises(ValueError):m.walk(p,'🏠 → 🦄',LEGACY)
    with pytest.raises(ValueError):m.walk(p,'🏠',LEGACY,base='javascript:bad')
    assert p.visits==[]
    with pytest.raises(ValueError):m.validate_steps(m.resolve('🏠',LEGACY),0)
    with pytest.raises(ValueError):m.resolve('→'.join(['🏠']*1001),LEGACY)


def test_hooks_are_ordered_and_caller_page_remains_owned():
    p=Page();seen=[]
    result=m.walk(p,'🏠 ↔ 🗺',LEGACY,ready=lambda p,s:seen.append(('ready',s['index'])),check=lambda p,s:seen.append(('check',s['index'])))
    assert result['ok'] and result['completed']==3
    assert seen==[('ready',0),('check',0),('ready',1),('check',1),('ready',2),('check',2)]
    assert m.walk(p,'🏠',LEGACY)['ok'] and len(p.visits)==4
    assert all(s['verification']=='url' for s in result['steps'])


def test_pause_and_custom_navigation_keep_same_page():
    p=Page();it=m.walk_steps(p,'🏠 → 🗺',LEGACY,navigate=lambda p,s:p.goto(s['url']))
    assert next(it)['index']==0 and len(p.visits)==1
    p.retained='keep';assert next(it)['index']==1 and p.retained=='keep'
    with pytest.raises(StopIteration):next(it)


def test_failed_check_preserves_only_verified_prefix():
    p=Page()
    def check(p,s):return s['index']!=1
    with pytest.raises(m.TrailExecutionError) as caught:m.walk(p,'🏠 → 🗺 → 🏠',LEGACY,check=check)
    r=caught.value.receipt
    assert r['completed']==1 and r['total']==3 and not r['ok']
    assert r['error']['index']==1 and r['error']['phase']=='verify'
    assert len(p.visits)==2


def test_sync_rejects_async_hook_without_silently_ignoring_it():
    async def hook(p,s):return True
    with pytest.raises(m.TrailExecutionError,match='use awalk'):m.walk(Page(),'🏠',LEGACY,ready=hook)


def test_async_iterator_awaits_hooks_and_preserves_page_state():
    async def run():
        p=AsyncPage();order=[]
        async def ready(p,s):await asyncio.sleep(0);order.append(s['index'])
        it=m.awalk_steps(p,'🏠 → 🗺',LEGACY,ready=ready)
        assert (await anext(it))['index']==0 and p.visits==['http://localhost:8080/#/']
        p.retained='keep';assert (await anext(it))['index']==1 and p.retained=='keep'
        assert order==[0,1]
        with pytest.raises(StopAsyncIteration):await anext(it)
        assert (await m.awalk(p,'🏠',LEGACY))['ok']
    asyncio.run(run())


def test_cleanup_failure_does_not_hide_primary_failure():
    r=m._receipt([],2,{'phase':'ready','message':'primary'})
    m._record_cleanup_failure(r, RuntimeError('cleanup'))
    assert r['error']['message']=='primary'
    assert r['cleanup_error']=='cleanup'


def test_bridge_is_one_process_and_checks_receipt(monkeypatch):
    steps=m.resolve('🏠 ↔ 🗺',LEGACY);calls=[]
    def run(cmd,**kw):
        calls.append((cmd,kw));request=json.loads(kw['input']);rows=[{**s,'index':i,'status':'passed','verification':'url','observed_url':s['url']} for i,s in enumerate(request['steps'])]
        return SimpleNamespace(stdout=json.dumps(m._receipt(rows,len(rows))),stderr='',returncode=0)
    monkeypatch.setattr(subprocess,'run',run)
    result=m.run_plan(steps)
    assert result['ok'] and len(calls)==1 and calls[0][0][0]==sys.executable and 'cwd' not in calls[0][1]
    assert calls[0][1]['timeout']==120 and 'shell' not in calls[0][1]


def _verified_receipt(plan):
    return m._receipt([{**step, 'index': i, 'status': 'passed',
                        'verification': 'url+marker' if step.get('ready') else 'url',
                        'observed_url': step['url']}
                       for i, step in enumerate(copy.deepcopy(plan))], len(plan))


def test_receipt_replay_accepts_complete_and_failed_prefix_without_navigation():
    plan = m.resolve('@home ↔ @hub', REG)
    receipt = _verified_receipt(plan)
    before = copy.deepcopy((plan, receipt))
    assert m.validate_receipt(plan, receipt) == receipt
    prefix = m._receipt(receipt['steps'][:1], len(plan), {
        'phase': 'ready', 'message': 'missing marker', 'index': 1, 'route': plan[1]['route']})
    assert not m.validate_receipt(plan, prefix)['ok']
    cleanup = m._receipt(receipt['steps'], len(plan), {'phase': 'cleanup', 'message': 'close failed'})
    assert not m.validate_receipt(plan, cleanup)['ok']
    assert (plan, receipt) == before


def test_empty_exception_message_preserves_failed_prefix_in_replay_and_bridge(monkeypatch):
    page = Page()
    plan = m.resolve('🏠 ↔ 🗺', LEGACY)

    def check(page, step):
        if step['index'] == 1:
            raise AssertionError()

    with pytest.raises(m.TrailExecutionError) as caught:
        m.walk(page, '🏠 ↔ 🗺', LEGACY, check=check)
    receipt = caught.value.receipt
    assert receipt['completed'] == 1 and not receipt['ok']
    assert receipt['error'] == {'index': 1, 'route': '/hub', 'phase': 'verify',
                                'message': '', 'type': 'AssertionError'}
    assert m.validate_receipt(plan, receipt) is receipt
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        stdout=json.dumps(receipt), stderr='', returncode=1))
    assert m.run_plan(plan) == {**receipt, 'backend': 'python', 'browser': 'chromium', 'exit_code': 1}
    assert page.visits == [step['url'] for step in plan[:2]]


def test_empty_cleanup_message_preserves_completed_steps_in_failed_receipt():
    plan = m.resolve('🏠 ↔ 🗺', LEGACY)
    receipt = m.walk(Page(), '🏠 ↔ 🗺', LEGACY)
    verified = copy.deepcopy(receipt['steps'])

    m._record_cleanup_failure(receipt, RuntimeError())
    assert m.validate_receipt(plan, receipt) is receipt
    assert not receipt['ok'] and receipt['completed'] == len(plan)
    assert receipt['steps'] == verified
    assert receipt['error'] == {'phase': 'cleanup', 'message': ''}


@pytest.mark.parametrize('error', [
    {'message': ''},
    {'phase': '', 'message': ''},
    {'phase': None, 'message': ''},
    {'phase': False, 'message': ''},
    {'phase': 'verify'},
    {'phase': 'verify', 'message': None},
    {'phase': 'verify', 'message': False},
])
def test_failure_receipt_requires_nonempty_phase_and_string_message(error):
    plan = m.resolve('🏠 ↔ 🗺', LEGACY)
    with pytest.raises(ValueError, match='phase and message'):
        m.validate_receipt(plan, m._receipt([], len(plan), error))


@pytest.mark.parametrize('mutate', [
    lambda r: r.update(total=True),
    lambda r: r.update(completed=True),
    lambda r: r['steps'][0].update(index=False),
    lambda r: r['steps'][1].update(id='home'),
    lambda r: r['steps'][1].update(title='Wrong title'),
    lambda r: r['steps'][1].pop('ready'),
    lambda r: r['steps'][1]['ready'].update(text='Wrong marker'),
    lambda r: r['steps'][1].update(verification='url'),
    lambda r: r['steps'][1].pop('verification'),
    lambda r: r['steps'][1].update(observed_url=r['steps'][0]['url']),
    lambda r: r['steps'].__setitem__(2, copy.deepcopy(r['steps'][1])),
    lambda r: r['steps'].reverse(),
    lambda r: r.update(completed=0, steps=[]),
    lambda r: r.update(error={'phase': 'cleanup', 'message': 'failed'}),
    lambda r: r.update(ok=False, error={'phase': 'ready', 'message': 'failed', 'index': 1, 'route': '/hub'}),
    lambda r: r.update(exit_code=1),
])
def test_receipt_mutations_are_rejected_by_replay_and_process_bridge(monkeypatch, mutate):
    plan = m.resolve('@home ↔ @hub', REG)
    receipt = _verified_receipt(plan)
    original = copy.deepcopy((plan, receipt))
    changed = copy.deepcopy(receipt)
    mutate(changed)
    with pytest.raises(ValueError):
        m.validate_receipt(plan, changed)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        stdout=json.dumps(changed), stderr='', returncode=0))
    result = m.run_plan(plan)
    assert not result['ok'] and result['completed'] == 0 and result['error']['phase'] == 'protocol'
    assert (plan, receipt) == original


@pytest.mark.parametrize('raw',[
 '{"schema":"route-trail-run/1","ok":true,"total":3,"completed":0,"steps":[]}',
 'not json',
 json.dumps({'schema':'route-trail-run/1','ok':False,'total':3,'completed':0,'steps':[]}),
])
def test_invalid_or_stale_runtime_success_is_not_accepted(monkeypatch,raw):
    monkeypatch.setattr(subprocess,'run',lambda *a,**kw:SimpleNamespace(stdout=raw,stderr='failed runtime',returncode=0))
    r=m.run_plan(m.resolve('🏠 ↔ 🗺',LEGACY));assert not r['ok'] and r['error']['phase']=='protocol'



@pytest.mark.parametrize('prefix', [
    '"ok":false,',
    '"extra":NaN,',
    '"extra":1e400,',
    r'"extra":"\ud800",',
])
def test_runtime_rejects_ambiguous_json_receipts(monkeypatch, prefix):
    plan = m.resolve('🏠', LEGACY)
    raw = '{' + prefix + json.dumps(_verified_receipt(plan))[1:]
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: SimpleNamespace(
        stdout=raw, stderr='', returncode=0))
    result = m.run_plan(plan)
    assert not result['ok'] and result['completed'] == 0
    assert result['error']['phase'] == 'protocol'


def test_runtime_rejects_invalid_utf8(monkeypatch):
    def run(*args, **kwargs):
        assert kwargs['errors'] == 'strict'
        raise UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid start byte')
    monkeypatch.setattr(subprocess, 'run', run)
    result = m.run_plan(m.resolve('🏠', LEGACY))
    assert not result['ok'] and result['error']['phase'] == 'protocol'


@pytest.mark.parametrize('raw', [
    '{"steps":[],"steps":[]}',
    '{"steps":[],"extra":NaN}',
    '{"steps":[{"index":99,"index":0}]}',
])
def test_worker_rejects_ambiguous_json_before_dispatch(monkeypatch, capsys, raw):
    import io
    monkeypatch.setattr(sys, 'stdin', io.StringIO(raw))
    monkeypatch.setattr(m, '_worker', lambda request: pytest.fail('invalid JSON reached worker'))
    assert m._worker_main() == 1
    result = json.loads(capsys.readouterr().out)
    assert not result['ok'] and result['completed'] == result['total'] == 0
    assert result['error']['phase'] == 'setup'


@pytest.mark.parametrize('raw', [
    '{"steps":null}',
    '{"steps":42}',
    '{"steps":{}}',
    '{"steps":"not a plan"}',
])
def test_worker_malformed_json_reports_setup_failure(monkeypatch, capsys, raw):
    import io
    monkeypatch.setattr(sys, 'stdin', io.StringIO(raw))
    assert m._worker_main() == 1
    result = json.loads(capsys.readouterr().out)
    assert not result['ok'] and result['completed'] == 0
    assert result['total'] == 0 and result['error']['phase'] == 'setup'


def test_overall_deadline_and_cli_failure_are_reported(monkeypatch,capsys):
    def timeout(*a,**kw):raise subprocess.TimeoutExpired(a[0],kw['timeout'])
    monkeypatch.setattr(subprocess,'run',timeout)
    assert m.main(['@home','--registry',str(ROOT/'fixtures/route_trail.toon'),'--run','--json'])==1
    r=json.loads(capsys.readouterr().out);assert not r['ok'] and r['error']['phase']=='process'


@pytest.mark.parametrize('trail', ['🏠 ↔ 🌍', '🏠 ↔ @world', '@home ↔ 🌍', '🏠→@world→🏠'])
def test_emoji_and_id_arguments_are_interchangeable(trail, capsys):
    assert m.main([trail, '--registry', str(ROOT/'fixtures/route_trail.toon'), '--json']) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == m.resolve('@home ↔ @world', REG)


def test_multicodepoint_emoji_is_a_whole_identity():
    catalog = {'schema':'route-trail/1','pages':[
        {'id':'coder','emoji':'👩🏽‍💻','route':'/coder'},
        {'id':'flag','emoji':'🇯🇵','route':'/flag'},
        {'id':'key','emoji':'1️⃣','route':'/key'},
    ]}
    registry = m.load_registry(json.dumps(catalog))
    assert [s['route'] for s in m.resolve('👩🏽‍💻 → 🇯🇵 → 1️⃣', registry)] == ['/coder','/flag','/key']
    with pytest.raises(ValueError, match='unknown'):
        m.resolve('👩‍💻', registry)  # Skin tone and ZWJ are not discarded.


# ═══ · execution url contract ════════════════════════════════════════════════════════════════════════════
# Expected URL decisions and preflight side effects for the route trail.

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'btklib' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trail = load('route_trail')

def python_calls(fn, cases):
    out = []
    for args in cases:
        try:
            out.append({'ok': True, 'value': fn(*args)})
        except Exception as error:
            out.append({'ok': False, 'error': str(error)})
    return out

VALID = [
    'http://a:1/', 'http://a:65535/', 'http://a:00001/',
    'https://localhost:443/x?q=1#f', 'HTTP://A/', 'http://example.com./',
    'http://127.0.0.1:65535/', 'http://0.0.0.0/', 'http://255.255.255.255/',
    'http://[::1]:65535/', 'https://[2001:db8::1]/',
    'http://[::ffff:192.0.2.1]:80/', 'http://[1:2:3:4:5:6:7:8]/',
    'file:///tmp/a', 'file://localhost/tmp/a', 'FILE:///C:/temp/a',
    'http://a/日本語?q=絵文字😀#内容', 'http://a/?next=http://b:99999/',
    'http://a/' + '😀' * (4096 - len('http://a/')),
]
INVALID = [
    'http://a:0/', 'http://a:00000/', 'http://a:65536/', 'http://a:99999/',
    'http://[::1]:0/', 'http://[::1]:65536/', 'http://a:-1/', 'http://a:+80/',
    'http://a:/', 'http://a:123456/', 'http://a:８０/', 'http://a:80:90/',
    'http://[::::]/', 'http://[1.2.3.4]/', 'http://[1:2:3]/',
    'http://[1:2:3:4:5:6:7:8:9]/', 'http://[::ffff:999.0.0.1]/',
    'http://[fe80::1%25eth0]/', 'http://::1/', 'http://[::1/', 'http://[::1]]/',
    'http://a b/', 'http://a\t/', 'http://a\n/', 'http://a/\n', 'http://a/\r',
    'http://a/\u00a0', 'http://a/\u2003', 'http://a/\ufeff', 'http://a/\x00',
    'http://a/\u0085', 'http://a/\\b', 'http://a\\@b/',
    'http://user:pass@a/', 'http://a%2fb/', 'http://a%00/', 'http://a<b/',
    'http://a>b/', 'http://a^b/', 'http://a|b/', 'http://a_b/', 'http://a"b/',
    'http:///a/', 'http:///', 'http://?a/', 'http://#a/', 'http:/a/', '//a/',
    'http://.a/', 'http://a..b/', 'http://-a/', 'http://a-/', 'http://a../',
    'http://256.0.0.1/', 'http://1.2.3.999/', 'http://127.1/', 'http://2130706433/',
    'http://0177.0.0.1/', 'http://0x7f.0.0.1/', 'http://example.123/', 'http://0x/',
    'http://xn--a/', 'https://例え.jp/', 'http://xn--r8jz45g.jp/',
    'http://' + 'a'*64 + '/', 'http://' + '.'.join(['a'*63]*4) + '/',
    'file:/tmp/a', 'file://', 'file://remote/tmp/a', 'file://localhost:80/tmp/a',
    'ftp://a/', 'javascript:alert(1)', ' http://a/',
    'http://a/' + '😀' * (4097 - len('http://a/')),
]


def step(url):
    return {'emoji': '🏠', 'route': '/', 'url': url}


@pytest.mark.parametrize('url,expected', [(u, True) for u in VALID] + [(u, False) for u in INVALID])
def test_python_expected_url_decisions(url, expected):
    if expected:
        assert trail.validate_steps([step(url)]) == [step(url)]
    else:
        with pytest.raises(ValueError, match='execution URLs'):
            trail.validate_steps([step(url)])


def test_port_boundaries_have_expected_decisions():
    urls = [f'http://{host}:{port}/' for host in ('a', '127.0.0.1', '[::1]')
            for port in (0, 1, 65534, 65535, 65536, 99999)]
    expected = [port in (1, 65534, 65535) for _ in range(3)
                for port in (0, 1, 65534, 65535, 65536, 99999)]
    cases = [[[step(u)]] for u in urls]
    assert [r['ok'] for r in python_calls(trail.validate_steps, cases)] == expected


@pytest.mark.parametrize('bad_url', INVALID)
def test_invalid_later_step_prevents_python_navigation_and_process(monkeypatch, bad_url):
    plan = [step('http://localhost/'), step(bad_url)]
    monkeypatch.setattr(trail, 'resolve', lambda *a, **kw: plan)
    class Page:
        def goto(self, *a, **kw):
            pytest.fail('navigation began before whole-plan validation')
    def run(*a, **kw):
        pytest.fail('runtime subprocess began before whole-plan validation')
    monkeypatch.setattr(subprocess, 'run', run)
    with pytest.raises(ValueError):
        trail.walk(Page(), 'unused', {})
    with pytest.raises(ValueError):
        asyncio.run(trail.awalk(Page(), 'unused', {}))
    for backend in ('python', 'python-async'):
        with pytest.raises(ValueError):
            trail.run_plan(plan, backend=backend)
