"""Verify an fp-process release and embed its public model in both BrowserForge libraries.

The compact files go to browserforge/data/ and typescript/data/ (both gitignored), together with
the verified netprint catalog when the release attaches netprint.tar, so the next `python -m build`
and `npm pack ./typescript` ship the same bytes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tarfile
from datetime import date
from pathlib import Path

from browserforge import Dataset, Generator
from browserforge.core.dataset import COMPACT_FILES, FORMATS, RAW_FILES

ROOT = Path(__file__).resolve().parents[1]
TAG_PATTERN = re.compile(r'\d{4}\.\d{2}\.\d{2}')
SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')
PYTHON_DATA = ROOT / 'browserforge' / 'data'
NPM_DATA = ROOT / 'typescript' / 'data'
SOURCE_FILES = tuple(f'browserforge/{name}' for name in RAW_FILES)
NETPRINT_TAR = 'netprint.tar'


def release_manifest(source: Path, expected_tag: str | None = None) -> dict:
    manifest = json.loads((source / 'manifest.json').read_bytes())
    tag = manifest.get('tag')
    if not isinstance(tag, str) or TAG_PATTERN.fullmatch(tag) is None:
        raise ValueError('Expected an fp-process release tag in YYYY.MM.DD format')
    if expected_tag is not None and tag != expected_tag:
        raise ValueError(f'Release manifest tag {tag} differs from requested tag {expected_tag}')
    date.fromisoformat(tag.replace('.', '-'))
    public = manifest.get('public')
    if not isinstance(public, list) or any(name not in public for name in SOURCE_FILES):
        raise ValueError('Manifest must mark all required BrowserForge assets public')
    if any(
        not isinstance(name, str) or Path(name).name in ('devices.jsonl.gz', 'devices.parquet')
        for name in public
    ):
        raise ValueError('Malformed public list or private device data marked public')
    source_format = manifest.get('format', 1)
    if type(source_format) is not int or source_format not in FORMATS:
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
    return manifest


def verify_source(source: Path, manifest: dict) -> None:
    for name in SOURCE_FILES:
        relative = Path(name)
        path = source / relative if (source / 'browserforge').is_dir() else source / relative.name
        data = path.read_bytes()
        expected = manifest['files'][name]
        if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
            raise ValueError(f'Size or SHA-256 mismatch for {name}')


def embed_netprint(source: Path, out: Path) -> None:
    """Copy the verified fp-netprint catalog from a release's netprint.tar into the data directory,
    when the release published one."""
    tar_path = source / NETPRINT_TAR
    if not tar_path.is_file():
        return
    with tarfile.open(tar_path) as archive:
        names = archive.getnames()
        try:
            manifest_data = archive.extractfile('netprint/manifest.json').read()
        except KeyError:
            raise ValueError('netprint.tar has no netprint/manifest.json') from None
        manifest = json.loads(manifest_data)
        if manifest.get('format') != 1 or (manifest.get('job') or {}).get('name') != 'fp-netprint':
            raise ValueError('netprint.tar is not an fp-netprint catalog')
        files = manifest.get('files')
        if not isinstance(files, dict) or not files:
            raise ValueError('netprint manifest has no files')
        expected = {'netprint/manifest.json'} | {f'netprint/{name}' for name in files}
        if set(names) != expected:
            raise ValueError('netprint.tar files differ from its manifest')
        contents = {}
        for name, info in files.items():
            parts = name.split('/')
            if not isinstance(name, str) or not name or name.startswith('/') or '..' in parts or '' in parts:
                raise ValueError(f'netprint file name is not relative: {name!r}')
            data = archive.extractfile(f'netprint/{name}').read()
            if (
                not isinstance(info, dict)
                or len(data) != info.get('bytes')
                or hashlib.sha256(data).hexdigest() != info.get('sha256')
            ):
                raise ValueError(f'netprint file {name} does not match its manifest')
            contents[name] = data
    dest = out / 'netprint'
    if dest.exists():
        shutil.rmtree(dest)
    for name, data in contents.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (dest / 'manifest.json').write_bytes(manifest_data)


def build_data(source: Path, out: Path, manifest: dict) -> None:
    """Writes the verified public model to `out` and checks that every browser in it generates."""
    verify_source(source, manifest)
    if any((source / name).exists() for name in COMPACT_FILES[:2]):
        raise ValueError('Use the raw fp-process release directory to build public data')
    dataset = Dataset.load(source)
    if out.exists():
        shutil.rmtree(out)
    public_manifest = {'tag': manifest['tag'], 'format': manifest.get('format', 1), 'k': manifest['browserforge']['k']}
    dataset.write_compact(out, public_manifest)
    embed_netprint(source, out)
    generator = Generator(out, seed=0)
    for browser in generator.values('client.browser'):
        if browser:
            generator.generate(browser=browser)


def embed(source: Path, manifest: dict) -> None:
    """Writes the model into both libraries' bundled data directories."""
    build_data(source, PYTHON_DATA, manifest)
    if NPM_DATA.exists():
        shutil.rmtree(NPM_DATA)
    shutil.copytree(PYTHON_DATA, NPM_DATA)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--out', type=Path, help='write the compact files here instead of embedding them')
    parser.add_argument('--tag', help='expected fp-process release tag')
    parser.add_argument('--check-manifest', action='store_true', help='verify metadata before downloading assets')
    args = parser.parse_args()
    try:
        manifest = release_manifest(args.source, args.tag)
        if args.out and not args.check_manifest:
            build_data(args.source, args.out, manifest)
        elif not args.check_manifest:
            embed(args.source, manifest)
        print(manifest['tag'])
    except (OSError, ValueError) as error:
        parser.exit(1, f'browserforge: {error}\n')


if __name__ == '__main__':
    main()
