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
