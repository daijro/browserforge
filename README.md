<h1 align="center">
    BrowserForge
</h1>

<p align="center">
    <a href="https://github.com/daijro/browserforge/blob/main/LICENSE">
        <img src="https://img.shields.io/github/license/daijro/browserforge.svg?color=yellow">
    </a>
    <a href="https://python.org/">
        <img src="https://img.shields.io/badge/python-3.9%2B-blue">
    </a>
    <a href="https://pypi.org/project/browserforge/">
        <img alt="PyPI" src="https://img.shields.io/pypi/v/browserforge.svg?color=orange">
    </a>
    <a href="https://pepy.tech/project/browserforge">
        <img alt="PyPI" src="https://static.pepy.tech/badge/browserforge">
    </a>
    <a href="https://github.com/ambv/black">
        <img src="https://img.shields.io/badge/code%20style-black-black.svg">
    </a>
    <a href="https://github.com/PyCQA/isort">
        <img src="https://img.shields.io/badge/imports-isort-yellow.svg">
    </a>
    <a href="http://mypy-lang.org">
        <img src="http://www.mypy-lang.org/static/mypy_badge.svg">
    </a>
</p>

<h4 align="center">
    🎭 Intelligent browser header & fingerprint generator
</h4>

---

## What is it?

BrowserForge is a browser header and fingerprint generator that mimics the frequency of different browsers, operating systems, and devices found in the wild.

BrowserForge started as a Python reimplementation of [Apify's fingerprint-suite](https://github.com/apify/fingerprint-suite). The Python and TypeScript generators use public Bayesian distributions trained by fp-process on observations classified as human. Whole-device sampling uses a separate, private export.

---

## Sponsors

<a href="https://serpapi.com/use-cases/web-search-api?utm_source=camoufox" target="_blank">
    <img width="250" alt="color horizontal" src="https://github.com/user-attachments/assets/cdf90178-869e-4f85-8288-3fe32da319d9"/>
</a>

[SerpApi, a web search API](https://serpapi.com/use-cases/web-search-api?utm_source=camoufox) to scrape Google and other search engines with a simple API.

---

## Features

- Uses a Bayesian generative network to mimic actual web traffic
- Easy and simple for humans to use
- Extensive customization options for browsers, operating systems, devices, locales, and HTTP version
- Written with type safety

---

## Installation

Python 3.9 or newer

```bash
pip install browserforge
```

Node.js 20 or newer

```bash
npm install browserforge-js
```

Both packages bundle the same fingerprint and header model. It is retrained every week from real, human-classified browser recordings and released as a new patch version on PyPI, npm, and [GitHub Releases](https://github.com/daijro/browserforge/releases) (each release names its model, and attaches its files). Upgrade to take the newest model, and pin an exact version for reproducible fingerprints.

```bash
pip install --upgrade browserforge
npm install browserforge-js@latest
```

To use other data, pass a data directory to the generator or set `BROWSERFORGE_DATA`.

## Generate a fingerprint

```python
from browserforge import Generator, Screen

generator = Generator(seed=42)
fingerprint = generator.generate(
    browser='firefox',
    os='windows',
    locale='en',
    screen=Screen(min_width=1200),
    conditions={'hardwareConcurrency': (4, 8, 12, 16)},
)

print(fingerprint.user_agent)
print(fingerprint.get('videoCard.renderer'))
print(fingerprint.headers)
```

```ts
import { Generator } from "browserforge-js";

const generator = new Generator({ seed: 42 });
const fingerprint = generator.generate({
  browser: "firefox",
  os: "windows",
  locale: "en",
  screen: { minWidth: 1200 },
  conditions: { hardwareConcurrency: new Set([4, 8, 12, 16]) },
});

console.log(fingerprint.userAgent);
console.log(fingerprint.get("videoCard.renderer"));
console.log(fingerprint.headers);
```

`fingerprint.nodes` contains the complete decoded sample. Fields available in a particular release are listed by `generator.nodes`. Examples include `userAgent`, `screen`, `videoCard`, `fonts`, `webgl`, and `cpu.arch`. Client metadata is available under `client.browser`, `client.browserVersion`, `client.os`, and `client.device`. The fingerprint also reports the data tag, source, and HTTP version. Serialize with `fingerprint.to_dict()` in Python or `JSON.stringify(fingerprint)` in TypeScript.

Browser, OS, device, and locale accept one name or several alternatives. Use `Browser("firefox", min_version=150)` from `browserforge.headers` in Python or `{ name: "firefox", minVersion: 150 }` in TypeScript for major-version bounds. A regional locale like `en-US` matches that first language and `en` matches any English first language.

Conditions accept a literal JSON value, a predicate, or alternatives. Supply a tuple, set, or frozenset for alternatives in Python and a `Set` in TypeScript. Lists or arrays match whole JSON arrays. Dotted paths use the longest matching node name and then access the remaining object keys or array indices.

### Software rendering

Fingerprints carry a real GPU by default. A browser on a machine without a usable GPU renders WebGL on the CPU, and a GPU name in its fingerprint would not match what it draws. Ask for `gpu="software"` (`{ gpu: "software" }` in TypeScript) to get a device recorded with a software renderer: Microsoft Basic Render Driver on Windows, or SwiftShader or llvmpipe on Linux. The rest of the device, WebGL parameters included, comes from software-rendered recordings too. Apple and Android devices always have a GPU, so asking for one with software rendering raises `RestrictiveConstraints`. `gpu="any"` draws both kinds as recorded. A virtual machine's GPU (VMware, VirtualBox, Parallels) is never drawn. `trace` and `probability` take the same option, with the same default.

```python
fingerprint = generator.generate(os='linux', browser='firefox', gpu='software')
print(fingerprint.get('videoCard.renderer'))  # llvmpipe (LLVM ...)
```

### Fonts

`fingerprint.fonts` says how the font list is made up. A real machine has the fonts of one OS version, plus what its owner installed: whole bundles (an office suite installs dozens of families together) and single families.

| Field | Meaning |
| --- | --- |
| `base` | The id of the OS version's own font set, such as `win11` or `ubuntu2404`. `None`/`null` on phones and with data that has no font groups. |
| `groups` | The ids of the font groups installed on top, such as `office`. A group is present whole or not at all. |
| `extra` | Families installed one by one. |
| `families` | Every family, sorted. The same list as `fingerprint.nodes["fonts"]`. |

```python
fonts = generator.generate(os='windows').fonts
print(fonts.base, fonts.groups, fonts.extra, len(fonts.families))  # win11 ['office'] ['Lato'] 245
```

```ts
const { base, groups, extra, families } = generator.generate({ os: "windows" }).fonts;
```

The parts are the nodes `fonts.base`, `fonts.groups`, and `fonts.extra`, and take conditions like any other node. A browser that can only render some groups asks for those and never gets a list it cannot back:

```python
renderable = {'office', 'cascadia'}
generator.generate(os='windows', conditions={'fonts.groups': lambda groups: set(groups) <= renderable})
```

`nodes["fonts"]` is computed from the three, so code that reads the full list needs no change. Some groups only exist on devices of one locale; a fingerprint with another first language never has them. With such data `fonts` is not a network node for desktop devices: put conditions on `fonts.base`, `fonts.groups`, or `fonts.extra`. The catalogue behind the ids is `generator.dataset.font_groups.raw` (`generator.dataset.fontGroups.raw` in TypeScript). Data without font groups (release formats 1 and 2) gives `base` as `None`, empty `groups` and `extra`, and `families` as the recorded list.

## Inspect distributions and generate headers

| Operation | Python | TypeScript |
| --- | --- | --- |
| Values observed for a path | `g.values("videoCard.renderer")` | `g.values("videoCard.renderer")` |
| Exact conditional probabilities | `g.trace("screen.width", browser="chrome")` | `g.trace("screen.width", { browser: "chrome" })` |
| Probability of meeting conditions | `g.probability(browser="firefox")` | `g.probability({ browser: "firefox" })` |
| Ordered navigation headers | `g.headers(browser="chrome", http_version=2)` | `g.headers({ browser: "chrome", httpVersion: 2 })` |

`trace` returns `[value, probability]` pairs in descending probability order. Headers generated with a fingerprint use its user agent, languages, and available client hints. Header generation accepts HTTP/1.1 and HTTP/2 where the corpus has coverage. Standalone `headers` treats `locale` as the ordered list of Accept-Language preferences.

`InvalidNode` identifies an unknown network path. `InvalidConstraints` identifies a condition with no matching value. `RestrictiveConstraints` means the data cannot satisfy the conditions together. A seed in the range 0 to 2⁵³−1 reproduces the same draws across Python and TypeScript with the same data and calls.

## Local exports and recorded devices

Pass a raw fp-process release directory or an unpacked compact data release as `Generator("/path/to/release")` in Python or `new Generator({ data: "/path/to/release" })` in TypeScript. Both libraries also recognize `BROWSERFORGE_DATA`.

A data release names its format in `manifest.json`, and both libraries read all three:

| Format | Contents |
| --- | --- |
| 1 | BrowserForge 1.2.4's files. Browser, OS, and device are concluded from each user agent. |
| 2 | The fingerprint network carries `client.browser`, `client.browserVersion`, `client.os`, and `client.device`. |
| 3 | Fonts are drawn as `fonts.base`, `fonts.groups`, and `fonts.extra`. The fingerprint network's file carries the catalogue of bases and groups as `fontGroups` beside its nodes, and the full `fonts` list is computed. Read by BrowserForge 2.1 and newer; older versions refuse the release and ask for an upgrade. |

To sample whole recorded devices, point `BROWSERFORGE_DEVICES` or the generator's `devices` option to the private release's `devices.jsonl.gz`. Call `generate(source="devices")` or `generate({ source: "devices" })`. Device-source `trace` reports an empirical distribution over the matching recordings. For a device recorded over HTTP/3, the fingerprint keeps the recording in its nodes and generates navigation headers for a supported HTTP version. The registry packages contain the public model files.

The Python CLI reads the same corpus.

```bash
browserforge info
browserforge generate --browser firefox --os windows --count 3 --seed 42
browserforge trace screen.width --browser chrome
browserforge headers --browser safari --http-version 2
browserforge values videoCard.renderer
browserforge compact /path/to/raw-release /path/to/compact-release
```

## Legacy Python API

The examples below use the 1.x `HeaderGenerator`, `FingerprintGenerator`, and injectors. Convert a fingerprint from the new `Generator` with `fingerprint.to_legacy()`. Install `browserforge[all]` to enable the optional `orjson` serializer.

See [Camoucore migration](MIGRATING.md) for the fpgen and fpgen-js API mapping, and [release setup](RELEASING.md) for the data pipeline.

---

## Generating Headers

### Simple usage

```py
>>> from browserforge.headers import HeaderGenerator
>>> headers = HeaderGenerator()
>>> headers.generate()
{'sec-ch-ua': '"Chromium";v="142", "Google Chrome";v="142", "Not_A Brand";v="99"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"', 'Upgrade-Insecure-Requests': '1', 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36', 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8', 'Sec-Fetch-Site': '?1', 'Sec-Fetch-Mode': 'same-site', 'Sec-Fetch-User': 'document', 'Sec-Fetch-Dest': 'navigate', 'Accept-Encoding': 'gzip, deflate, br, zstd', 'Accept-Language': 'en-US;q=1.0, en;q=0.9, de;q=0.8'}
```

### Using with requests

Headers can be added to a session in [requests](https://github.com/psf/requests) (or similar libraries) by assigning them to the `headers` attribute:

```py
import requests
session = requests.Session()
# Set the session headers
session.headers = headers.generate()
```

<details>
<summary>Parameters for HeaderGenerator</summary>

```
Parameters:
    browser (Union[ListOrString, Iterable[Browser]], optional): Browser(s) or Browser object(s).
    os (ListOrString, optional): Operating system(s) to generate headers for.
    device (ListOrString, optional): Device(s) to generate the headers for.
    locale (ListOrString, optional): List of at most 10 languages for the Accept-Language header. Default is 'en-US'.
    http_version (Literal[1, 2], optional): Http version to be used to generate headers. Defaults to 2.
    strict (bool, optional): Throws an error if it cannot generate headers based on the input. Defaults to False.
```

</details>

<details>
<summary>Parameters for HeaderGenerator.generate</summary>

```
Generates headers using the default options and their possible overrides.

Parameters:
    browser (Optional[Iterable[Union[str, Browser]]], optional): Browser(s) to generate the headers for.
    os (Optional[ListOrString], optional): Operating system(s) to generate the headers for.
    device (Optional[ListOrString], optional): Device(s) to generate the headers for.
    locale (Optional[ListOrString], optional): Language(s) to include in the Accept-Language header.
    http_version (Optional[Literal[1, 2]], optional): HTTP version to be used to generate headers.
    user_agent (Optional[ListOrString], optional): User-Agent(s) to use.
    request_dependent_headers (Optional[Dict[str, str]], optional): Known values of request-dependent headers.
    strict (Optional[bool], optional): If true, throws an error if it cannot generate headers based on the input.
```

</details>

### Constraining headers

#### Single constraint

Set constraints for browsers by passing the optional strings below:

```py
headers = HeaderGenerator(
    browser='chrome',
    os='windows',
    device='desktop',
    locale='en-US',
    http_version=2
)
```

#### Multiple constraints

Set multiple constraints to select from. Options are selected based on their actual frequency in the wild:

```py
headers = HeaderGenerator(
    browser=('chrome', 'firefox', 'safari', 'edge'),
    os=('windows', 'macos', 'linux', 'android', 'ios'),
    device=('desktop', 'mobile'),
    locale=('en-US', 'en', 'de'),
    http_version=2
)
```

#### Browser specifications

Set specificiations for browsers, including version ranges and HTTP version:

```py
from browserforge.headers import Browser

browsers = [
    Browser(name='chrome', min_version=140, max_version=145),
    Browser(name='firefox', min_version=144),
    Browser(name='edge', max_version=140, http_version=1),
]
headers = HeaderGenerator(browser=browsers)
```

Note that all constraints passed into the `HeaderGenerator` constructor can be overridden by passing them into the `generate` method.

#### Generate headers given User-Agent

Headers can be generated given an existing user agent:

```py
>>> headers.generate(user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36')
```

Select from multiple User-Agents based on their frequency in the wild:

```py
>>> headers.generate(user_agent=(
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) Gecko/20100101 Firefox/144.0',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36'
))
```

<hr width=50>

## Generating Fingerprints

### Simple usage

Initialize FingerprintGenerator:

```py
from browserforge.fingerprints import FingerprintGenerator
fingerprints = FingerprintGenerator()
fingerprints.generate()
```

<details>
<summary>Parameters for FingerprintGenerator</summary>

```
Parameters:
    screen (Screen, optional): Screen constraints for the generated fingerprint.
    strict (bool, optional): Whether to raise an exception if the constraints are too strict. Default is False.
    mock_webrtc (bool, optional): Whether to mock WebRTC when injecting the fingerprint. Default is False.
    slim (bool, optional): Disables performance-heavy evasions when injecting the fingerprint. Default is False.
    **header_kwargs: Header generation options for HeaderGenerator
```

</details>

<details>
<summary>Parameters for FingerprintGenerator.generate</summary>

```
Generates a fingerprint and a matching set of ordered headers using a combination of the default options specified in the constructor and their possible overrides provided here.

Parameters:
    screen (Screen, optional): Screen constraints for the generated fingerprint.
    strict (bool, optional): Whether to raise an exception if the constraints are too strict.
    mock_webrtc (bool, optional): Whether to mock WebRTC when injecting the fingerprint. Default is False.
    slim (bool, optional): Disables performance-heavy evasions when injecting the fingerprint. Default is False.
    **header_kwargs: Additional header generation options for HeaderGenerator.generate
```

</details>

<details>
<summary>Example response</summary>

```
Fingerprint(screen=ScreenFingerprint(availHeight=784,
                                     availWidth=1440,
                                     availTop=25,
                                     availLeft=0,
                                     colorDepth=30,
                                     height=900,
                                     pixelDepth=30,
                                     width=1440,
                                     devicePixelRatio=2,
                                     pageXOffset=0,
                                     pageYOffset=0,
                                     innerHeight=0,
                                     outerHeight=718,
                                     outerWidth=1440,
                                     innerWidth=0,
                                     screenX=0,
                                     clientWidth=0,
                                     clientHeight=19,
                                     hasHDR=True),
            navigator=NavigatorFingerprint(userAgent='Mozilla/5.0 (Macintosh; '
                                                     'Intel Mac OS X 10_15_7) '
                                                     'AppleWebKit/537.36 '
                                                     '(KHTML, like Gecko) '
                                                     'Chrome/121.0.0.0 '
                                                     'Safari/537.36',
                                           userAgentData={'architecture': 'arm',
                                                          'bitness': '64',
                                                          'brands': [{'brand': 'Not '
                                                                               'A(Brand',
                                                                      'version': '99'},
                                                                     {'brand': 'Google '
                                                                               'Chrome',
                                                                      'version': '121'},
                                                                     {'brand': 'Chromium',
                                                                      'version': '121'}],
                                                          'fullVersionList': [{'brand': 'Not '
                                                                                        'A(Brand',
                                                                               'version': '99.0.0.0'},
                                                                              {'brand': 'Google '
                                                                                        'Chrome',
                                                                               'version': '121.0.6167.160'},
                                                                              {'brand': 'Chromium',
                                                                               'version': '121.0.6167.160'}],
                                                          'mobile': False,
                                                          'model': '',
                                                          'platform': 'macOS',
                                                          'platformVersion': '13.6.1',
                                                          'uaFullVersion': '121.0.6167.160'},
                                           doNotTrack=None,
                                           appCodeName='Mozilla',
                                           appName='Netscape',
                                           appVersion='5.0 (Macintosh; Intel '
                                                      'Mac OS X 10_15_7) '
                                                      'AppleWebKit/537.36 '
                                                      '(KHTML, like Gecko) '
                                                      'Chrome/121.0.0.0 '
                                                      'Safari/537.36',
                                           oscpu=None,
                                           webdriver=False,
                                           language='en-US',
                                           languages=['en-US'],
                                           platform='MacIntel',
                                           deviceMemory=8,
                                           hardwareConcurrency=10,
                                           product='Gecko',
                                           productSub='20030107',
                                           vendor='Google Inc.',
                                           vendorSub=None,
                                           maxTouchPoints=0,
                                           extraProperties={'globalPrivacyControl': None,
                                                            'installedApps': [],
                                                            'isBluetoothSupported': False,
                                                            'pdfViewerEnabled': True,
                                                            'vendorFlavors': ['chrome']}),
            headers={'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
                     'Accept-Encoding': 'gzip, deflate, br',
                     'Accept-Language': 'en-US;q=1.0',
                     'Sec-Fetch-Dest': 'navigate',
                     'Sec-Fetch-Mode': 'same-site',
                     'Sec-Fetch-Site': '?1',
                     'Sec-Fetch-User': 'document',
                     'Upgrade-Insecure-Requests': '1',
                     'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X '
                                   '10_15_7) AppleWebKit/537.36 (KHTML, like '
                                   'Gecko) Chrome/121.0.0.0 Safari/537.36',
                     'sec-ch-ua': '"Not A(Brand";v="99", "Google '
                                  'Chrome";v="121", "Chromium";v="121"',
                     'sec-ch-ua-mobile': '?0',
                     'sec-ch-ua-platform': '"macOS"'},
            videoCodecs={'h264': 'probably', 'ogg': '', 'webm': 'probably'},
            audioCodecs={'aac': 'probably',
                         'm4a': 'maybe',
                         'mp3': 'probably',
                         'ogg': 'probably',
                         'wav': 'probably'},
            pluginsData={'mimeTypes': ['Portable Document '
                                       'Format~~application/pdf~~pdf',
                                       'Portable Document '
                                       'Format~~text/pdf~~pdf'],
                         'plugins': [{'description': 'Portable Document Format',
                                      'filename': 'internal-pdf-viewer',
                                      'mimeTypes': [{'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'application/pdf'},
                                                    {'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'text/pdf'}],
                                      'name': 'PDF Viewer'},
                                     {'description': 'Portable Document Format',
                                      'filename': 'internal-pdf-viewer',
                                      'mimeTypes': [{'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Chrome '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'application/pdf'},
                                                    {'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Chrome '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'text/pdf'}],
                                      'name': 'Chrome PDF Viewer'},
                                     {'description': 'Portable Document Format',
                                      'filename': 'internal-pdf-viewer',
                                      'mimeTypes': [{'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Chromium '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'application/pdf'},
                                                    {'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Chromium '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'text/pdf'}],
                                      'name': 'Chromium PDF Viewer'},
                                     {'description': 'Portable Document Format',
                                      'filename': 'internal-pdf-viewer',
                                      'mimeTypes': [{'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Microsoft '
                                                                      'Edge '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'application/pdf'},
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'Microsoft '
                                                                      'Edge '
                                                                      'PDF '
                                                                      'Viewer',
                                                     'suffixes': 'pdf',
                                                     'type': 'text/pdf'}],
                                      'name': 'Microsoft Edge PDF Viewer'},
                                     {'description': 'Portable Document Format',
                                      'filename': 'internal-pdf-viewer',
                                      'mimeTypes': [{'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'WebKit '
                                                                      'built-in '
                                                                      'PDF',
                                                     'suffixes': 'pdf',
                                                     'type': 'application/pdf'},
                                                    {'description': 'Portable '
                                                                    'Document '
                                                                    'Format',
                                                     'enabledPlugin': 'WebKit '
                                                                      'built-in '
                                                                      'PDF',
                                                     'suffixes': 'pdf',
                                                     'type': 'text/pdf'}],
                                      'name': 'WebKit built-in PDF'}]},
            battery={'charging': False,
                     'chargingTime': None,
                     'dischargingTime': 29940,
                     'level': 0.98},
            videoCard=VideoCard(renderer='ANGLE (Apple, ANGLE Metal Renderer: '
                                         'Apple M2 Pro, Unspecified Version)',
                                vendor='Google Inc. (Apple)'),
            multimediaDevices={'micros': [{'deviceId': '',
                                           'groupId': '',
                                           'kind': 'audioinput',
                                           'label': ''}],
                               'speakers': [{'deviceId': '',
                                             'groupId': '',
                                             'kind': 'audiooutput',
                                             'label': ''}],
                               'webcams': [{'deviceId': '',
                                            'groupId': '',
                                            'kind': 'videoinput',
                                            'label': ''}]},
            fonts=['Arial Unicode MS', 'Gill Sans', 'Helvetica Neue', 'Menlo']
            mockWebRTC: False,
            slim: False)
```

</details>

### Constraining fingerprints

#### Screen width/height

Constrain the minimum/maximum screen width and height:

```py
from browserforge.fingerprints import Screen

screen = Screen(
    min_width=100,
    max_width=1280,
    min_height=400,
    max_height=720,
)

fingerprints = FingerprintGenerator(screen=screen)
```

Note: Not all bounds need to be defined.

#### Browser specifications

`FingerprintGenerator` and `FingerprintGenerator.generate` inherit the same parameters from `HeaderGenerator`.

Because of this, user agents, browser specifications, device types, and operating system constrains can also be passed into `FingerprintGenerator.generate`.

Here is a usage example:

```py
fingerprint.generate(browser='chrome', os='windows')
```

<hr width=50>

## Injecting Fingerprints

> [!WARNING]
> Fingerprint injection in BrowserForge is deprecated. See [Camoufox](https://github.com/daijro/camoufox).

BrowserForge is fully compatible with your existing Playwright and Pyppeteer code. You only have to change your context/page initialization.

### Playwright

#### Async API:

```py
# Import the AsyncNewContext injector
from browserforge.injectors.playwright import AsyncNewContext

async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        # Create a new async context with the injected fingerprint
        context = await AsyncNewContext(browser, fingerprint=fingerprint)
        page = await context.new_page()
        ...
```

Replace `await browser.new_context` with `await AsyncNewContext` in your existing Playwright code.

<details>
<summary>Parameters for AsyncNewContext</summary>

```
Injects an async_api Playwright context with a Fingerprint.

Parameters:
    browser (Browser): The browser to create the context in
    fingerprint (Optional[Fingerprint]): The fingerprint to inject. If None, one will be generated
    fingerprint_options (Optional[Dict]): Options for the Fingerprint generator if `fingerprint` is not passed
    **new_context_options: Other options for the new context
```

</details>

#### Sync API:

```py
# Import the NewContext injector
from browserforge.injectors.playwright import NewContext

def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        # Create a new context with the injected fingerprint
        context = NewContext(browser, fingerprint=fingerprint)
        page = context.new_page()
        ...
```

Replace `browser.new_context` with `NewContext` in your existing Playwright code.

<details>
<summary>Parameters for NewContext</summary>

```
Injects a sync_api Playwright context with a Fingerprint.

Parameters:
    browser (Browser): The browser to create the context in
    fingerprint (Optional[Fingerprint]): The fingerprint to inject. If None, one will be generated
    fingerprint_options (Optional[Dict]): Options for the Fingerprint generator if `fingerprint` is not passed
    **new_context_options: Other options for the new context
```

</details>

#### Undetected-Playwright

[Undetected-Playwright](https://github.com/kaliiiiiiiiii/undetected-playwright-python) is also supported in the `browserforge.injectors.undetected_playwright` package. The usage is the same as the Playwright injector.

### Pyppeteer

```py
# Import the NewPage injector
from browserforge.injectors.pyppeteer import NewPage
from pyppeteer import launch

async def test():
    browser = await launch()
    # Create a new page with the injected fingerprint
    page = await NewPage(browser, fingerprint=fingerprint)
    ...
```

Replace `browser.newPage` with `NewPage` in your existing Pyppeteer code.

<details>
<summary>Parameters for NewPage</summary>

```
Injects a Pyppeteer browser object with a Fingerprint.

Parameters:
    browser (Browser): The browser to create the context in
    fingerprint (Optional[Fingerprint]): The fingerprint to inject. If None, one will be generated
    fingerprint_options (Optional[Dict]): Options for the Fingerprint generator if `fingerprint` is not passed
```

</details>

<hr width=50>

## Uninstall

```
pip uninstall browserforge
```

---
