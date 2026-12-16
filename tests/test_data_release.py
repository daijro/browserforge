import json
import shutil

import pytest

from browserforge import DataError, Dataset
from scripts.build_data_packages import COMPACT_FILES, build_packages, release_manifest

from .conftest import FIXTURE


def test_public_packages_share_only_verified_compact_files(tmp_path):
    manifest, version = release_manifest(FIXTURE, '2026.12.01')
    assert version == '2026.12.1'
    out = tmp_path / 'packages'
    build_packages(FIXTURE, out, manifest, version)

    python = out / 'python' / 'browserforge_data'
    npm = out / 'npm'
    package_json = json.loads((npm / 'package.json').read_bytes())
    assert set(package_json['files']) == {*COMPACT_FILES, 'manifest.json'}
    for name in package_json['files']:
        assert (python / name).read_bytes() == (npm / name).read_bytes()
    public_manifest = json.loads((npm / 'manifest.json').read_bytes())
    assert set(public_manifest['files']) == set(COMPACT_FILES)
    assert set(public_manifest) == {'tag', 'k', 'format', 'files'}
    assert not Dataset.load(npm).has_devices

    with (npm / 'headers-order.json').open('ab') as order:
        order.write(b' ')
    with pytest.raises(DataError, match='sha256'):
        Dataset.load(npm)


def test_data_release_rejects_private_metadata_and_changed_assets(tmp_path):
    source = tmp_path / 'fp-process'
    shutil.copytree(FIXTURE, source)
    path = source / 'manifest.json'
    original = path.read_text()
    manifest = json.loads(original)
    manifest['public'].append('devices.jsonl.gz')
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='private device data'):
        release_manifest(source)

    path.write_text(original)
    manifest, version = release_manifest(source)
    with (source / 'headers-order.json').open('ab') as order:
        order.write(b' ')
    out = tmp_path / 'packages'
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        build_packages(source, out, manifest, version)
    assert not out.exists()
