import hashlib
import io
import json
import shutil
import tarfile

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


def netprint_tar(path, *, class_bytes=None):
    data = class_bytes if class_bytes is not None else b'{"class": {"browser": "firefox"}}\n'
    name = 'classes/firefox-159.0-linux-desktop.json'
    manifest = {
        'format': 1,
        'job': {'name': 'fp-netprint', 'version': '1'},
        'files': {name: {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}},
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True).encode()
    with tarfile.open(path, 'w') as archive:
        for member, content in (('netprint/manifest.json', manifest_bytes), (f'netprint/{name}', data)):
            info = tarfile.TarInfo(member)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


def test_a_netprint_tar_is_embedded_beside_the_model(tmp_path):
    netprint_tar(tmp_path / 'netprint.tar')
    out = tmp_path / 'data'
    out.mkdir()
    build_data_packages.embed_netprint(tmp_path, out)
    assert json.loads((out / 'netprint' / 'manifest.json').read_text())['job']['name'] == 'fp-netprint'
    assert (out / 'netprint' / 'classes' / 'firefox-159.0-linux-desktop.json').is_file()

    with tarfile.open(tmp_path / 'netprint.tar', 'w'):
        pass
    with pytest.raises(ValueError, match='no netprint/manifest.json'):
        build_data_packages.embed_netprint(tmp_path, out)


def test_a_netprint_tar_must_match_its_manifest(tmp_path):
    netprint_tar(tmp_path / 'netprint.tar')
    path = tmp_path / 'netprint.tar'
    with tarfile.open(path, 'r') as archive:
        members = [(m, archive.extractfile(m).read()) for m in archive.getmembers()]
    changed = [(m, data + b' ' if m.name.endswith('.json') and 'manifest' not in m.name else data)
               for m, data in members]
    with tarfile.open(path, 'w') as archive:
        for member, content in changed:
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    with pytest.raises(ValueError, match='does not match its manifest'):
        build_data_packages.embed_netprint(tmp_path, tmp_path / 'data')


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
