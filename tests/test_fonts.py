"""Font groups: a format-3 release draws a font base, groups and extra families."""

import copy
import json
import shutil
import zipfile

import pytest

from browserforge import DataError, Dataset, Fonts, Generator
from browserforge.core.consistency import problems
from browserforge.core.fonts import FONT_NODES, FontCatalogue, compose, lint

from .conftest import FIXTURE

FORMAT_2 = FIXTURE.parent / 'format2'


def test_fonts_are_the_base_the_groups_and_the_extra_families(dataset, gen):
    catalogue = dataset.font_groups.raw
    assert dataset.manifest['format'] == 3 and set(catalogue) == {
        'windows',
        'macos',
        'linux',
        'android',
        'ios',
    }
    seen = set()
    for _ in range(400):
        fp = gen.generate()
        fonts = fp.fonts
        assert isinstance(fonts, Fonts) and fonts.families == fp.nodes['fonts'] == sorted(set(fonts.families))
        assert (fonts.base, fonts.groups, fonts.extra) == tuple(fp.nodes[n] for n in FONT_NODES)
        assert fp.to_legacy().fonts == fonts.families
        entry = catalogue[fp.os]
        if fp.device == 'mobile':
            assert fonts.base is None and not fonts.groups and not fonts.extra and fonts.families
            continue
        expected = set(next(b['fonts'] for b in entry['bases'] if b['id'] == fonts.base))
        groups = {g['id']: g for g in entry['groups']}
        for group in fonts.groups:
            assert groups[group]['kind'] == 'bundle'
            expected.update(groups[group]['fonts'])
        assert set(fonts.extra) <= {f for g in entry['groups'] if g['kind'] == 'alacarte' for f in g['fonts']}
        assert fonts.families == sorted(expected | set(fonts.extra))
        seen.update((fp.os, group) for group in fonts.groups)
        seen.add((fp.os, fonts.base))
        seen.add((fp.os, 'extra') if fonts.extra else (fp.os, 'none'))
    assert seen >= {('windows', 'win11'), ('windows', 'office'), ('macos', 'sonoma'), ('macos', 'tahoe26'),
                    ('linux', 'ubuntu2404'), ('linux', 'ubuntu2604'), ('linux', 'libreoffice'), ('linux', 'extra')}  # fmt: skip
    assert fp.fonts.to_dict() == {'base': fp.fonts.base, 'groups': fp.fonts.groups, 'extra': fp.fonts.extra,
                                  'families': fp.fonts.families}  # fmt: skip


def test_the_font_nodes_take_conditions_like_any_other(gen):
    # what a browser that cannot render a group asks for: never draw it
    renderable = {'cascadia'}
    for _ in range(50):
        fp = gen.generate(os='windows', conditions={'fonts.groups': lambda groups: set(groups) <= renderable})
        assert set(fp.fonts.groups) <= renderable and 'Aptos' not in fp.fonts.families
    assert gen.generate(os='linux', conditions={'fonts.base': 'ubuntu2604'}).fonts.base == 'ubuntu2604'
    traced = dict((tuple(groups), p) for groups, p in gen.trace('fonts.groups', os='linux'))
    assert set(traced) == {(), ('libreoffice',)} and sum(traced.values()) == pytest.approx(1)
    assert set(gen.values('fonts.base')) == {None, 'win11', 'sonoma', 'tahoe26', 'ubuntu2404', 'ubuntu2604'}


def test_a_group_for_one_locale_stays_off_other_devices(gen):
    german = [gen.generate(os='windows', locale='de') for _ in range(300)]
    assert any('lang-de' in fp.fonts.groups for fp in german)
    for fp in german:
        assert ('DIN 1451' in fp.fonts.families) == ('lang-de' in fp.fonts.groups)
    for _ in range(300):
        fp = gen.generate(os='windows', locale='en')
        assert 'lang-de' not in fp.fonts.groups and 'DIN 1451' not in fp.fonts.families
        assert 'DIN 1451' not in fp.nodes['baseFonts']['sans-serif'] and problems(fp) == []


def test_compose_drops_a_group_of_another_locale(dataset):
    nodes = {'client.os': 'windows', 'navigator.language': 'en-US', 'fonts.base': 'win11',
             'fonts.groups': ['cascadia', 'lang-de'], 'fonts.extra': ['Lato'],
             'baseFonts': {'monospace': ['Cascadia Mono'], 'sans-serif': ['Arial', 'DIN 1451']}}  # fmt: skip
    german = compose({**copy.deepcopy(nodes), 'navigator.language': 'de-AT'}, dataset.font_groups)
    assert german['fonts.groups'] == ['cascadia', 'lang-de'] and 'DIN 1451' in german['fonts']
    assert german['baseFonts'] == nodes['baseFonts']
    english = compose(copy.deepcopy(nodes), dataset.font_groups)
    assert english['fonts.groups'] == ['cascadia'] and 'DIN 1451' not in english['fonts']
    assert english['baseFonts'] == {'monospace': ['Cascadia Mono'], 'sans-serif': ['Arial']}
    assert {'Cascadia Code', 'Cascadia Mono', 'Lato', 'Arial'} <= set(english['fonts'])
    # no catalogue, or no font nodes: untouched
    assert compose(copy.deepcopy(nodes), None) == nodes
    assert compose({'fonts': ['Arial']}, dataset.font_groups) == {'fonts': ['Arial']}
    # a device without a base keeps the list recorded for it
    phone = {
        'client.os': 'android',
        'fonts.base': None,
        'fonts.groups': [],
        'fonts.extra': [],
        'fonts': ['Roboto'],
    }
    assert compose(dict(phone), dataset.font_groups)['fonts'] == ['Roboto']


def test_older_releases_have_only_the_list():
    for name in ('format2', 'format1'):
        old = Generator(FIXTURE.parent / name, seed=3)
        assert old.dataset.font_groups is None and not set(FONT_NODES) & set(old.nodes)
        fp = old.generate(browser='chrome', os='windows')
        assert not set(FONT_NODES) & set(fp.nodes)
        assert fp.fonts == Fonts(base=None, groups=[], extra=[], families=fp.nodes['fonts'] or [])
    assert Dataset.load(FORMAT_2).manifest['format'] == 2 and fp.fonts.families


def test_real_devices_carry_their_font_groups(gen):
    fp = gen.generate(os='macos', source='devices')
    assert fp.fonts.base in ('sonoma', 'tahoe26') and fp.fonts.families == fp.nodes['fonts']
    assert problems(fp) == []


def test_compact_data_carries_the_catalogue(dataset, tmp_path):
    dataset.write_compact(tmp_path)
    compact = Dataset.load(tmp_path)
    assert compact.font_groups.raw == dataset.font_groups.raw
    a, b = Generator(dataset, seed=5), Generator(compact, seed=5)
    for kwargs in [{}, {'os': 'linux'}, {'os': 'windows', 'locale': 'de'}]:
        first, second = a.generate(**kwargs), b.generate(**kwargs)
        assert first.to_dict() == second.to_dict() and first.fonts == second.fonts
    assert problems(second) == []


def _release(tmp_path, edit):
    """The fixture with its fingerprint network definition edited."""
    tmp_path.mkdir()
    for p in FIXTURE.iterdir():
        if p.name != 'manifest.json':  # no hashes: the definition changes
            shutil.copy(p, tmp_path / p.name)
    path = tmp_path / 'fingerprint-network-definition.zip'
    with zipfile.ZipFile(path) as z:
        definition = json.loads(z.read('network.json'))
    edit(definition)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('network.json', json.dumps(definition))
    return tmp_path


def test_font_nodes_and_their_catalogue_come_together(tmp_path):
    with pytest.raises(DataError, match='no fontGroups catalogue'):
        Dataset.load(_release(tmp_path / 'a', lambda d: d.pop('fontGroups')))

    def without_nodes(definition):
        definition['nodes'] = [n for n in definition['nodes'] if n['name'] not in (*FONT_NODES, 'baseFonts')]

    with pytest.raises(DataError, match='font groups but no fonts.base'):
        Dataset.load(_release(tmp_path / 'b', without_nodes))

    def overlap(definition):
        definition['fontGroups']['windows']['groups'][0]['fonts'].append('Arial')

    with pytest.raises(DataError, match='windows group office: Arial is already in base win11'):
        Dataset.load(_release(tmp_path / 'c', overlap))


def test_catalogue_lint(dataset):
    def edited(edit):
        raw = copy.deepcopy(dataset.font_groups.raw)
        edit(raw)
        return lint(raw)

    win = lambda raw: raw['windows']['groups']  # noqa: E731
    assert lint(dataset.font_groups.raw) == []
    assert edited(lambda raw: win(raw)[3]['fonts'].append('Aptos')) == [
        'windows group web: Aptos is already in group office'
    ]
    assert edited(lambda raw: win(raw)[0]['fonts'].append('Segoe UI')) == [
        'windows group office: Segoe UI is already in base win11'
    ]
    assert edited(lambda raw: win(raw).append({'id': 'office', 'kind': 'bundle', 'fonts': ['Corbel']})) == [
        'windows: the id office is used more than once'
    ]
    assert edited(lambda raw: win(raw)[0].update(kind='pack')) == [
        'windows group office: kind must be one of bundle, alacarte'
    ]
    assert edited(lambda raw: win(raw)[0].update(fonts=[])) == [
        'windows group office: fonts must be a non-empty list of family names'
    ]
    assert edited(lambda raw: win(raw)[2].update(requiresLocale='')) == [
        'windows group lang-de: requiresLocale must be a language tag'
    ]
    assert edited(lambda raw: raw.update(chromeos={})) == ['chromeos: must hold bases and groups']
    assert lint([]) == ['must be an object of operating systems']
    with pytest.raises(DataError, match='font groups of the data release'):
        FontCatalogue({'windows': {'bases': [{'fonts': ['Arial']}], 'groups': []}})
    # the same family may be in two bases, and in a group of another OS
    catalogue = FontCatalogue(dataset.font_groups.raw)
    assert 'Arial' in catalogue.bases('windows')['win11'] and 'Arial' in catalogue.bases('macos')['sonoma']
    assert 'Segoe UI' in catalogue.foreign('linux') and 'Lato' not in catalogue.foreign('linux')
    assert catalogue.bases('chromeos') == {} and catalogue.families('chromeos', 'win11', ['office'], []) == []
