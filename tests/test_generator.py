"""The Generator on the fixture release (synthetic devices exported by fp-process itself)."""

import gzip
import json
import shutil
import zipfile
from collections import Counter

import pytest

from browserforge import (
    DataError,
    Dataset,
    Generator,
    InvalidConstraints,
    InvalidNode,
    RestrictiveConstraints,
    Screen,
)
from browserforge.__main__ import main
from browserforge.headers import Browser

from .conftest import FIXTURE

BROWSERS = {'chrome', 'firefox', 'safari', 'edge', 'opera'}


def test_generate_meets_the_conditions(gen):
    for browser, os in [('chrome', 'windows'), ('firefox', 'linux'), ('safari', 'ios'), ('edge', 'windows')]:
        for _ in range(20):
            fp = gen.generate(browser=browser, os=os)
            assert (fp.browser, fp.os) == (browser, os)
            assert fp.headers.get('user-agent' if fp.http_version == '2' else 'User-Agent') == fp.user_agent
            assert fp.source == 'network' and fp.data_tag == '2026.12.01'


def test_every_browser_can_be_generated(gen):
    assert set(gen.values('client.browser')) == BROWSERS
    for browser in BROWSERS:
        assert gen.generate(browser=browser).browser == browser


def test_alternatives_and_aliases(gen):
    seen = Counter(gen.generate(browser=('chrome', 'firefox'), os=['win', 'mac']).browser for _ in range(200))
    assert set(seen) == {'chrome', 'firefox'}
    for _ in range(50):
        assert gen.generate(os=['win', 'mac']).os in ('windows', 'macos')


def test_browser_version_bounds(gen):
    for _ in range(30):
        fp = gen.generate(browser=Browser('chrome', min_version=158))
        assert fp.browser == 'chrome' and fp.browser_version >= 158
    # bounds bind only their own browser
    both = [gen.generate(browser=[Browser('chrome', max_version=157), 'firefox']) for _ in range(100)]
    assert all(fp.browser_version <= 157 for fp in both if fp.browser == 'chrome')
    assert {fp.browser for fp in both} == {'chrome', 'firefox'}
    with pytest.raises(InvalidConstraints):
        gen.generate(browser=Browser('chrome', min_version=999))


def test_conditions(gen):
    for _ in range(20):
        fp = gen.generate(conditions={'hardwareConcurrency': lambda n: n >= 12, 'cpu.arch': 'x86'})
        assert fp.nodes['hardwareConcurrency'] >= 12 and fp.nodes['cpu.arch'] == 'x86'
        fp = gen.generate(conditions={'videoCard.renderer': lambda r: 'NVIDIA' in r})
        assert 'NVIDIA' in fp.get('videoCard.renderer')
        fp = gen.generate(conditions={'screen.width': (1920, 2560)})
        assert fp.get('screen.width') in (1920, 2560)


def test_screen_and_locale(gen):
    for _ in range(20):
        fp = gen.generate(screen=Screen(max_width=500))
        assert fp.get('screen.width') <= 500 and fp.device == 'mobile'
        fp = gen.generate(locale='de', http_version=2)
        assert fp.nodes['navigator.languages'][0].startswith('de')
        assert fp.headers['accept-language'].startswith('de')
    with pytest.raises(ValueError):
        Screen(min_width=10, max_width=5)


def test_primary_language_agrees_with_the_preference_list(gen):
    for _ in range(20):
        fp = gen.generate(locale='de')
        assert fp.get('navigator.language') == fp.get('navigator.languages.0') == 'de-DE'
    assert gen.trace('navigator.language', locale='de') == [('de-DE', 1.0)]
    conditions = {'navigator.language': 'fr-FR'}
    fp = gen.generate(conditions=conditions)
    assert fp.get('navigator.languages.0') == 'fr-FR'
    assert gen.probability(locale='de', conditions=conditions) == 0


def test_errors(gen):
    with pytest.raises(InvalidNode):
        gen.generate(conditions={'nope': 1})
    with pytest.raises(InvalidConstraints):
        gen.generate(browser='netscape')
    with pytest.raises(RestrictiveConstraints):
        gen.generate(browser='safari', os='windows')
    assert gen.probability(browser='safari', os='windows') == 0
    with pytest.raises(ValueError):  # both subclass ValueError, as fpgen's did
        gen.generate(browser='safari', os='android')
    with pytest.raises(ValueError):
        gen.generate(source='elsewhere')


def test_trace_matches_sampling(gen):
    """trace() is exact; the frequencies of unconditioned draws, filtered, should agree with it."""
    draws = [gen.generate() for _ in range(6000)]
    for target, condition in [('gpu.model', {'os': 'macos'}), ('client.browser', {'os': 'windows'})]:
        key, want = next(iter(condition.items()))
        kept = [fp for fp in draws if fp.os == want]
        counts = Counter(fp.get(target) for fp in kept)
        traced = gen.trace(target, **{key: want})
        assert abs(sum(p for _, p in traced) - 1) < 1e-9
        for value, p in traced:
            assert abs(counts[value] / len(kept) - p) < 0.04, (target, value)


def test_trace_of_a_path_and_probability(gen):
    widths = gen.trace('screen.width', device='mobile')
    assert all(isinstance(w, int) and w < 1000 for w, _ in widths)
    assert abs(sum(p for _, p in widths) - 1) < 1e-9
    assert gen.trace('cpu.arch', os='macos') == [('arm', 1.0)]
    share = gen.probability(browser='firefox', gpu='any')
    assert 0 < share < 1
    assert abs(share - dict(gen.trace('client.browser', gpu='any'))['firefox']) < 1e-12
    # with the default gpu='hardware', probability is the joint share and trace the conditional one
    hardware = gen.probability(gpu='hardware')
    assert abs(gen.probability(browser='firefox') / hardware - dict(gen.trace('client.browser'))['firefox']) < 1e-12


def test_seeds_reproduce(dataset):
    a = [Generator(dataset, seed=99).generate(browser='chrome').to_dict() for _ in range(3)]
    b = [Generator(dataset, seed=99).generate(browser='chrome').to_dict() for _ in range(3)]
    assert a == b
    g = Generator(dataset, seed=99)
    assert len({g.generate().dumps() for _ in range(20)}) > 1


# Headers ------------------------------------------------------------------------------------------


def test_headers_agree_with_the_fingerprint(gen, dataset):
    for _ in range(200):
        fp = gen.generate(http_version=2)
        h = fp.headers
        assert h['user-agent'] == fp.user_agent
        ua_data = fp.nodes.get('userAgentData')
        if fp.browser in ('chrome', 'edge', 'opera'):
            brands = ', '.join(f'"{b["brand"]}";v="{b["version"]}"' for b in ua_data['brands'])
            assert h['sec-ch-ua'] == brands
            assert h['sec-ch-ua-mobile'] == ('?1' if ua_data['mobile'] else '?0')
            assert h['sec-ch-ua-platform'] == f'"{ua_data["platform"]}"'
            assert h['sec-fetch-user'] == '?1'
        else:
            assert not any(k.startswith('sec-ch-ua') for k in h)
        if fp.browser == 'safari':
            assert 'sec-fetch-user' not in h
        if fp.browser == 'firefox':
            assert h['te'] == 'trailers'
        assert h['sec-fetch-site'] == 'none' and h['sec-fetch-mode'] == 'navigate'
        langs = (
            fp.nodes['navigation.languages']
            if 'navigation.languages' in fp.nodes
            else fp.nodes['navigator.languages']
        )
        assert h['accept-language'].startswith(langs[0])
        own = fp.nodes['network.navigationHeaderOrder']
        assert [k for k in h if k in own] == [k for k in own if k in h]
        general = dataset.headers_order[fp.browser if fp.browser in dataset.headers_order else 'chrome']
        assert set(h) <= set(own) | set(general)


def test_browser_without_header_data_falls_back_to_its_engine(gen):
    """Opera is in the fixture's fingerprints but not its header network: Chromium headers, Opera's UA."""
    fp = gen.generate(browser='opera')
    assert fp.headers['user-agent'] == fp.user_agent and 'OPR/' in fp.user_agent
    assert '"Opera"' in fp.headers['sec-ch-ua']


def test_http_version(gen):
    assert gen.generate(http_version=2).http_version == '2'
    fp = gen.generate(http_version=1)
    assert fp.http_version == '1.1' and fp.headers['User-Agent'] == fp.user_agent
    assert 'user-agent' not in fp.headers


def test_standalone_headers(gen):
    h = gen.headers(http_version=2, browser='firefox', os='windows', locale=['fr-FR', 'fr', 'en'])
    assert 'Firefox/' in h['user-agent'] and 'Windows' in h['user-agent']
    assert h['accept-language'] == 'fr-FR,fr;q=0.7,en;q=0.3'
    h = gen.headers(http_version=2, browser=Browser('chrome', min_version=158))
    assert 'Chrome/158' in h['user-agent']
    ua = h['user-agent']
    assert gen.headers(http_version=2, user_agent=ua)['user-agent'] == ua
    with pytest.raises(InvalidConstraints):
        gen.headers(conditions={'nope': 'x'})
    # The header network draws browser and OS independently; the user agent must still agree.
    for _ in range(30):
        ua = gen.headers(http_version=2, browser='safari', os='ios')['user-agent']
        assert 'iPhone' in ua or 'iPad' in ua
    with pytest.raises(RestrictiveConstraints):
        gen.headers(http_version=2, browser='safari', os='windows')


def test_standalone_chromium_platform_matches_user_agent(dataset):
    headers = Generator(dataset, seed=36).headers(browser='chrome', os='macos')
    assert 'Macintosh' in headers['user-agent']
    assert headers['sec-ch-ua-platform'] == '"macOS"'


# Real devices -------------------------------------------------------------------------------------


def test_devices_source(gen, dataset):
    rows = dataset.devices()
    assert len(rows) == 1500
    for _ in range(20):
        fp = gen.generate(browser='firefox', os='linux', source='devices')
        assert fp.source == 'devices' and (fp.browser, fp.os) == ('firefox', 'linux')
        assert fp.nodes in rows
        nav = fp.nodes['network.navigation']
        assert fp.http_version == ('1.1' if nav['httpVersion'].startswith('1') else '2')
        h = {k.lower(): v for k, v in fp.headers.items()}
        if fp.http_version == '1.1':
            assert 'User-Agent' in fp.headers
        assert set(nav['headers']) <= set(h)  # everything the device sent, as it sent it
        assert h['user-agent'] == nav['headers']['user-agent'] == fp.user_agent
        own = fp.nodes['network.navigationHeaderOrder']
        assert [k for k in h if k in own] == [k for k in own if k in h]
        assert h['sec-fetch-user'] == '?1'  # the recording (an iframe) has none
        assert list(h).index('sec-fetch-user') == list(h).index('sec-fetch-site') + 1
    h1 = [gen.generate(source='devices', http_version=1) for _ in range(5)]
    assert all(fp.http_version == '1.1' and 'User-Agent' in fp.headers for fp in h1)
    traced = dict(gen.trace('client.os', browser='safari', source='devices'))
    expected = Counter(r['client.os'] for r in rows if r['client.browser'] == 'safari')
    total = sum(expected.values())
    assert traced == {k: v / total for k, v in expected.items()}
    with pytest.raises(InvalidConstraints):
        gen.generate(browser='netscape', source='devices')
    with pytest.raises(RestrictiveConstraints):
        gen.generate(browser='safari', os='windows', source='devices')


def test_devices_need_the_private_file(tmp_path):
    for name in ('fingerprint-network-definition.zip', 'header-network-definition.zip', 'headers-order.json'):
        shutil.copy(FIXTURE / name, tmp_path / name)
    g = Generator(tmp_path, seed=1)
    assert g.generate().user_agent
    with pytest.raises(DataError, match='not public'):
        g.generate(source='devices')
    g = Generator(tmp_path, devices=FIXTURE / 'devices.jsonl.gz', seed=1)
    assert g.generate(source='devices').source == 'devices'


# Data formats -------------------------------------------------------------------------------------


def test_compact_data_draws_the_same(dataset, tmp_path):
    manifest = dataset.write_compact(tmp_path)
    assert set(manifest['files']) == {'fingerprint.json.gz', 'headers.json.gz', 'headers-order.json'}
    compact = Dataset.load(tmp_path)
    assert compact.tag == dataset.tag
    a, b = Generator(dataset, seed=5), Generator(compact, seed=5)
    for kwargs in [{}, {'browser': 'firefox'}, {'os': 'ios'}, {'conditions': {'cpu.arch': 'arm'}}]:
        assert a.generate(**kwargs).to_dict() == b.generate(**kwargs).to_dict()
        assert a.trace('screen', **kwargs) == b.trace('screen', **kwargs)
    # deterministic bytes, so a rebuild of the same release publishes the same package
    again = tmp_path / 'again'
    assert dataset.write_compact(again)['files'] == manifest['files']


def test_format_1_releases_get_client_nodes_from_the_user_agent():
    """A release exported before fp-process added the client.* nodes (tests/fixtures/format1)."""
    old = Generator(FIXTURE.parent / 'format1', seed=3)
    assert set(old.values('client.browser')) == BROWSERS
    for target, expected in (('client.os', 'ios'), ('client.device', 'mobile')):
        assert expected in old.values(target)
    fp = old.generate(browser='safari', os='ios')
    assert 'iPhone' in fp.user_agent or 'iPad' in fp.user_agent
    fp = old.generate(browser='firefox', os='linux')
    assert (fp.browser, fp.os) == ('firefox', 'linux') and 'Firefox/' in fp.user_agent


def test_rejects_tampered_and_unknown_data(tmp_path):
    for p in FIXTURE.iterdir():
        shutil.copy(p, tmp_path / p.name)
    manifest = json.loads((tmp_path / 'manifest.json').read_text())
    (tmp_path / 'manifest.json').write_text(json.dumps({**manifest, 'format': 99}))
    with pytest.raises(DataError, match='newer'):
        Dataset.load(tmp_path)
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    (tmp_path / 'headers-order.json').write_text('{}')
    with pytest.raises(DataError, match='sha256'):
        Dataset.load(tmp_path)
    with pytest.raises(DataError):
        Dataset.load(tmp_path / 'missing')


def test_devices_file_rows(dataset):
    with gzip.open(FIXTURE / 'devices.jsonl.gz', 'rt') as f:
        first = json.loads(f.readline())
    assert set(first) == {'client', 'nodes'}
    assert set(first['client']) == {'browser', 'browserVersion', 'os', 'device'}


# CLI ----------------------------------------------------------------------------------------------


def test_cli(capsys):
    assert (
        main(['generate', '--data', str(FIXTURE), '--seed', '1', '--browser', 'firefox', '--count', '2']) == 0
    )
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and all(json.loads(x)['nodes']['client.browser'] == 'firefox' for x in lines)
    assert main(['trace', 'cpu.arch', '--data', str(FIXTURE), '--os', 'macos']) == 0
    assert capsys.readouterr().out.split('\t')[1].strip() == '"arm"'
    assert main(['trace', 'client.browser', '--data', str(FIXTURE), '--condition', 'cpu.arch="arm"']) == 0
    capsys.readouterr()
    assert main(['generate', '--data', str(FIXTURE), '--browser', 'netscape']) == 1
    assert 'browserforge:' in capsys.readouterr().err
    assert main(['info', '--data', str(FIXTURE)]) == 0
    assert json.loads(capsys.readouterr().out)['tag'] == '2026.12.01'


def test_gpu_hardware_by_default_software_on_request(gen):
    from browserforge.core import gpu as G

    assert {G.kind(c) for c in gen.values('videoCard')} >= {'hardware', 'software'}
    for _ in range(200):
        assert G.kind(gen.generate().nodes.get('videoCard')) in ('hardware', None)
    for os in ('windows', 'linux'):
        for _ in range(20):
            fp = gen.generate(os=os, gpu='software')
            assert G.kind(fp.nodes['videoCard']) == 'software' and fp.os == os
    renderer = gen.generate(os='windows', browser='chrome', gpu='software').get('videoCard.renderer')
    assert 'Basic Render Driver' in renderer
    assert 'llvmpipe' in gen.generate(os='linux', browser='firefox', gpu='software').get('videoCard.renderer')
    with pytest.raises(RestrictiveConstraints):  # Apple devices always have a GPU
        gen.generate(os='macos', gpu='software')
    with pytest.raises(ValueError):
        gen.generate(gpu='quantum')
    assert gen.probability(gpu='software') < gen.probability(gpu='any') == pytest.approx(1)
    assert gen.probability(gpu='hardware') + gen.probability(gpu='software') == pytest.approx(1)
    assert dict(gen.trace('client.os', gpu='software')).keys() <= {'windows', 'linux'}
