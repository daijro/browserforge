"""Print the package version for a matching library release tag."""

import argparse
import json
import re
from pathlib import Path

import tomllib

import browserforge

ROOT = Path(__file__).resolve().parents[1]


def release_version(tag: str) -> str:
    if not re.fullmatch(r'v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', tag):
        raise ValueError(f'Expected a stable library tag vMAJOR.MINOR.PATCH, received {tag!r}')
    python = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']['version']
    npm = json.loads((ROOT / 'typescript/package.json').read_text())['version']
    lockfile = json.loads((ROOT / 'typescript/package-lock.json').read_text())
    versions = {
        'pyproject.toml': python,
        'browserforge.__version__': browserforge.__version__,
        'package.json': npm,
        'package-lock.json': lockfile['version'],
        'package-lock.json root package': lockfile['packages']['']['version'],
    }
    expected = tag.removeprefix('v')
    mismatches = [f'{file}={version}' for file, version in versions.items() if version != expected]
    if mismatches:
        raise ValueError(f'Release tag {tag} conflicts with {", ".join(mismatches)}')
    return expected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    args = parser.parse_args()
    try:
        print(f'version={release_version(args.tag)}')
    except ValueError as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
