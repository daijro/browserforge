"""BrowserForge 1's API, now on the new engine: same classes, signatures and output shape."""

import json
from dataclasses import asdict

import pytest

from browserforge.download import Download, DownloadIfNotExists, IsDownloaded
from browserforge.fingerprints import (
    Fingerprint,
    FingerprintGenerator,
    NavigatorFingerprint,
    Screen,
    ScreenFingerprint,
)
from browserforge.headers import Browser, HeaderGenerator
from browserforge.injectors.utils import InjectFunction, only_injectable_headers


def test_fingerprint_generator():
    fp = FingerprintGenerator(browser='firefox', os='windows').generate()
    assert isinstance(fp, Fingerprint)
    assert isinstance(fp.screen, ScreenFingerprint) and isinstance(fp.navigator, NavigatorFingerprint)
    assert 'Firefox/' in fp.navigator.userAgent and 'Windows' in fp.navigator.userAgent
    assert fp.headers['User-Agent'] == fp.navigator.userAgent  # 1.x title-cased HTTP/2 names
    assert fp.navigator.language == fp.navigator.languages[0]
    assert fp.screen.width > 0 and fp.videoCard.renderer
    assert json.loads(fp.dumps())['navigator']['userAgent'] == fp.navigator.userAgent
    assert asdict(fp)['fonts'] == fp.fonts


def test_generate_overrides_and_screen():
    gen = FingerprintGenerator(browser=('chrome', 'edge'))
    for _ in range(10):
        fp = gen.generate(os='windows', screen=Screen(min_width=1900))
        assert fp.screen.width >= 1900
        assert 'Chrome/' in fp.navigator.userAgent


def test_non_strict_relaxes_and_strict_raises():
    # No Safari runs on Windows: 1.x relaxed the constraints in order instead of failing.
    fp = FingerprintGenerator(browser='safari', os='windows').generate()
    assert fp.navigator.userAgent
    with pytest.raises(ValueError):
        FingerprintGenerator(browser='safari', os='windows', strict=True).generate()
    # A screen no device has is relaxed first.
    fp = FingerprintGenerator().generate(screen=Screen(min_width=10_000))
    assert fp.screen.width < 10_000


def test_locale_the_data_lacks_is_still_honoured():
    fp = FingerprintGenerator(locale='ja-JP').generate()
    assert fp.navigator.languages == ['ja-JP']
    assert fp.headers['Accept-Language'].startswith('ja-JP')


def test_http1():
    fp = FingerprintGenerator(http_version=1).generate()
    assert 'User-Agent' in fp.headers and 'Te' not in fp.headers


def test_header_generator():
    h = HeaderGenerator(browser='chrome', os='macos').generate()
    assert 'Chrome/' in h['User-Agent'] and 'Macintosh' in h['User-Agent']
    assert h['sec-ch-ua-platform'] == '"macOS"'
    assert h['Sec-Fetch-Mode'] == 'navigate'
    h = HeaderGenerator().generate(browser=[Browser('firefox', min_version=153)], locale=['de-DE', 'de'])
    assert 'Firefox/153' in h['User-Agent'] and h['Accept-Language'] == 'de-DE,de;q=0.5'
    h = HeaderGenerator(http_version=1).generate()
    assert 'User-Agent' in h
    h = HeaderGenerator().generate(request_dependent_headers={'Referer': 'https://example.com/'})
    assert h['Referer'] == 'https://example.com/'
    ua = h['User-Agent']
    assert HeaderGenerator().generate(user_agent=ua)['User-Agent'] == ua


def test_header_generator_relaxes():
    h = HeaderGenerator(browser='safari', os='windows').generate()
    assert h['User-Agent']
    with pytest.raises(ValueError):
        HeaderGenerator(browser='safari', os='windows', strict=True).generate()
    with pytest.raises(ValueError):
        Browser('chrome', min_version=5, max_version=4)


def test_order_headers():
    hg = HeaderGenerator()
    h = hg.generate(browser='firefox')
    shuffled = dict(reversed(list(h.items())))
    assert list(hg.order_headers(shuffled)) == list(hg.order_headers(h))


def test_injector_script():
    fp = FingerprintGenerator(browser='chrome').generate()
    script = InjectFunction(fp)
    assert fp.navigator.userAgent in script
    headers = only_injectable_headers(fp.headers, 'chrome')
    assert not any(k.lower().startswith('sec-fetch') or k.lower() == 'priority' for k in headers)


def test_download_functions_are_no_ops():
    with pytest.warns(DeprecationWarning):
        Download(headers=True, fingerprints=True)
    DownloadIfNotExists(headers=True)
    assert IsDownloaded()
