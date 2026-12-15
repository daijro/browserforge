"""BrowserForge 1's FingerprintGenerator and Fingerprint, on the new engine and data.

New code should use browserforge.Generator, whose fingerprints carry every node the data has. This
keeps the 1.x classes, signature and output (the Fingerprint dataclass the injectors read), and the
1.x non-strict behaviour: constraints that cannot be met are relaxed (the screen first, then
locales, devices, OSes and browsers) instead of raising.
"""

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from browserforge.core import headers as H
from browserforge.core.errors import BrowserForgeError
from browserforge.core.generator import Screen, _shared_generator
from browserforge.headers.generator import HeaderGenerator
from browserforge.headers.utils import pascalize_headers

try:
    import orjson as json

    USE_ORJSON = True
except ImportError:
    import json

    USE_ORJSON = False


@dataclass
class ScreenFingerprint:
    availHeight: int
    availWidth: int
    availTop: int
    availLeft: int
    colorDepth: int
    height: int
    pixelDepth: int
    width: int
    devicePixelRatio: float
    pageXOffset: int
    pageYOffset: int
    innerHeight: int
    outerHeight: int
    outerWidth: int
    innerWidth: int
    screenX: int
    clientWidth: int
    clientHeight: int
    hasHDR: bool


@dataclass
class NavigatorFingerprint:
    userAgent: str
    userAgentData: Dict[str, str]
    doNotTrack: Optional[str]
    appCodeName: str
    appName: str
    appVersion: str
    oscpu: str
    webdriver: str
    language: str
    languages: List[str]
    platform: str
    deviceMemory: Optional[int]
    hardwareConcurrency: int
    product: str
    productSub: str
    vendor: str
    vendorSub: str
    maxTouchPoints: int
    extraProperties: Dict[str, str]


@dataclass
class VideoCard:
    renderer: str
    vendor: str


@dataclass
class Fingerprint:
    """Output data of the fingerprint generator"""

    screen: ScreenFingerprint
    navigator: NavigatorFingerprint
    headers: Dict[str, str]
    videoCodecs: Dict[str, str]
    audioCodecs: Dict[str, str]
    pluginsData: Dict[str, str]
    battery: Optional[Dict[str, str]]
    videoCard: Optional[VideoCard]
    multimediaDevices: List[str]
    fonts: List[str]
    mockWebRTC: Optional[bool]
    slim: Optional[bool]

    def dumps(self) -> str:
        """Dumps the dataclass as a JSON string."""
        if USE_ORJSON:
            return json.dumps(self).decode()
        return json.dumps(asdict(self))


_SCREEN_DEFAULTS = {
    name: (False if name == 'hasHDR' else 0) for name in ScreenFingerprint.__dataclass_fields__
}
_SCREEN_DEFAULTS.update(devicePixelRatio=1, colorDepth=24, pixelDepth=24)


def legacy_fingerprint(
    fp: Any, mock_webrtc: bool = False, slim: bool = False, languages: Optional[List[str]] = None
) -> Fingerprint:
    """A browserforge.Fingerprint as BrowserForge 1's dataclass."""
    nodes = fp.nodes
    screen = nodes.get('screen') or {}
    languages = languages or H.languages_of(nodes)
    navigator = {
        name: nodes.get(name)
        for name in (
            'userAgent', 'userAgentData', 'doNotTrack', 'appCodeName', 'appName', 'appVersion', 'oscpu',
            'webdriver', 'platform', 'deviceMemory', 'product', 'productSub', 'vendor', 'vendorSub',
            'extraProperties', 'hardwareConcurrency',
        )
    }  # fmt: skip
    navigator['languages'] = languages
    navigator['language'] = languages[0]
    navigator['maxTouchPoints'] = nodes.get('maxTouchPoints') or 0
    card = nodes.get('videoCard')
    return Fingerprint(
        screen=ScreenFingerprint(**{k: screen.get(k, d) for k, d in _SCREEN_DEFAULTS.items()}),
        navigator=NavigatorFingerprint(**navigator),
        headers=dict(fp.headers),
        videoCodecs=nodes.get('videoCodecs'),
        audioCodecs=nodes.get('audioCodecs'),
        pluginsData=nodes.get('pluginsData'),
        battery=nodes.get('battery'),
        videoCard=VideoCard(renderer=card.get('renderer'), vendor=card.get('vendor'))
        if isinstance(card, dict)
        else None,
        multimediaDevices=nodes.get('multimediaDevices'),
        fonts=nodes.get('fonts') or [],
        mockWebRTC=mock_webrtc,
        slim=slim,
    )


class FingerprintGenerator:
    """Generates realistic browser fingerprints"""

    def __init__(
        self,
        screen: Optional[Screen] = None,
        strict: bool = False,
        mock_webrtc: bool = False,
        slim: bool = False,
        **header_kwargs,
    ):
        """
        Parameters:
            screen: Screen constraints for the generated fingerprint.
            strict: Raise instead of relaxing constraints that cannot be met. Default is False.
            mock_webrtc: Whether to mock WebRTC when injecting the fingerprint. Default is False.
            slim: Disables performance-heavy evasions when injecting the fingerprint. Default is False.
            **header_kwargs: browser, os, device, locale and http_version, as HeaderGenerator takes them.
        """
        self.header_generator: HeaderGenerator = HeaderGenerator(**header_kwargs)
        self._locale_given = 'locale' in header_kwargs
        self.screen: Optional[Screen] = screen
        self.strict: bool = strict
        self.mock_webrtc: bool = mock_webrtc
        self.slim: bool = slim

    def generate(
        self,
        *,
        screen: Optional[Screen] = None,
        strict: Optional[bool] = None,
        mock_webrtc: Optional[bool] = None,
        slim: Optional[bool] = None,
        **header_kwargs,
    ) -> Fingerprint:
        """Generates a fingerprint and a matching set of ordered headers."""
        options = dict(self.header_generator.options)
        renames = {'browser': 'browsers', 'device': 'devices', 'locale': 'locales'}
        locale_given = self._locale_given or 'locale' in header_kwargs
        for key, value in header_kwargs.items():
            if key in ('user_agent', 'request_dependent_headers'):
                continue
            options[renames.get(key, key)] = (
                value if key == 'http_version' or value is None else _tuple(value)
            )
        strict = _first(strict, self.strict)
        screen = _first(screen, self.screen)
        user_agent = header_kwargs.get('user_agent')
        locales = list(options['locales'] or ()) if locale_given else None

        conditions: Dict[str, Any] = {}
        if user_agent is not None:
            conditions['userAgent'] = frozenset(_tuple(user_agent))
        browsers = options.get('browsers')
        http_version = str(options.get('http_version') or '2')
        relaxable = {
            # 1.x: HTTP/1.1 headers the data lacks come from the HTTP/2 ones.
            'http_version': http_version if http_version == '1' else None,
            'screen': screen if screen is not None and screen.is_set() else None,
            'locale': locales,
            'device': options.get('devices'),
            'os': options.get('os'),
            'browser': browsers,
        }
        generator = _shared_generator()
        while True:
            try:
                fp = generator.generate(
                    browser=relaxable['browser'],
                    os=relaxable['os'],
                    device=relaxable['device'],
                    locale=relaxable['locale'],
                    screen=relaxable['screen'],
                    http_version=relaxable['http_version'] if http_version == '1' else http_version,
                    conditions=conditions,
                )
                break
            except BrowserForgeError:
                remaining = [k for k, v in relaxable.items() if v is not None]
                if strict or not remaining:
                    raise ValueError(
                        'Cannot generate headers. User-Agent may be invalid, or screen constraints are too restrictive.'
                    ) from None
                relaxable[remaining[0]] = None

        headers = dict(fp.headers)
        languages = None
        if locales and relaxable['locale'] is None:
            # 1.x always honoured the locale: when no device in the data has it first, keep the
            # rest of the fingerprint and say these languages.
            languages = list(locales)
            fam = H.family(fp.browser, fp.user_agent)
            key = 'accept-language' if 'accept-language' in headers else 'Accept-Language'
            headers[key] = H.accept_language(languages, fam)
        headers.update(header_kwargs.get('request_dependent_headers') or {})
        if fp.http_version == '2' and http_version == '1':
            headers.pop('te', None)  # HTTP/1.1 headers made from HTTP/2 ones: te is HTTP/2's
        if fp.http_version == '2' or http_version == '1':
            headers = pascalize_headers(headers)
        fp.headers = headers
        return legacy_fingerprint(
            fp, _first(mock_webrtc, self.mock_webrtc), _first(slim, self.slim), languages
        )


def _tuple(value: Any) -> tuple:
    if isinstance(value, str) or not hasattr(value, '__iter__'):
        return (value,)
    return tuple(value)


def _first(*values):
    """Returns the first non-None value passed"""
    return next((v for v in values if v is not None), None)
