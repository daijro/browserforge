import copy

import pytest

from browserforge import Generator
from browserforge.core.consistency import audit, problems

from .conftest import FIXTURE


@pytest.fixture(scope='module')
def generator():
    return Generator(FIXTURE, seed=11)


def test_generated_fingerprints_agree_with_themselves(generator):
    report = audit(generator, 3000)
    assert report['classes'] > 5
    assert report['failed'] == 0, report['problems']


def _broken(fp, edit):
    fp = copy.deepcopy(fp)
    edit(fp)
    return problems(fp)


def test_contradictions_are_caught(generator):
    chrome = generator.generate(browser='chrome', os='windows')
    firefox = generator.generate(browser='firefox', os='linux')
    assert problems(chrome) == [] and problems(firefox) == []

    def set_node(name, value):
        return lambda fp: fp.nodes.__setitem__(name, value)

    def set_screen(**values):
        return lambda fp: fp.nodes['screen'].update(values)

    assert 'navigator.platform names another OS' in _broken(chrome, set_node('platform', 'MacIntel'))
    assert 'Direct3D renderer outside Windows' in _broken(
        firefox, set_node('videoCard', {'vendor': 'Intel', 'renderer': 'ANGLE (Intel, Direct3D11 vs_5_0 ps_5_0, D3D11)'})
    )
    assert 'desktop with a phone-sized screen' in _broken(chrome, set_screen(width=384, availWidth=384))
    assert 'desktop window with no outer size' in _broken(chrome, set_screen(outerWidth=0))
    basic = {'vendor': 'Google Inc. (Microsoft)',
             'renderer': 'ANGLE (Microsoft, Microsoft Basic Render Driver (0x0000008C) Direct3D11 vs_5_0 ps_5_0, D3D11)'}
    other = {**(chrome.nodes.get('webgl') or {}), 'renderer': 'Another GPU'}
    assert 'webgl readout of another GPU' in _broken(chrome, set_node('webgl', other))
    assert 'GPU without its WebGL readout' in _broken(chrome, set_node('webgl', None))
    assert 'software renderer where a GPU was asked for' in _broken(chrome, set_node('videoCard', basic))
    assert 'desktop window larger than its screen' in _broken(chrome, set_screen(outerWidth=99999))
    assert 'desktop window too small to browse in' in _broken(chrome, set_screen(outerWidth=159, outerHeight=27))
    assert 'window with no page area' in _broken(chrome, set_screen(innerHeight=0))
    assert 'impossible deviceMemory' in _broken(firefox, set_node('deviceMemory', 8))
    assert 'client hints outside Chromium' in _broken(firefox, lambda fp: fp.headers.__setitem__('sec-ch-ua', '"x"'))
    assert 'Chromium without userAgentData' in _broken(chrome, set_node('userAgentData', None))
    assert 'rebranded Chromium' in _broken(chrome, set_node('userAgentData', {
        **chrome.nodes['userAgentData'], 'brands': [{'brand': 'Yandex', 'version': '26'}]}))  # fmt: skip
    assert 'sec-ch-ua-platform names another OS' in _broken(
        chrome, lambda fp: fp.headers.__setitem__('sec-ch-ua-platform', '"Linux"')
    )
    assert 'userAgentData brand version differs from the user agent' in _broken(chrome, set_node('userAgentData', {
        **chrome.nodes['userAgentData'],
        'brands': [{'brand': 'Google Chrome', 'version': '1'}, {'brand': 'Chromium', 'version': '1'}]}))  # fmt: skip
    assert 'navigator.language is not the first of navigator.languages' in _broken(
        chrome, set_node('navigator.language', 'xx-XX')
    )
    assert 'no fonts' in _broken(chrome, set_node('fonts', []))


def test_font_contradictions_are_caught(generator):
    """One breaking edit per font rule of a release with font groups (fixtures/release, format 3)."""
    windows = generator.generate(os='windows', locale='en', conditions={
        'fonts.groups': ['cascadia', 'office'], 'fonts.extra': lambda extra: extra == ['Lato']})  # fmt: skip
    linux = generator.generate(os='linux')
    german = generator.generate(os='windows', locale='de', conditions={'fonts.groups': lambda g: 'lang-de' in g})
    phone = generator.generate(os='android')
    assert problems(windows) == problems(linux) == problems(german) == problems(phone) == []
    assert 'lang-de' in german.fonts.groups and phone.fonts.base is None

    def set_node(name, value):
        return lambda fp: fp.nodes.__setitem__(name, value)

    def set_fonts(**parts):
        """The font nodes changed, and the list put together again as the library does."""

        def edit(fp):
            for name, value in parts.items():
                fp.nodes[f'fonts.{name}'] = value
            fp.nodes['fonts'] = fp._font_groups.families(
                fp.os, fp.nodes['fonts.base'], fp.nodes['fonts.groups'], fp.nodes['fonts.extra']
            )

        return edit

    fonts = windows.nodes['fonts']
    # 1. the base belongs to the OS
    assert 'font base of another OS' in _broken(linux, set_fonts(base='win11'))
    assert 'font base of another OS' in _broken(windows, set_node('fonts.base', 'ubuntu2404'))
    # 2. the groups are bundles of that OS's catalogue
    assert "font group outside the OS's catalogue" in _broken(linux, set_fonts(groups=['office']))
    assert "font group outside the OS's catalogue" in _broken(windows, set_fonts(groups=['web']))
    # 3. the list is exactly the base, the groups and the extra families; a bundle is whole or absent
    assert _broken(windows, set_node('fonts', [*fonts, 'Comic Sans MS'])) == [
        'fonts differ from their base, groups and extra'
    ]
    assert _broken(windows, set_node('fonts', [f for f in fonts if f != 'Tahoma'])) == [
        'fonts differ from their base, groups and extra'
    ]
    assert _broken(windows, set_node('fonts', [f for f in fonts if f != 'Bodoni MT'])) == [
        'fonts differ from their base, groups and extra', 'partial font bundle',
    ]  # fmt: skip
    # 4. no family that only another OS ships
    assert 'font of another OS' in _broken(windows, set_node('fonts', [*fonts, 'Menlo']))
    assert 'font of another OS' not in _broken(windows, set_node('fonts', [*fonts, 'Comic Sans MS']))
    # 5. extra families come from that OS's alacarte groups, once each
    assert _broken(windows, set_fonts(extra=['Lato', 'Fira Code'])) == ["extra font outside the OS's alacarte groups"]
    assert _broken(windows, set_fonts(extra=['Aptos'])) == ["extra font outside the OS's alacarte groups"]
    assert _broken(windows, set_fonts(extra=['Lato', 'Lato'])) == ["extra font outside the OS's alacarte groups"]
    # 6. a group for one locale is on a device that speaks it
    assert _broken(german, set_node('navigator.language', 'en-US'))[-1] == 'font group for another locale'
    assert _broken(windows, set_fonts(groups=['cascadia', 'lang-de', 'office'])) == ['font group for another locale']
    # 7. nothing is installed onto a phone's fonts
    assert 'font groups on a mobile' in _broken(phone, set_node('fonts.extra', ['Lato']))
    assert 'font groups on a mobile' in _broken(windows, set_node('client.device', 'mobile'))
    # 8. every baseFonts family is installed
    assert _broken(windows, set_node('baseFonts', {'monospace': ['Consolas', 'Menlo'], 'sans-serif': []})) == [
        'baseFonts family missing from fonts'
    ]
    # a release without font groups has none of these rules
    old = Generator(FIXTURE.parent / 'format2', seed=11).generate(os='windows')
    assert problems(old) == [] and _broken(old, set_node('fonts', ['Menlo'])) == []


def test_opera_reports_its_own_version_and_chromiums(generator):
    opera = generator.generate(browser='opera')
    assert problems(opera) == []
    brands = opera.nodes['userAgentData']['brands']
    chromium = next(b for b in brands if b['brand'] == 'Chromium')
    if chromium['version'] == str(opera.browser_version):
        pytest.skip('the fixture Opera runs a Chromium of its own version')
    wrong = [{**b, 'version': str(opera.browser_version)} if b['brand'] == 'Chromium' else b for b in brands]
    assert 'userAgentData brand version differs from the user agent' in _broken(
        opera, lambda fp: fp.nodes['userAgentData'].__setitem__('brands', wrong)
    )


def test_software_renderers_pass_only_when_asked_for(generator):
    report = audit(generator, 2000, gpu='software')
    assert report['classes'] > 0 and report['failed'] == 0, report['problems']
    software = generator.generate(os='windows', gpu='software')
    assert problems(software, 'software') == []
    assert problems(software) == ['software renderer where a GPU was asked for']
    assert problems(generator.generate(), 'software') == ['GPU where a software renderer was asked for']
    mac = generator.generate(os='macos')
    llvmpipe = {'vendor': 'Mesa', 'renderer': 'llvmpipe (LLVM 19.1.7, 256 bits)'}
    assert 'software renderer on macos' in _broken(mac, lambda fp: fp.nodes.__setitem__('videoCard', llvmpipe))


def test_a_mac_has_the_cores_and_screen_its_gpu_comes_with(generator):
    mac = generator.generate(browser='chrome', os='macos')
    apple = {'vendor': 'Google Inc. (Apple)', 'renderer': 'ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)'}
    intel = {'vendor': 'Google Inc. (Intel)',
             'renderer': 'ANGLE (Intel, ANGLE Metal Renderer: Intel(R) UHD Graphics 630, Unspecified Version)'}

    def mac_with(card, cores, width, height):
        def edit(fp):
            fp.nodes['videoCard'] = card
            for name in ('webgl', 'webgl2'):
                if isinstance(fp.nodes.get(name), dict):
                    fp.nodes[name] = {**fp.nodes[name], 'renderer': card['renderer']}
            fp.nodes['hardwareConcurrency'] = cores
            fp.nodes['screen'].update(width=width, height=height, availWidth=width, availHeight=height,
                                      outerWidth=min(width, fp.nodes['screen']['outerWidth']),
                                      outerHeight=min(height, fp.nodes['screen']['outerHeight']))
        return _broken(mac, edit)

    def mac_rules(found):
        return [p for p in found if 'Mac' in p]

    assert mac_rules(mac_with(apple, 10, 1512, 982)) == []
    assert mac_rules(mac_with(apple, 18, 1920, 1080)) == []  # newer chips add counts
    assert mac_rules(mac_with(apple, 6, 1512, 982)) == ['Apple M-series Mac with fewer than 8 cores']
    a18 = {'vendor': 'Google Inc. (Apple)', 'renderer': 'ANGLE (Apple, ANGLE Metal Renderer: Apple A18 Pro, Unspecified Version)'}
    assert mac_rules(mac_with(a18, 6, 1920, 1080)) == []  # the A-series MacBook
    assert mac_rules(mac_with({'vendor': 'Apple Inc.', 'renderer': 'Apple GPU'}, 4, 1512, 982)) == []  # Safari hiding it
    assert mac_rules(mac_with(intel, 6, 1920, 1080)) == []
    assert mac_rules(mac_with(intel, 8, 1800, 1169)) == ['Intel Mac with an Apple Silicon panel']
    assert mac_rules(mac_with(intel, 10, 1920, 1080)) == ['Intel Mac with a core count no Intel Mac reports']
