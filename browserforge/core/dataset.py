"""A data release: the networks to sample from, header orders, and optionally real devices.

Where the data comes from, first found wins:

1. the `data` argument: a directory, or a Dataset;
2. the BROWSERFORGE_DATA environment variable: a directory;
3. the compact files bundled with the installed BrowserForge package.

A directory holds either the compact files the BrowserForge package ships (fingerprint.json.gz,
headers.json.gz, headers-order.json, manifest.json) or a release as fp-process publishes it (the
five BrowserForge files, flat or under browserforge/, beside its manifest.json).

Real devices (devices.jsonl.gz, one {"client": {...}, "nodes": {...}} per line) are not public:
they are not k-anonymous and only fp-process's private releases carry them. They are read from the
`devices` argument, the BROWSERFORGE_DEVICES environment variable, or a devices.jsonl.gz in the
data directory, and only when a fingerprint is asked for from source="devices".
"""

import gzip
import hashlib
import json
import os
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .errors import DataError
from .fonts import FONT_NODES, FontCatalogue
from .network import Network, Node, Table
from .useragent import parse
from .values import encode

PathLike = Union[str, 'os.PathLike[str]']

# The release formats this version reads. 1: BrowserForge 1.2.4's five files. 2: the fingerprint
# network carries client.browser, client.browserVersion, client.os and client.device. 3: fonts are
# drawn as fonts.base, fonts.groups and fonts.extra, and the fingerprint network's file carries the
# catalogue behind their ids as `fontGroups` (fonts.py); the full `fonts` list is computed.
FORMATS = (1, 2, 3)
CLIENT_NODES = ('client.browser', 'client.browserVersion', 'client.os', 'client.device')

COMPACT_FILES = ('fingerprint.json.gz', 'headers.json.gz', 'headers-order.json')
RAW_FILES = ('fingerprint-network-definition.zip', 'header-network-definition.zip', 'headers-order.json')


class Dataset:
    def __init__(
        self,
        fingerprint: Network,
        headers: Network,
        headers_order: Dict[str, List[str]],
        manifest: Optional[Dict[str, Any]] = None,
        devices: Optional[Path] = None,
        directory: Optional[Path] = None,
        font_groups: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.fingerprint = fingerprint
        self.headers = headers
        self.headers_order = headers_order
        self.manifest = manifest or {}
        self.directory = directory
        self._devices_path = devices
        self._devices: Optional[List[Dict[str, Any]]] = None
        fmt = self.manifest.get('format', 1)
        if fmt not in FORMATS:
            raise DataError(f'data release format {fmt} is newer than this BrowserForge reads; upgrade it')
        missing = [n for n in ('userAgent', 'screen') if n not in fingerprint.by_name]
        if missing or 'user-agent' not in headers.by_name:
            raise DataError(f'not a BrowserForge data release: missing nodes {missing or ["user-agent"]}')
        if not all(n in fingerprint.by_name for n in CLIENT_NODES):
            _add_client_nodes(fingerprint)
        _align_primary_language(fingerprint)
        # The catalogue of a release whose fonts are drawn as a base, groups and extra families.
        self.font_groups: Optional[FontCatalogue] = None
        drawn = [n for n in FONT_NODES if n in fingerprint.by_name]
        if font_groups is not None:
            if len(drawn) != len(FONT_NODES):
                missing = [n for n in FONT_NODES if n not in drawn]
                raise DataError(f'the data release has font groups but no {", ".join(missing)} node')
            self.font_groups = FontCatalogue(font_groups)
        elif drawn:
            raise DataError(f'the data release has {", ".join(drawn)} but no fontGroups catalogue')

    @property
    def tag(self) -> Optional[str]:
        """The release tag (its date, YYYY.MM.DD), when the manifest names one."""
        return self.manifest.get('tag')

    @classmethod
    def load(cls, data: Optional[PathLike] = None, *, devices: Optional[PathLike] = None) -> 'Dataset':
        directory = _locate(data)
        devices_path = Path(devices) if devices else None
        if devices_path is None and os.environ.get('BROWSERFORGE_DEVICES'):
            devices_path = Path(os.environ['BROWSERFORGE_DEVICES'])
        if devices_path is None and (directory / 'devices.jsonl.gz').is_file():
            devices_path = directory / 'devices.jsonl.gz'
        manifest = _read_json(directory / 'manifest.json') if (directory / 'manifest.json').is_file() else {}

        if all((directory / f).is_file() for f in COMPACT_FILES):
            _check_hashes(directory, directory, manifest, prefix='', files=COMPACT_FILES)
            definition = _read_json(directory / 'fingerprint.json.gz')
            fingerprint = Network.from_compact(definition)
            headers = Network.from_compact(_read_json(directory / 'headers.json.gz'))
            order = _read_json(directory / 'headers-order.json')
        else:
            raw = directory if (directory / RAW_FILES[0]).is_file() else directory / 'browserforge'
            if not all((raw / f).is_file() for f in RAW_FILES):
                raise DataError(
                    f'{directory} is not a BrowserForge data directory: it needs {", ".join(COMPACT_FILES)} '
                    f'or {", ".join(RAW_FILES)}'
                )
            _check_hashes(directory, raw, manifest, prefix='browserforge/', files=RAW_FILES)
            definition = _read_zip_json(raw / RAW_FILES[0])
            fingerprint = Network.from_browserforge(definition)
            headers = Network.from_browserforge(_read_zip_json(raw / RAW_FILES[1]))
            order = _read_json(raw / 'headers-order.json')
        font_groups = definition.get('fontGroups') if isinstance(definition, dict) else None
        return cls(fingerprint, headers, order, manifest, devices_path, directory, font_groups)

    # Real devices --------------------------------------------------------------------------------

    @property
    def has_devices(self) -> bool:
        return self._devices is not None or (self._devices_path is not None and self._devices_path.is_file())

    def devices(self) -> List[Dict[str, Any]]:
        """Every real device, as one flat dict: its nodes plus client.browser, client.os, ..."""
        if self._devices is None:
            path = self._devices_path
            if path is None or not path.is_file():
                raise DataError(
                    'source="devices" draws real recorded devices, which are not public. Point '
                    'BROWSERFORGE_DEVICES (or devices=) at a devices.jsonl.gz from a private '
                    'fp-process release, or use source="network".'
                )
            rows = []
            opener = gzip.open if path.suffix == '.gz' else open
            with opener(path, 'rt', encoding='utf-8') as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    flat = dict(row.get('nodes') or {})
                    for key, value in (row.get('client') or {}).items():
                        flat[f'client.{key}'] = value
                    rows.append(flat)
            if not rows:
                raise DataError(f'{path} holds no devices')
            self._devices = rows
        return self._devices

    # Packaging -----------------------------------------------------------------------------------

    def write_compact(self, out: PathLike, manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Writes the compact files into `out`; returns the manifest written beside them."""
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        fingerprint = self.fingerprint.to_compact()
        if self.font_groups is not None:
            fingerprint['fontGroups'] = self.font_groups.raw
        files = {
            'fingerprint.json.gz': _gzip_json(fingerprint),
            'headers.json.gz': _gzip_json(self.headers.to_compact()),
            'headers-order.json': (json.dumps(self.headers_order, indent=1) + '\n').encode(),
        }
        for name, data in files.items():
            (out / name).write_bytes(data)
        manifest = dict(manifest if manifest is not None else self.manifest)
        manifest['files'] = {
            name: {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            for name, data in files.items()
        }
        (out / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
        return manifest


def _locate(data: Optional[PathLike]) -> Path:
    if data is not None:
        path = Path(data)
    elif os.environ.get('BROWSERFORGE_DATA'):
        path = Path(os.environ['BROWSERFORGE_DATA'])
    else:
        path = Path(__file__).resolve().parents[1] / 'data'
        if not path.is_dir():
            raise DataError(
                'This BrowserForge install has no bundled data (source checkouts have none). Install a '
                'release from PyPI, or point BROWSERFORGE_DATA at a data directory.'
            )
    if not path.is_dir():
        raise DataError(f'BrowserForge data directory {path} does not exist')
    return path


def _read_json(path: Path) -> Any:
    try:
        if path.suffix == '.gz':
            return json.loads(gzip.decompress(path.read_bytes()))
        return json.loads(path.read_bytes())
    except (OSError, ValueError) as e:
        raise DataError(f'cannot read {path}: {e}') from e


def _read_zip_json(path: Path) -> Any:
    try:
        with zipfile.ZipFile(path) as z:
            name = next((n for n in z.namelist() if n.endswith('.json')), None)
            if name is None:
                raise DataError(f'{path} holds no JSON file')
            return json.loads(z.read(name))
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        raise DataError(f'cannot read {path}: {e}') from e


def _check_hashes(
    directory: Path, assets: Path, manifest: Dict[str, Any], *, prefix: str, files: tuple
) -> None:
    """Check the assets being loaded against optional integrity metadata."""
    checksums = manifest.get('files') or {}
    for name in files:
        meta = checksums.get(prefix + name)
        if not isinstance(meta, dict):
            continue
        path = assets / name
        data = path.read_bytes()
        if len(data) != meta.get('bytes', len(data)) or hashlib.sha256(data).hexdigest() != meta.get(
            'sha256'
        ):
            raise DataError(f'{path} does not match the sha256 or size in {directory / "manifest.json"}')


def _gzip_json(value: Any) -> bytes:
    raw = json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode()
    return gzip.compress(raw, compresslevel=9, mtime=0)


def _add_client_nodes(network: Network) -> None:
    """client.* nodes for a format-1 release, concluded from each user agent (useragent.py)."""
    ua_node = network.by_name['userAgent']
    parsed = [
        parse(ua) if isinstance(ua, str) else (None, None, None, 'desktop') for ua in ua_node.decoded_values()
    ]
    for position, name in enumerate(CLIENT_NODES):
        if name in network.by_name:
            continue
        values: List[str] = []
        index: Dict[str, int] = {}
        deeper: Dict[int, Table] = {}
        for u, facts in enumerate(parsed):
            encoded = encode(facts[position])
            if encoded not in index:
                index[encoded] = len(values)
                values.append(encoded)
            deeper[u] = Table(idx=[index[encoded]], p=[1.0])
        network.add_node(name, ['userAgent'], values, Table(deeper=deeper))


def _align_primary_language(network: Network) -> None:
    """Repair older exports that modelled the primary language and list independently."""
    languages = network.by_name.get('navigator.languages')
    primary = network.by_name.get('navigator.language')
    if languages is None or primary is None or languages.index >= primary.index:
        return
    if languages.index in primary.parents:
        return
    values = list(primary.values)
    indices = {value: i for i, value in enumerate(values)}
    branches = {}
    for i, preferences in enumerate(languages.decoded_values()):
        if not isinstance(preferences, list) or not preferences or not isinstance(preferences[0], str):
            continue
        value = encode(preferences[0])
        if value not in indices:
            indices[value] = len(values)
            values.append(value)
        branches[i] = Table(idx=[indices[value]], p=[1.0])
    if branches:
        # Old distributions still supply the primary language when the list was unavailable.
        table = Table(deeper=branches, skip=primary.table)
        network.replace_node(
            Node(primary.name, primary.index, [languages.index, *primary.parents], values, table)
        )
