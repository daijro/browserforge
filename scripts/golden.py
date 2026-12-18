"""Regenerate TypeScript's cross-language fixtures from the Python public API."""

import json
import os
import sys
from pathlib import Path

from browserforge import Dataset, Generator, Screen
from browserforge.headers import Browser

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/release'
GOLDEN = ROOT / 'tests/fixtures/parity.json'


def main() -> int:
    g = Generator(FIXTURE, seed=9007199254740983)
    generated = [
        g.generate(),
        g.generate(browser='chrome', os='win', locale='en', screen=Screen(min_width=1200)),
        g.generate(
            browser=(Browser('firefox', min_version=153), Browser('chrome', max_version=157)),
            conditions={'hardwareConcurrency': lambda value: isinstance(value, int) and value >= 4},
        ),
        g.generate(browser='edge'),
        g.generate(browser='safari', device='mobile'),
        g.generate(browser='opera'),
        g.generate(browser='firefox', os='linux', source='devices', http_version=2),
        g.generate(os='windows', gpu='software'),
        # font groups: one that needs a German device, and a draw without one bundle
        g.generate(os='windows', locale='de'),
        g.generate(
            os='linux',
            conditions={
                'fonts.base': 'ubuntu2604',
                'fonts.groups': lambda groups: isinstance(groups, list) and 'libreoffice' not in groups,
            },
        ),
    ]
    standalone = g.headers(browser='firefox', os='linux', locale=['de-DE', 'de', 'en-US'])
    result = {
        'fingerprints': [
            {'fingerprint': fp.to_dict(), 'headerOrder': list(fp.headers), 'fonts': fp.fonts.to_dict()}
            for fp in generated
        ],
        'standalone': list(standalone.items()),
        'trace': g.trace('screen.width', browser='chrome', os='win'),
        'deviceTrace': g.trace('cpu.arch', browser='firefox', source='devices'),
        'values': g.values('videoCard.renderer'),
        'probability': g.probability(browser='safari', device='mobile'),
        'softwareTrace': g.trace('client.os', gpu='software'),
        'softwareProbability': g.probability(gpu='software'),
        'fontGroupsTrace': g.trace('fonts.groups', os='windows', locale='de'),
    }
    contents = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if '--check' in sys.argv:
        if GOLDEN.read_text(encoding='utf-8') != contents:
            print('Python and TypeScript fixtures need regeneration', file=sys.stderr)
            return 1
    else:
        GOLDEN.write_text(contents, encoding='utf-8')
    compact_out = os.environ.get('BROWSERFORGE_COMPACT_FIXTURE')
    if compact_out:
        Dataset.load(FIXTURE).write_compact(compact_out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
