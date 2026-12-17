import json
import shutil

import pytest

from browserforge import DataError, Dataset
from scripts import build_data_packages
from scripts.build_data_packages import COMPACT_FILES, build_data, release_manifest
from scripts.library_release_version import next_version

from .conftest import FIXTURE


def test_embedded_model_holds_only_verified_compact_files(tmp_path, monkeypatch):
    manifest = release_manifest(FIXTURE, '2026.12.01')
    python, npm = tmp_path / 'browserforge' / 'data', tmp_path / 'typescript' / 'data'
    monkeypatch.setattr(build_data_packages, 'PYTHON_DATA', python)
    monkeypatch.setattr(build_data_packages, 'NPM_DATA', npm)
    build_data_packages.embed(FIXTURE, manifest)

    files = {*COMPACT_FILES, 'manifest.json'}
    assert {p.name for p in python.iterdir()} == files
    assert {p.name for p in npm.iterdir()} == files
    for name in files:
        assert (python / name).read_bytes() == (npm / name).read_bytes()
    public_manifest = json.loads((npm / 'manifest.json').read_bytes())
    assert set(public_manifest['files']) == set(COMPACT_FILES)
    assert set(public_manifest) == {'tag', 'k', 'format', 'files'}
    assert not Dataset.load(npm).has_devices

    with (npm / 'headers-order.json').open('ab') as order:
        order.write(b' ')
    with pytest.raises(DataError, match='sha256'):
        Dataset.load(npm)


def test_release_version_takes_the_next_free_patch():
    assert next_version('2.0.0', []) == '2.0.0'
    assert next_version('2.0.0', ['1.2.4', '2.0.0', '2.0.1', '2.1.0']) == '2.0.2'
    assert next_version('2.1.0', ['2.0.7']) == '2.1.0'
    assert next_version('2.0.5', ['2.0.1']) == '2.0.5'
    with pytest.raises(ValueError):
        next_version('2.0', [])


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
    manifest = release_manifest(source)
    with (source / 'headers-order.json').open('ab') as order:
        order.write(b' ')
    out = tmp_path / 'data'
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        build_data(source, out, manifest)
    assert not out.exists()
