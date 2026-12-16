"""Pick the next release version and write it into both libraries.

Every release (weekly model or code change) is a patch release in the MAJOR.MINOR series that
pyproject.toml names: the first version at or above pyproject's that neither PyPI's `browserforge`
nor npm's `browserforge-js` has. Bump MAJOR.MINOR in the repo to start a new series.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
FILES = {
    'pyproject.toml': re.compile(r'^(version = ")([^"]+)(")', re.M),
    'browserforge/__init__.py': re.compile(r"^(__version__ = ')([^']+)(')", re.M),
}


def parse(version: str) -> tuple[int, int, int] | None:
    match = VERSION.fullmatch(version)
    return tuple(map(int, match.groups())) if match else None  # type: ignore[return-value]


def next_version(base: str, published: list[str]) -> str:
    major, minor, patch = parse(base) or (None, None, None)
    if major is None:
        raise ValueError(f'pyproject.toml version {base!r} is not MAJOR.MINOR.PATCH')
    taken = [v[2] for v in map(parse, published) if v and v[:2] == (major, minor)]
    if taken:
        patch = max(patch, max(taken) + 1)
    return f'{major}.{minor}.{patch}'


def fetch_json(url: str) -> dict | None:
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def published_versions() -> list[str]:
    pypi = fetch_json('https://pypi.org/pypi/browserforge/json') or {}
    npm = fetch_json('https://registry.npmjs.org/browserforge-js') or {}
    return [*pypi.get('releases', {}), *npm.get('versions', {})]


def base_version() -> str:
    return FILES['pyproject.toml'].search((ROOT / 'pyproject.toml').read_text()).group(2)


def stamp(version: str) -> None:
    for name, pattern in FILES.items():
        path = ROOT / name
        text, count = pattern.subn(rf'\g<1>{version}\g<3>', path.read_text(), count=1)
        if count != 1:
            raise ValueError(f'No version found in {name}')
        path.write_text(text)
    for name in ('typescript/package.json', 'typescript/package-lock.json'):
        path = ROOT / name
        text = path.read_text()
        indent = '\t' if text.startswith('{\n\t') else 2
        data = json.loads(text)
        data['version'] = version
        if 'packages' in data:
            data['packages']['']['version'] = version
        path.write_text(json.dumps(data, indent=indent) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stamp', action='store_true', help='write the version into the package files')
    args = parser.parse_args()
    try:
        version = next_version(base_version(), published_versions())
        if args.stamp:
            stamp(version)
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    print(f'version={version}')


if __name__ == '__main__':
    main()
