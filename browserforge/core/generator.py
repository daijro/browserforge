"""The Generator: fingerprints, headers, and the distributions behind them."""

import json
from copy import deepcopy
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from . import fonts as F
from . import gpu as G
from . import headers as H
from .dataset import Dataset, PathLike
from .errors import InvalidConstraints, InvalidNode, RestrictiveConstraints
from .network import Evidence, Network
from .rng import Rng
from .useragent import parse as parse_ua
from .values import Test, all_of, compile_condition, encode, get_path

OS_ALIASES = {
    'win': 'windows', 'windows': 'windows',
    'mac': 'macos', 'macos': 'macos', 'osx': 'macos', 'mac os': 'macos', 'mac os x': 'macos',
    'lin': 'linux', 'linux': 'linux',
    'android': 'android', 'ios': 'ios', 'ipados': 'ios',
    'chromeos': 'chromeos', 'chrome os': 'chromeos', 'cros': 'chromeos',
}  # fmt: skip

SOURCES = ('network', 'devices')


@dataclass(frozen=True)
class Screen:
    """Bounds on the screen's width and height, in CSS pixels. Unset bounds are open."""

    min_width: Optional[int] = None
    max_width: Optional[int] = None
    min_height: Optional[int] = None
    max_height: Optional[int] = None

    def __post_init__(self) -> None:
        for low, high in ((self.min_width, self.max_width), (self.min_height, self.max_height)):
            if low is not None and high is not None and low > high:
                raise ValueError('Invalid screen constraints: min values cannot be greater than max values')

    def is_set(self) -> bool:
        return any(v is not None for v in (self.min_width, self.max_width, self.min_height, self.max_height))

    def __call__(self, screen: Any) -> bool:
        """Whether a fingerprint's screen node fits these bounds."""
        if not isinstance(screen, dict):
            return False
        width, height = screen.get('width'), screen.get('height')
        if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
            return False
        return (
            (self.min_width is None or width >= self.min_width)
            and (self.max_width is None or width <= self.max_width)
            and (self.min_height is None or height >= self.min_height)
            and (self.max_height is None or height <= self.max_height)
        )


@dataclass
class Fingerprint:
    """A generated (or real) device.

    `nodes` holds every node the data has, decoded: navigator fields under their own names
    (userAgent, platform, hardwareConcurrency, ...), screen, videoCard, fonts, webgl, gpuInfo, and
    so on; `client.*` names the browser, its major version, the OS and the device class.
    `headers` are the navigation request headers, ordered, for `http_version`.
    `fonts` says how the font list is made up: its OS base, font groups and extra families.
    """

    nodes: Dict[str, Any]
    headers: Dict[str, str]
    http_version: str
    source: str = 'network'
    data_tag: Optional[str] = None
    _names: Tuple[str, ...] = field(default=(), repr=False, compare=False)
    # The data release's font-group catalogue, which the consistency rules check the fonts against.
    _font_groups: Optional[F.FontCatalogue] = field(default=None, repr=False, compare=False)

    @property
    def browser(self) -> Optional[str]:
        return self.nodes.get('client.browser')

    @property
    def browser_version(self) -> Optional[int]:
        return self.nodes.get('client.browserVersion')

    @property
    def os(self) -> Optional[str]:
        return self.nodes.get('client.os')

    @property
    def device(self) -> Optional[str]:
        return self.nodes.get('client.device')

    @property
    def user_agent(self) -> Optional[str]:
        return self.nodes.get('userAgent')

    @property
    def fonts(self) -> F.Fonts:
        """The fonts as a base id, group ids, extra families, and `families`, the full list
        (nodes['fonts']). A release without font groups has only the full list."""
        return F.of(self.nodes)

    def get(self, path: str, default: Any = None) -> Any:
        """A node, or a path into one: get('screen.width'), get('videoCard.renderer')."""
        try:
            name, rest = resolve(self._names or tuple(self.nodes), path)
        except InvalidNode:
            return default
        value = get_path(self.nodes.get(name), rest)
        return default if value is None else value

    def to_dict(self) -> Dict[str, Any]:
        return {
            'nodes': self.nodes,
            'headers': self.headers,
            'httpVersion': self.http_version,
            'source': self.source,
            'dataTag': self.data_tag,
        }

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    def to_legacy(self, mock_webrtc: bool = False, slim: bool = False) -> Any:
        """The BrowserForge 1 Fingerprint dataclass, for the injectors and older callers."""
        from browserforge.fingerprints.generator import legacy_fingerprint

        return legacy_fingerprint(self, mock_webrtc, slim)


# The screen node's keys in the order recorded devices have them. A release stores the window as
# offsets from the available screen (windowFrame), which devices share far more often than their
# absolute window sizes; join_window puts the absolute sizes back.
SCREEN_ORDER = (
    'availHeight', 'availWidth', 'availTop', 'availLeft', 'colorDepth', 'height', 'pixelDepth', 'width',
    'devicePixelRatio', 'pageXOffset', 'pageYOffset', 'innerHeight', 'outerHeight', 'outerWidth', 'innerWidth',
    'screenX', 'clientWidth', 'clientHeight', 'hasHDR',
)  # fmt: skip


def join_window(nodes: Dict[str, Any]) -> Dict[str, Any]:
    """Folds a windowFrame node into the screen node (in place) and returns the nodes."""
    frame = nodes.pop('windowFrame', None)
    screen = nodes.get('screen')
    if not isinstance(frame, dict) or not isinstance(screen, dict):
        return nodes
    outer_w = screen['availWidth'] - frame['outerWidth']
    outer_h = screen['availHeight'] - frame['outerHeight']
    inner_w = outer_w - frame['innerWidth']
    inner_h = outer_h - frame['innerHeight']
    joined = {
        **screen,
        'outerWidth': outer_w,
        'outerHeight': outer_h,
        'innerWidth': inner_w,
        'innerHeight': inner_h,
        'clientWidth': inner_w - frame['clientWidth'],
        'clientHeight': inner_h - frame['clientHeight'],
        'screenX': screen['availLeft'] + frame['screenX'],
        'pageXOffset': frame['pageXOffset'],
        'pageYOffset': frame['pageYOffset'],
    }
    nodes['screen'] = {key: joined[key] for key in SCREEN_ORDER if key in joined}
    return nodes


Condition = Any
Conditions = Mapping[str, Condition]
Names = Union[str, Iterable[Any], None]


class Generator:
    """Generates fingerprints and headers from a data release.

    Parameters:
        data: a data directory or a Dataset (default: BROWSERFORGE_DATA, then the model bundled
            with the package).
        devices: a devices.jsonl.gz of real devices, for source="devices".
        seed: an integer for reproducible draws; the TypeScript library draws the same with it.
    """

    def __init__(
        self,
        data: Union[PathLike, Dataset, None] = None,
        *,
        devices: Optional[PathLike] = None,
        seed: Optional[int] = None,
    ) -> None:
        self.dataset = data if isinstance(data, Dataset) else Dataset.load(data, devices=devices)
        self.rng = Rng(seed)

    # The API -------------------------------------------------------------------------------------

    def generate(
        self,
        *,
        browser: Names = None,
        os: Names = None,
        device: Names = None,
        locale: Names = None,
        screen: Optional[Screen] = None,
        http_version: Union[int, str, None] = None,
        conditions: Optional[Conditions] = None,
        source: str = 'network',
        gpu: str = 'hardware',
    ) -> Fingerprint:
        """One fingerprint meeting every condition.

        browser, os, device: a name ("chrome", "firefox", "safari", "edge", "opera"; "windows",
            "macos", "linux", "android", "ios"; "desktop", "mobile") or several, any of which may be
            drawn. A browser may also be a Browser(name, min_version, max_version).
        locale: the first language ("en-US", or "de" for any German), or several.
        screen: bounds on the screen size.
        http_version: 1 or 2 for the headers; by default drawn like the rest.
        conditions: {node or path: condition} on anything else: a value it must equal, a set or
            tuple of values it may take, or a predicate. {"cpu.arch": "arm",
            "hardwareConcurrency": lambda n: n >= 8, "videoCard.renderer": lambda r: "NVIDIA" in r}.
        source: "network" draws from the k-anonymous network (every value shared by at least k
            devices, combined as the data does); "devices" picks one real recorded device whole
            (needs the private devices file).
        gpu: "hardware" (the default) draws devices with a real GPU; "software" only devices that
            render on the CPU (Microsoft Basic Render Driver on Windows, SwiftShader or llvmpipe
            on Linux), for a browser that has no GPU to render honestly with; "any" both, as
            recorded. Virtual machines' GPUs are never drawn.

        The fingerprint is drawn from the data's distribution given the conditions: as likely as
        it is among real devices that meet them. Raises InvalidConstraints when a condition
        matches no value, RestrictiveConstraints when no device meets them together.
        """
        version = H.normalize_http_version(http_version)
        tests = self._tests(browser, os, device, locale, screen, conditions, gpu)
        if source == 'devices':
            return self._from_devices(tests, version)
        if source != 'network':
            raise ValueError(f'source must be one of {SOURCES}, not {source!r}')
        network = self.dataset.fingerprint
        assignment = network.sample(self.rng, self._evidence(network, tests))
        nodes = join_window({node.name: node.decoded(assignment[node.index]) for node in network.nodes})
        nodes = F.compose(nodes, self.dataset.font_groups)
        headers, version = H.for_fingerprint(self.dataset, self.rng, nodes, version)
        return Fingerprint(
            deepcopy(nodes), headers, version, 'network', self.dataset.tag, tuple(nodes), self.dataset.font_groups
        )

    def headers(
        self,
        *,
        browser: Names = None,
        os: Names = None,
        device: Names = None,
        locale: Union[str, Sequence[str], None] = None,
        http_version: Union[int, str, None] = None,
        user_agent: Union[str, Iterable[str], None] = None,
        conditions: Optional[Conditions] = None,
    ) -> Dict[str, str]:
        """Navigation headers alone, from the header network.

        locale: the languages for Accept-Language, most preferred first (default en-US, en).
        conditions: on the header network's nodes (its header names, *BROWSER, *OPERATING_SYSTEM...).
        """
        # The header network draws its *BROWSER and *OPERATING_SYSTEM independently and lets the
        # user agent fall back past them, so the conditions go on the user agent itself.
        ua_tests: List[Test] = []
        if browser is not None:
            specs = _browsers(browser)
            ua_tests.append(
                lambda ua: any(
                    p[0] == name and _in_range(p[1], low, high)
                    for p in [parse_ua(ua)]
                    for name, low, high in specs
                )
            )
        if os is not None:
            oses = set(_os_names(os))
            ua_tests.append(lambda ua: parse_ua(ua)[2] in oses)
        if device is not None:
            devices = set(_lower_names(device))
            ua_tests.append(lambda ua: parse_ua(ua)[3] in devices)
        if user_agent is not None:
            agents = {user_agent} if isinstance(user_agent, str) else set(user_agent)
            ua_tests.append(lambda ua: ua in agents)
        tests = {path: compile_condition(spec) for path, spec in (conditions or {}).items()}
        languages = [locale] if isinstance(locale, str) else list(locale or ('en-US', 'en'))
        version = H.normalize_http_version(http_version)
        ua_test = all_of(ua_tests) if ua_tests else None
        out, _ = H.standalone(self.dataset, self.rng, tests, ua_test, version, languages)
        return out

    def trace(
        self,
        target: str,
        *,
        browser: Names = None,
        os: Names = None,
        device: Names = None,
        locale: Names = None,
        screen: Optional[Screen] = None,
        conditions: Optional[Conditions] = None,
        source: str = 'network',
        gpu: str = 'hardware',
    ) -> List[Tuple[Any, float]]:
        """The distribution of a node (or a path into one) given conditions.

        Returns [(value, probability)], most probable first, summing to 1. The probabilities are
        exact: P(target | conditions) under the network, or the share of matching real devices.
        gpu: as in generate, so a trace describes what generate draws.
        """
        tests = self._tests(browser, os, device, locale, screen, conditions, gpu)
        if source == 'devices':
            return self._trace_devices(target, tests)
        if source != 'network':
            raise ValueError(f'source must be one of {SOURCES}, not {source!r}')
        network = self.dataset.fingerprint
        name, rest = resolve(_names(network), target)
        node = network.by_name[name]
        result = network.trace(node, self._evidence(network, tests))
        if not rest:
            return [(deepcopy(node.decoded(v)), p) for v, p in result]
        merged: Dict[str, List[Any]] = {}
        for v, p in result:
            value = get_path(node.decoded(v), rest)
            key = encode(value)
            if key in merged:
                merged[key][1] += p
            else:
                merged[key] = [value, p]
        out = [(value, p) for value, p in merged.values()]
        out.sort(key=lambda vp: -vp[1])
        return deepcopy(out)

    def values(self, path: str) -> List[Any]:
        """Every value a node (or a path into one) takes in the network, in the network's order."""
        network = self.dataset.fingerprint
        name, rest = resolve(_names(network), path)
        node = network.by_name[name]
        seen: Dict[str, Any] = {}
        for value in node.decoded_values():
            value = get_path(value, rest) if rest else value
            seen.setdefault(encode(value), value)
        return deepcopy(list(seen.values()))

    def probability(
        self,
        *,
        browser: Names = None,
        os: Names = None,
        device: Names = None,
        locale: Names = None,
        screen: Optional[Screen] = None,
        conditions: Optional[Conditions] = None,
        gpu: str = 'hardware',
    ) -> float:
        """The share of the network's devices that meet the conditions (0 when none do).

        gpu: as in generate; "any" counts every device.
        """
        tests = self._tests(browser, os, device, locale, screen, conditions, gpu)
        network = self.dataset.fingerprint
        try:
            return network.probability(self._evidence(network, tests))
        except InvalidConstraints:
            return 0.0

    @property
    def nodes(self) -> List[str]:
        """The fingerprint network's node names, in sampling order."""
        return [n.name for n in self.dataset.fingerprint.nodes]

    # Conditions ----------------------------------------------------------------------------------

    def _tests(
        self,
        browser: Names,
        os: Names,
        device: Names,
        locale: Names,
        screen: Optional[Screen],
        conditions: Optional[Conditions],
        gpu: str = 'hardware',
    ) -> List[Tuple[str, Test]]:
        tests: List[Tuple[str, Test]] = []
        if gpu != 'any':
            gpu_test = G.test(gpu)
            if 'videoCard' in _names(self.dataset.fingerprint):
                tests.append(('videoCard', gpu_test))
            elif gpu == 'software':
                raise InvalidConstraints('this data has no videoCard node to find a software renderer in')
        if browser is not None:
            specs = _browsers(browser)
            tests.append(('client.browser', compile_condition(frozenset(name for name, _, _ in specs))))
            if any(low is not None or high is not None for _, low, high in specs):
                # Version bounds belong to their browser: one test on the (browser, version) pair.
                tests.append(('client', _browser_version_pair(specs)))
        if os is not None:
            tests.append(('client.os', compile_condition(frozenset(_os_names(os)))))
        if device is not None:
            tests.append(('client.device', compile_condition(frozenset(_lower_names(device)))))
        if locale is not None:
            tests.append(('navigator.languages', _locale_test(locale)))
        if screen is not None and screen.is_set():
            tests.append(('screen', screen))
        for path, spec in (conditions or {}).items():
            tests.append((path, compile_condition(spec)))
        return tests

    def _evidence(self, network: Network, tests: List[Tuple[str, Test]]) -> Evidence:
        names = _names(network)
        per_node: Dict[str, List[Tuple[Tuple[str, ...], Test, str]]] = {}
        pairs: List[Test] = []
        for path, test in tests:
            if path == 'client':  # a joint test on browser and version
                pairs.append(test)
                continue
            name, rest = resolve(names, path)
            per_node.setdefault(name, []).append((rest, test, path))
        evidence: Evidence = {}
        for name, items in per_node.items():
            node = network.by_name[name]
            allowed = set(range(len(node.values)))
            for rest, test, path in items:
                matching = {
                    i for i in allowed if test(get_path(node.decoded(i), rest) if rest else node.decoded(i))
                }
                if not matching:
                    raise InvalidConstraints(f'no {name} in the data meets the condition on {path!r}')
                allowed = matching
            evidence[node.index] = frozenset(allowed)
        if pairs:
            # Browser-and-version bounds are one condition on the user agent, the parent of both.
            ua = network.by_name['userAgent']
            browser_node, version_node = (
                network.by_name['client.browser'],
                network.by_name['client.browserVersion'],
            )
            allowed_ua = set(evidence.get(ua.index, range(len(ua.values))))
            assignment = [-1] * len(network.nodes)
            keep = set()
            for u in allowed_ua:
                assignment[ua.index] = u
                b = network.lookup(browser_node, assignment)
                v = network.lookup(version_node, assignment)
                if b is None or v is None:
                    continue
                if any(
                    all(test((browser_node.decoded(bi), version_node.decoded(vi))) for test in pairs)
                    for bi in b.idx
                    for vi in v.idx
                ):
                    keep.add(u)
            if not keep:
                raise InvalidConstraints(
                    'no user agent in the data has the browser at the versions asked for'
                )
            evidence[ua.index] = frozenset(keep)
        return evidence

    # Real devices --------------------------------------------------------------------------------

    def _matching_devices(self, tests: List[Tuple[str, Test]]) -> List[Dict[str, Any]]:
        rows = self.dataset.devices()
        compiled = []
        for path, test in tests:
            if path == 'client':
                compiled.append(
                    lambda row, t=test: t((row.get('client.browser'), row.get('client.browserVersion')))
                )
            else:
                compiled.append(lambda row, p=path, t=test: t(_row_get(row, p)))
        matches = [row for row in rows if all(c(row) for c in compiled)]
        if not matches:
            for (path, _), c in zip(tests, compiled):
                if not any(c(row) for row in rows):
                    raise InvalidConstraints(f'no real device meets the condition on {path!r}')
            raise RestrictiveConstraints('No real device meets these conditions together.')
        return matches

    def _from_devices(self, tests: List[Tuple[str, Test]], version: Optional[str]) -> Fingerprint:
        if version is not None:
            tests = [
                *tests,
                ('network.navigation.httpVersion', lambda v: H.recorded_http_version(v) == version),
            ]
        matches = self._matching_devices(tests)
        row = matches[self.rng.below(len(matches))]
        nodes = deepcopy(row)
        own = H.for_device(self.dataset, self.rng, nodes)
        if own is None:
            headers, version = H.for_fingerprint(self.dataset, self.rng, nodes, version)
        else:
            headers, version = own
        return Fingerprint(
            nodes, headers, version, 'devices', self.dataset.tag, tuple(nodes), self.dataset.font_groups
        )

    def _trace_devices(self, target: str, tests: List[Tuple[str, Test]]) -> List[Tuple[Any, float]]:
        matches = self._matching_devices(tests)
        counts: Dict[str, List[Any]] = {}
        for row in matches:
            value = _row_get(row, target)
            key = encode(value)
            if key in counts:
                counts[key][1] += 1
            else:
                counts[key] = [value, 1]
        out = [(value, n / len(matches)) for value, n in counts.values()]
        out.sort(key=lambda vp: -vp[1])
        return deepcopy(out)


# Helpers -----------------------------------------------------------------------------------------


def resolve(names: Iterable[str], path: str) -> Tuple[str, Tuple[str, ...]]:
    """(node name, keys into its value) for a path: the longest node name the path starts with."""
    names = names if isinstance(names, (set, frozenset, dict)) else set(names)
    parts = path.split('.')
    for cut in range(len(parts), 0, -1):
        name = '.'.join(parts[:cut])
        if name in names:
            return name, tuple(parts[cut:])
    raise InvalidNode(f'the data has no node {path!r}')


def _names(network: Network) -> Dict[str, Any]:
    return network.by_name


_SHARED_LOCK = Lock()
_SHARED: Optional[Generator] = None


def _shared_generator() -> Generator:
    """Load the default generator once for both legacy adapters."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = Generator()
        return _SHARED


def _row_get(row: Dict[str, Any], path: str) -> Any:
    parts = path.split('.')
    for cut in range(len(parts), 0, -1):
        name = '.'.join(parts[:cut])
        if name in row:
            return get_path(row[name], parts[cut:])
    return None


def _lower_names(names: Names) -> List[str]:
    if isinstance(names, str):
        return [names.lower()]
    return [str(n).lower() for n in names or ()]


def _os_names(names: Names) -> List[str]:
    return [OS_ALIASES.get(n, n) for n in _lower_names(names)]


BrowserSpec = Tuple[str, Optional[int], Optional[int]]


def _browsers(browser: Names) -> List[BrowserSpec]:
    """[(name, min version, max version)] from names and Browser objects."""
    items = [browser] if isinstance(browser, str) or hasattr(browser, 'name') else list(browser or ())
    out = []
    for item in items:
        if isinstance(item, str):
            out.append((item.lower(), None, None))
        else:
            out.append(
                (
                    str(item.name).lower(),
                    getattr(item, 'min_version', None),
                    getattr(item, 'max_version', None),
                )
            )
    if not out:
        raise InvalidConstraints('browser names no browser')
    return out


def _in_range(version: Any, low: Optional[int], high: Optional[int]) -> bool:
    if low is None and high is None:
        return True
    if not isinstance(version, int) or isinstance(version, bool):
        return False
    return (low is None or version >= low) and (high is None or version <= high)


def _browser_version_pair(specs: List[BrowserSpec]) -> Test:
    return lambda pair: any(pair[0] == name and _in_range(pair[1], low, high) for name, low, high in specs)


def _locale_test(locale: Names) -> Test:
    wanted = _lower_names(locale)

    def test(languages: Any) -> bool:
        if not isinstance(languages, list) or not languages or not isinstance(languages[0], str):
            return False
        first = languages[0].lower()
        return any(first == w or ('-' not in w and first.split('-', 1)[0] == w) for w in wanted)

    return test
