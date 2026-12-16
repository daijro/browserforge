"""Verify fp-process public assets and prepare matching PyPI and npm data packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import date
from pathlib import Path

from browserforge import Dataset, Generator
from browserforge.core.dataset import COMPACT_FILES, RAW_FILES

ROOT = Path(__file__).resolve().parents[1]
TAG_PATTERN = re.compile(r'\d{4}\.\d{2}\.\d{2}')
SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')
SOURCE_FILES = tuple(f'browserforge/{name}' for name in RAW_FILES)

PYPROJECT = """[build-system]
requires = ["hatchling>=1.25"]
build-backend = "hatchling.build"

[project]
name = "browserforge-data"
version = "{version}"
description = "Public fingerprint and header distributions for BrowserForge"
requires-python = ">=3.9"

[project.urls]
Repository = "https://github.com/daijro/browserforge"

[tool.hatch.build.targets.wheel]
packages = ["browserforge_data"]

[tool.hatch.build.targets.sdist]
include = ["/browserforge_data"]
"""

PY_INIT = """from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent
TAG = {tag!r}
"""

README = """# BrowserForge data

This package contains the public fingerprint and header distributions for BrowserForge,
built from the CamouBrowser fp-process release {tag}. It contains four data files
shared byte for byte by the Python and Node.js packages.

See [BrowserForge](https://github.com/daijro/browserforge) for installation and usage.
"""


def release_manifest(source: Path, expected_tag: str | None = None) -> tuple[dict, str]:
    manifest = json.loads((source / 'manifest.json').read_bytes())
    tag = manifest.get('tag')
    if not isinstance(tag, str) or TAG_PATTERN.fullmatch(tag) is None:
        raise ValueError('Expected an fp-process release tag in YYYY.MM.DD format')
    if expected_tag is not None and tag != expected_tag:
        raise ValueError(f'Release manifest tag {tag} differs from requested tag {expected_tag}')
    published_date = date.fromisoformat(tag.replace('.', '-'))
    version = f'{published_date.year}.{published_date.month}.{published_date.day}'
    public = manifest.get('public')
    if not isinstance(public, list) or any(name not in public for name in SOURCE_FILES):
        raise ValueError('Manifest must mark all required BrowserForge assets public')
    if any(
        not isinstance(name, str) or Path(name).name in ('devices.jsonl.gz', 'devices.parquet')
        for name in public
    ):
        raise ValueError('Malformed public list or private device data marked public')
    source_format = manifest.get('format', 1)
    if type(source_format) is not int or source_format not in (1, 2):
        raise ValueError(f'Unsupported fp-process data format {source_format!r}')
    k = (manifest.get('browserforge') or {}).get('k')
    if type(k) is not int or k < 5:
        raise ValueError('The public corpus must have a device threshold of at least five')
    for name in SOURCE_FILES:
        info = manifest.get('files', {}).get(name, {})
        if (
            not isinstance(info, dict)
            or type(info.get('bytes')) is not int
            or info['bytes'] <= 0
            or not isinstance(info.get('sha256'), str)
            or SHA256_PATTERN.fullmatch(info['sha256']) is None
        ):
            raise ValueError(f'Missing or invalid checksum metadata for {name}')
    return manifest, version


def verify_source(source: Path, manifest: dict) -> None:
    for name in SOURCE_FILES:
        relative = Path(name)
        path = source / relative if (source / 'browserforge').is_dir() else source / relative.name
        data = path.read_bytes()
        expected = manifest['files'][name]
        if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
            raise ValueError(f'Size or SHA-256 mismatch for {name}')


def build_packages(source: Path, out: Path, manifest: dict, version: str) -> None:
    verify_source(source, manifest)
    if any((source / name).exists() for name in COMPACT_FILES[:2]):
        raise ValueError('Use the raw fp-process release directory to build public packages')
    dataset = Dataset.load(source)
    tag = manifest['tag']
    python = out / 'python'
    package = python / 'browserforge_data'
    npm = out / 'npm'
    package.mkdir(parents=True, exist_ok=False)
    npm.mkdir(parents=True, exist_ok=False)

    public_manifest = {'tag': tag, 'format': manifest.get('format', 1), 'k': manifest['browserforge']['k']}
    dataset.write_compact(package, public_manifest)
    generator = Generator(package, seed=0)
    for browser in generator.values('client.browser'):
        if browser:
            generator.generate(browser=browser)

    files = [*COMPACT_FILES, 'manifest.json']
    for name in files:
        shutil.copyfile(package / name, npm / name)
    (package / '__init__.py').write_text(PY_INIT.format(tag=tag), encoding='utf-8')
    (python / 'pyproject.toml').write_text(PYPROJECT.format(version=version), encoding='utf-8')
    (npm / 'README.md').write_text(README.format(tag=tag), encoding='utf-8')
    npm_metadata = {
        'name': 'browserforge-data',
        'version': version,
        'description': 'Public fingerprint and header distributions for BrowserForge',
        'files': files,
        'exports': {f'./{name}': f'./{name}' for name in files},
        'repository': {'type': 'git', 'url': 'git+https://github.com/daijro/browserforge.git'},
        'publishConfig': {'access': 'public'},
    }
    (npm / 'package.json').write_text(json.dumps(npm_metadata, indent=2) + '\n', encoding='utf-8')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--out', type=Path, default=ROOT / 'build-data')
    parser.add_argument('--tag', help='expected fp-process release tag')
    parser.add_argument(
        '--check-manifest', action='store_true', help='verify metadata before downloading assets'
    )
    args = parser.parse_args()
    try:
        manifest, version = release_manifest(args.source, args.tag)
        if not args.check_manifest:
            build_packages(args.source, args.out, manifest, version)
        print(version)
    except (OSError, ValueError) as error:
        parser.exit(1, f'browserforge-data: {error}\n')


if __name__ == '__main__':
    main()
