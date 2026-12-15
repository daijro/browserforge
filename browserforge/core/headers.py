"""Navigation request headers for a fingerprint, for a real device, or on their own.

The header network is fp-process's: per HTTP version, browser ("chrome/158.0.0.0"), OS and device,
the headers real browsers sent on a navigation (user agent, client hints, accept, accept-encoding,
dnt, upgrade-insecure-requests, connection, te). For a fingerprint they are drawn given its user
agent; when too few devices with that user agent sent headers for the network to describe them,
given the same browser and version on the same OS, then any version of the browser, then the
browser's engine (Edge, Opera and other Chromium browsers send Chrome's headers).

Whatever was drawn, a fingerprint's headers say what its navigator says: user-agent is its
userAgent, sec-ch-ua* are built from its userAgentData (a page compares the two), and
accept-language from its languages, in its browser's format. The fetch metadata of a top-level
navigation (sec-fetch-*, priority) is added; fp-process leaves it out of the network because its
probe is an iframe, whose values differ.
"""

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .dataset import Dataset
from .errors import DataError, InvalidConstraints, RestrictiveConstraints
from .network import Evidence, Network, _draw
from .rng import Rng
from .useragent import parse as parse_ua
from .values import Test

HTTP_NODE = '*HTTP_VERSION'
BROWSER_NODE = '*BROWSER'
OS_NODE = '*OPERATING_SYSTEM'
DEVICE_NODE = '*DEVICE'
HTTP_VALUES = {'2': '_2.0_', '1.1': '_1.1_'}
UA_NODE = {'2': 'user-agent', '1.1': 'User-Agent'}

CHROMIUM, FIREFOX, SAFARI = 'chromium', 'firefox', 'safari'
FAMILY_ORDER_KEY = {CHROMIUM: 'chrome', FIREFOX: 'firefox', SAFARI: 'safari'}
CHROMIUM_PLATFORMS = {
    'windows': 'Windows',
    'macos': 'macOS',
    'linux': 'Linux',
    'android': 'Android',
    'chromeos': 'Chrome OS',
}

# A top-level navigation the user started (typed URL, bookmark): what Chromium and Firefox send.
# Safari sends no Sec-Fetch-User.
FETCH_METADATA = {
    CHROMIUM: (('sec-fetch-site', 'none'), ('sec-fetch-mode', 'navigate'), ('sec-fetch-user', '?1'),
               ('sec-fetch-dest', 'document'), ('priority', 'u=0, i')),
    FIREFOX: (('sec-fetch-dest', 'document'), ('sec-fetch-mode', 'navigate'), ('sec-fetch-site', 'none'),
              ('sec-fetch-user', '?1'), ('priority', 'u=0, i')),
    SAFARI: (('sec-fetch-dest', 'document'), ('sec-fetch-site', 'none'), ('sec-fetch-mode', 'navigate'),
             ('priority', 'u=0, i')),
}  # fmt: skip

_UPPER = {'dnt', 'rtt', 'ect'}


def normalize_http_version(version: Any) -> Optional[str]:
    if version is None:
        return None
    text = str(version).strip().upper().replace('HTTP/', '')
    if text in ('1', '1.1', '1.0'):
        return '1.1'
    if text in ('2', '2.0'):
        return '2'
    raise InvalidConstraints(f'http_version must be 1 or 2, not {version!r}')


def recorded_http_version(version: Any) -> Optional[str]:
    if isinstance(version, str):
        if version.startswith('1'):
            return '1.1'
        if version.startswith('2'):
            return '2'
    return None


def family(browser: Optional[str], user_agent: Optional[str] = None) -> str:
    if browser == 'firefox' or (browser is None and user_agent and 'Firefox/' in user_agent):
        return FIREFOX
    if browser == 'safari' or (
        browser is None and user_agent and 'Chrome/' not in user_agent and 'Safari/' in user_agent
    ):
        return SAFARI
    return CHROMIUM


def pascalize(name: str) -> str:
    if name.startswith(':') or name.startswith('sec-ch-'):
        return name
    if name in _UPPER:
        return name.upper()
    return '-'.join(part.capitalize() for part in name.split('-'))


def accept_language(languages: Sequence[str], fam: str) -> str:
    """The Accept-Language header a browser builds from its language list."""
    languages = [lang for lang in languages if lang] or ['en-US']
    if fam == FIREFOX:
        # nsHttpHandler::PrepareAcceptLanguages: q falls by 1/n per language, one decimal under
        # ten languages, two from ten.
        n = len(languages)
        step = 1.0 / n
        q = 1.0
        out = [languages[0]]
        for lang in languages[1:]:
            q -= step
            if n < 10:
                out.append(f'{lang};q=0.{int(q * 10 + 0.5)}')
            else:
                out.append(f'{lang};q=0.{int(q * 100 + 0.5):02d}')
        return ','.join(out)
    if fam == SAFARI:
        # Safari sends its first language and, for a regional one, the bare language after it.
        first = languages[0]
        base = first.split('-', 1)[0]
        return f'{first},{base};q=0.9' if base != first else first
    # Chromium adds each regional language's bare language after its run (en-US,fr -> en-US,en,fr)
    # when the list lacks it (net::HttpUtil::ExpandLanguageList), then q falls by 0.1 per
    # language, to no lower than 0.1.
    expanded: List[str] = []
    i = 0
    while i < len(languages):
        base = languages[i].split('-', 1)[0]
        while i < len(languages) and languages[i].split('-', 1)[0] == base:
            expanded.append(languages[i])
            i += 1
        if base not in languages and base not in expanded:
            expanded.append(base)
    out = [expanded[0]]
    for i, lang in enumerate(expanded[1:], start=1):
        out.append(f'{lang};q={max(10 - i, 1) / 10:.1f}')
    return ','.join(out)


def client_hints(ua_data: Dict[str, Any]) -> Dict[str, str]:
    """sec-ch-ua, sec-ch-ua-mobile and sec-ch-ua-platform from navigator.userAgentData."""
    brands = ua_data.get('brands') or []
    return {
        'sec-ch-ua': ', '.join(
            f'"{b.get("brand")}";v="{b.get("version")}"' for b in brands if isinstance(b, dict)
        ),
        'sec-ch-ua-mobile': '?1' if ua_data.get('mobile') else '?0',
        'sec-ch-ua-platform': f'"{ua_data.get("platform") or ""}"',
    }


def order_headers(
    headers: Dict[str, str],
    dataset: Dataset,
    browser: Optional[str],
    fam: str,
    order: Optional[Sequence[str]] = None,
) -> Dict[str, str]:
    """`headers` in the order the browser sends them: a device's own order, else its browser's.

    A device's own order lacks the headers its recording left out (fetch metadata, priority):
    those go where the browser's order puts them, after the header they follow there.
    """
    key = browser if browser in dataset.headers_order else FAMILY_ORDER_KEY[fam]
    general = [n.lower() for n in dataset.headers_order.get(key) or ()]
    if order is None:
        order = general
    else:
        order = merge_orders([n.lower() for n in order], general)
    position: Dict[str, int] = {}
    for i, name in enumerate(order):
        position.setdefault(name, i)
        position.setdefault(name.lower(), i)
    names = list(headers)
    ranked = sorted(
        range(len(names)),
        key=lambda i: (position.get(names[i], position.get(names[i].lower(), len(order))), i),
    )
    return {names[i]: headers[names[i]] for i in ranked}


def merge_orders(own: List[str], general: List[str]) -> List[str]:
    """`own` with every name only `general` has, each placed after its predecessor in `general`."""
    out = list(own)
    for i, name in enumerate(general):
        if name in out:
            continue
        before = next((general[j] for j in range(i - 1, -1, -1) if general[j] in out), None)
        out.insert(out.index(before) + 1 if before is not None else 0, name)
    return out


def finish(
    headers: Dict[str, str],
    version: str,
    dataset: Dataset,
    browser: Optional[str],
    fam: str,
    languages: Optional[Sequence[str]],
    order: Optional[Sequence[str]] = None,
) -> Dict[str, str]:
    """Adds accept-language and fetch metadata, then orders and (HTTP/1.1) capitalises."""
    out = {k.lower(): v for k, v in headers.items()}
    if languages is not None:
        out['accept-language'] = accept_language(languages, fam)
    for name, value in FETCH_METADATA[fam]:
        out.setdefault(name, value)
    if version == '1.1':
        out = {pascalize(k): v for k, v in out.items()}
    else:
        out.pop('connection', None)  # connection-specific headers are illegal in HTTP/2
    return order_headers(out, dataset, browser, fam, order)


# Drawing from the network ------------------------------------------------------------------------


def _evidence(network: Network, tests: Dict[str, Test]) -> Optional[Evidence]:
    """Allowed value indices per node; None when a test matches no value of its node."""
    evidence: Evidence = {}
    for name, test in tests.items():
        node = network.by_name.get(name)
        if node is None:
            return None
        allowed = frozenset(i for i, v in enumerate(node.decoded_values()) if test(v))
        if not allowed:
            return None
        evidence[node.index] = allowed
    return evidence


Attempt = Callable[[str], Dict[str, Test]]


def draw(
    dataset: Dataset, rng: Rng, attempts: Sequence[Attempt], versions: Sequence[str]
) -> Tuple[Dict[str, str], str, int]:
    """Headers from the first attempt (conditions per HTTP version) any device meets.

    Returns (headers, HTTP version, attempt index). The version is drawn in proportion to how
    many devices meet the attempt with each.
    """
    network = dataset.headers
    for n, attempt in enumerate(attempts):
        options: List[Tuple[str, Evidence]] = []
        weights: List[float] = []
        for version in versions:
            tests = dict(attempt(version))
            tests[HTTP_NODE] = _equals(HTTP_VALUES[version])
            evidence = _evidence(network, tests)
            if evidence is None:
                continue
            weight = network.probability(evidence)
            if weight > 0:
                options.append((version, evidence))
                weights.append(weight)
        if not options:
            continue
        version, evidence = options[_draw(rng, weights)]
        assignment = network.sample(rng, evidence)
        headers = {}
        for node in network.nodes:
            if node.name.startswith('*'):
                continue
            value = node.decoded(assignment[node.index])
            if isinstance(value, str):
                headers[node.name] = value
        return headers, version, n
    raise RestrictiveConstraints('No headers in the data match these conditions.')


def _equals(value: Any) -> Test:
    return lambda v: v == value


def for_fingerprint(
    dataset: Dataset, rng: Rng, nodes: Dict[str, Any], http_version: Optional[str]
) -> Tuple[Dict[str, str], str]:
    """Navigation headers that agree with a generated fingerprint."""
    ua = nodes.get('userAgent')
    if not isinstance(ua, str):
        raise DataError('the fingerprint has no user agent')
    browser = nodes.get('client.browser')
    major = nodes.get('client.browserVersion')
    os, device = nodes.get('client.os'), nodes.get('client.device')
    fam = family(browser, ua)
    family_names = {CHROMIUM: ('chrome', 'edge', 'opera'), FIREFOX: ('firefox',), SAFARI: ('safari',)}[fam]

    # Every other header hangs off the user agent, so each attempt is a condition on it: the
    # fingerprint's own, then ever looser matches of what it parses to.
    def by_parse(test: Callable[[Tuple[Any, ...], str], bool]) -> Attempt:
        return lambda v: {UA_NODE[v]: lambda s: isinstance(s, str) and test(parse_ua(s), s)}

    attempts: List[Attempt] = [
        lambda v: {UA_NODE[v]: _equals(ua)},
        by_parse(lambda p, s: p == (browser, major, os, device)),
        by_parse(lambda p, s: (p[0], p[2], p[3]) == (browser, os, device)),
        by_parse(lambda p, s: p[0] in family_names and (p[2], p[3]) == (os, device)),
        by_parse(lambda p, s: p[0] in family_names and p[3] == device),
        by_parse(lambda p, s: p[0] in family_names),
    ]
    versions = [http_version] if http_version else ['2', '1.1']
    headers, version, _ = draw(dataset, rng, attempts, versions)
    for name in ('user-agent', 'User-Agent'):
        headers.pop(name, None)
    headers[UA_NODE[version]] = ua
    ua_data = nodes.get('userAgentData')
    if isinstance(ua_data, dict) and ua_data.get('brands'):
        headers.update(client_hints(ua_data))
    elif fam != CHROMIUM:
        for name in ('sec-ch-ua', 'sec-ch-ua-mobile', 'sec-ch-ua-platform'):
            headers.pop(name, None)
    extra = nodes.get('extraProperties')
    gpc = extra.get('globalPrivacyControl') if isinstance(extra, dict) else None
    if isinstance(gpc, bool):
        headers.pop('Sec-Gpc', None)
        if gpc:
            headers['sec-gpc'] = '1'
        else:
            headers.pop('sec-gpc', None)
    # The order devices with this fingerprint's user agent sent their headers in, when the data has it.
    order = nodes.get('network.navigationHeaderOrder')
    order = order if isinstance(order, list) and order else None
    return finish(headers, version, dataset, browser, fam, languages_of(nodes), order), version


def languages_of(nodes: Dict[str, Any]) -> List[str]:
    languages = nodes.get('navigator.languages')
    if isinstance(languages, list) and languages:
        return [str(lang) for lang in languages]
    language = nodes.get('navigator.language')
    return [language] if isinstance(language, str) and language else ['en-US']


def for_device(dataset: Dataset, rng: Rng, device: Dict[str, Any]) -> Optional[Tuple[Dict[str, str], str]]:
    """A real device's own navigation headers in their recorded order for HTTP/1.1 or HTTP/2."""
    nav = device.get('network.navigation')
    if (
        not isinstance(nav, dict)
        or not isinstance(nav.get('headers'), dict)
        or not nav['headers'].get('user-agent')
    ):
        return None
    version = recorded_http_version(str(nav.get('httpVersion') or '2'))
    if version is None:
        return None
    headers = {k: v for k, v in nav['headers'].items() if isinstance(v, str)}
    browser = device.get('client.browser')
    fam = family(browser, headers.get('user-agent'))
    order = device.get('network.navigationHeaderOrder')
    languages = None if 'accept-language' in headers else languages_of(device)
    out = finish(
        headers, version, dataset, browser, fam, languages, order if isinstance(order, list) else None
    )
    return out, version


def standalone(
    dataset: Dataset,
    rng: Rng,
    tests: Dict[str, Test],
    ua_test: Optional[Test],
    http_version: Optional[str],
    languages: Sequence[str],
) -> Tuple[Dict[str, str], str]:
    """Headers drawn from the header network alone, under a test on the user agent and
    conditions on the network's other nodes."""

    def attempt(version: str) -> Dict[str, Test]:
        out = dict(tests)
        if ua_test is not None:
            name = UA_NODE[version]
            condition = out.get(name)
            out[name] = lambda v: isinstance(v, str) and ua_test(v) and (condition is None or condition(v))
        return out

    for name in tests:
        if name not in dataset.headers.by_name:
            raise InvalidConstraints(f'the header network has no node {name!r}')
    versions = [http_version] if http_version else ['2', '1.1']
    headers, version, _ = draw(dataset, rng, [attempt], versions)
    agent = headers.get(UA_NODE[version]) or ''
    browser, _, os, _ = parse_ua(agent)
    fam = family(browser, agent)
    platform = CHROMIUM_PLATFORMS.get(os) if os else None
    hint = 'sec-ch-ua-platform'
    # A fallback branch can draw the user agent independently of the platform hint.
    if fam == CHROMIUM and platform and hint in headers and hint not in tests:
        headers[hint] = f'"{platform}"'
    return finish(headers, version, dataset, browser, fam, languages), version
