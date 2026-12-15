"""BrowserForge 1's HeaderGenerator, on the new engine and data.

New code should use browserforge.Generator.headers(). This keeps the 1.x signature and behaviour:
browsers, OSes, devices and locales to choose from, Browser version bounds, an HTTP version,
non-strict relaxation of constraints that cannot be met (locales, then devices, then OSes, then
browsers), and title-cased names.
"""

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Literal, Optional, Tuple, Union

from browserforge.core import headers as H
from browserforge.core.errors import BrowserForgeError
from browserforge.core.generator import _shared_generator

from .utils import get_user_agent, pascalize_headers, tuplify

try:
    from typing import TypeAlias  # novm
except ImportError:
    from typing_extensions import TypeAlias  # <3.10

SUPPORTED_BROWSERS = ('chrome', 'firefox', 'safari', 'edge')
SUPPORTED_OPERATING_SYSTEMS = ('windows', 'macos', 'linux', 'android', 'ios')
SUPPORTED_DEVICES = ('desktop', 'mobile')
SUPPORTED_HTTP_VERSIONS = ('1', '2')
MISSING_VALUE_DATASET_TOKEN = '*MISSING_VALUE*'
ListOrString: TypeAlias = Union[Tuple[str, ...], List[str], str]


@dataclass
class Browser:
    """Represents a browser specification with name, min/max version, and HTTP version"""

    name: str
    min_version: Optional[int] = None
    max_version: Optional[int] = None
    http_version: Union[str, int] = '2'

    def __post_init__(self):
        if isinstance(self.http_version, int):
            self.http_version = str(self.http_version)
        if (
            isinstance(self.min_version, int)
            and isinstance(self.max_version, int)
            and self.min_version > self.max_version
        ):
            raise ValueError(
                f'Browser min version constraint ({self.min_version}) cannot exceed max version ({self.max_version})'
            )


class HeaderGenerator:
    """Generates HTTP headers based on a set of constraints"""

    relaxation_order: Tuple[str, ...] = ('locales', 'devices', 'operatingSystems', 'browsers')

    def __init__(
        self,
        browser: Union[ListOrString, Iterable[Browser]] = SUPPORTED_BROWSERS,
        os: ListOrString = SUPPORTED_OPERATING_SYSTEMS,
        device: ListOrString = SUPPORTED_DEVICES,
        locale: ListOrString = 'en-US',
        http_version: Literal[1, 2] = 2,
        strict: bool = False,
    ):
        """
        Parameters:
            browser: Browser name(s) or Browser object(s).
            os: Operating system(s) to generate headers for.
            device: Device(s) to generate the headers for.
            locale: Languages for the Accept-Language header, most preferred first.
            http_version: HTTP version of the headers (1 or 2).
            strict: Raise instead of relaxing constraints that cannot be met.
        """
        self.options: Dict[str, Any] = {
            'browsers': tuplify(browser),
            'os': tuplify(os),
            'devices': tuplify(device),
            'locales': tuplify(locale),
            'http_version': str(http_version),
            'strict': strict,
        }

    def generate(
        self,
        *,
        browser: Optional[Iterable[Union[str, Browser]]] = None,
        os: Optional[ListOrString] = None,
        device: Optional[ListOrString] = None,
        locale: Optional[ListOrString] = None,
        http_version: Optional[Literal[1, 2]] = None,
        user_agent: Optional[ListOrString] = None,
        strict: Optional[bool] = None,
        request_dependent_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """Generates headers using the default options and their possible overrides."""
        options = dict(self.options)
        for key, value in (('browsers', browser), ('os', os), ('devices', device), ('locales', locale)):
            if value is not None:
                options[key] = tuplify(value)
        if http_version is not None:
            options['http_version'] = str(http_version)
        if strict is not None:
            options['strict'] = strict
        agents = tuplify(user_agent)

        relaxable = ['locales', 'devices', 'os', 'browsers']
        while True:
            try:
                headers = self._generate(options, agents)
                break
            except BrowserForgeError:
                if options['http_version'] == '1':
                    # 1.x: HTTP/1.1 headers the data lacks come from the HTTP/2 ones, capitalised.
                    options['http_version'] = '2'
                    options['_capitalise'] = True
                    continue
                if options['strict'] or not relaxable:
                    raise ValueError(
                        'No headers based on this input can be generated. Please relax or change some of the requirements you specified.'
                    ) from None
                options[relaxable.pop(0)] = None

        headers = {**headers, **(request_dependent_headers or {})}
        if options.get('_capitalise'):
            headers.pop('te', None)  # sent over HTTP/2 only
        if options['http_version'] == '2' or options.get('_capitalise'):
            return pascalize_headers(headers)
        return headers

    def _generate(self, options: Dict[str, Any], agents: Optional[Tuple[str, ...]]) -> Dict[str, str]:
        http_version = options['http_version']
        browsers = options['browsers']
        if browsers is not None:
            browsers = [
                b if isinstance(b, Browser) else Browser(name=b, http_version=http_version) for b in browsers
            ]
        locales = options['locales'] or ('en-US',)
        return _shared_generator().headers(
            browser=browsers,
            os=options['os'],
            device=options['devices'],
            locale=list(locales),
            http_version=http_version,
            user_agent=agents,
        )

    def order_headers(self, headers: Dict[str, str]) -> Dict[str, str]:
        """Orders headers as the browser whose User-Agent they carry sends them."""
        user_agent = get_user_agent(headers)
        if user_agent is None:
            raise ValueError('Failed to find User-Agent in generated response')
        dataset = _shared_generator().dataset
        fam = H.family(None, user_agent)
        browser = 'edge' if 'Edg/' in user_agent else H.FAMILY_ORDER_KEY[fam]
        return H.order_headers(headers, dataset, browser, fam)
