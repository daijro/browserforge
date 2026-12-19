"""Checks that a fingerprint agrees with itself, the way a real browser on a real device does.

Every rule is a contradiction no stock browser shows: a user agent naming another OS than the
client hints, a Direct3D renderer under Linux, a phone-sized desktop screen, a Firefox reporting
deviceMemory. Generated fingerprints are audited with these before every release (`python -m
browserforge audit`), and a release with any failure does not ship.
"""

import re
from typing import Any, Dict, List, Optional

from . import fonts as F
from . import gpu as G
from .useragent import parse as parse_ua

CHROMIUM = ('chrome', 'edge', 'opera')
UA_PLATFORM = {'windows': 'Windows', 'macos': 'macOS', 'linux': 'Linux', 'android': 'Android', 'chromeos': 'Chrome OS'}
VENDOR = {'chrome': 'Google Inc.', 'edge': 'Google Inc.', 'opera': 'Google Inc.', 'firefox': '', 'safari': 'Apple Computer, Inc.'}
DEVICE_MEMORY = (0.25, 0.5, 1, 2, 4, 8, 16, 32)
D3D = re.compile(r'Direct3D|D3D1[01]|D3D9')
APPLE_GPU = re.compile(r'\bApple (M\d|GPU)')
MOBILE_GPU = re.compile(r'Adreno|Mali-|PowerVR|Immortalis')
# Chromium rebuilds that name themselves in the user agent or the brands: real browsers, but not the
# Chrome, Edge or Opera the fingerprint says it is.
REBRANDED = re.compile(r'YaBrowser|Yandex|SamsungBrowser|Samsung Internet|UCBrowser|Vivaldi|Brave|Whale|Yowser|Arc/|DuckDuckGo|MiuiBrowser|HuaweiBrowser|QQBrowser|Silk/')
# Macs: every M-series chip has at least 8 cores (the A18 Pro MacBook has 6, and Safari reports 8
# or, hiding it, 4, as "Apple GPU": neither is held to it), and its notched MacBook panels (scaled modes)
# and the 24" iMac's are on no Intel Mac. An Intel Mac whose WebGL runs on the integrated GPU has
# 2 to 16 logical cores. fp-process's export holds the same rules.
APPLE_SILICON_MIN_CORES = 8
M_SERIES = re.compile(r'\bApple M\d')
APPLE_SILICON_PANELS = frozenset({
    (1024, 665), (1280, 832), (1470, 956), (1710, 1112),  # MacBook Air 13.6"
    (1280, 828), (1440, 932), (1710, 1107),  # MacBook Air 15.3"
    (1147, 745), (1352, 878), (1512, 982), (1800, 1169),  # MacBook Pro 14"
    (1312, 848), (1496, 967), (1728, 1117), (2056, 1329),  # MacBook Pro 16"
    (2240, 1260),  # iMac 24"
})
INTEL_MAC_IGP_CORES = frozenset({2, 4, 6, 8, 12, 16})
INTEL_GPU = re.compile(r'\bIntel\b')
AMD_GPU = re.compile(r'\b(AMD|ATI|Radeon)\b')
STOCK_BRANDS = {'chrome': ('Google Chrome',), 'edge': ('Microsoft Edge',), 'opera': ('Opera', 'Opera GX')}


def _platform_ok(os: Optional[str], platform: Any) -> bool:
    if not isinstance(platform, str):
        return True
    if os == 'windows':
        return platform == 'Win32'
    if os == 'macos':
        return platform == 'MacIntel'
    if os in ('linux', 'android', 'chromeos'):
        return platform.startswith('Linux') or (os == 'chromeos' and platform.startswith('CrOS'))
    if os == 'ios':
        return platform in ('iPhone', 'iPad', 'MacIntel')  # MacIntel: an iPad asking for desktop sites
    return True


def problems(fp: Any, gpu: str = 'hardware') -> List[str]:
    """Every contradiction in one fingerprint (a browserforge Fingerprint); [] when it is consistent.

    gpu: the kind of GPU asked for, as in Generator.generate: "hardware", "software" or "any".
    """
    nodes: Dict[str, Any] = fp.nodes
    out: List[str] = []
    ua, browser, os, device = fp.user_agent, fp.browser, fp.os, fp.device
    if not isinstance(ua, str) or not ua:
        return ['no user agent']
    headers = {name.lower(): value for name, value in fp.headers.items()}

    # The user agent, the client.* conclusions and the navigator agree.
    p_browser, p_major, p_os, p_device = parse_ua(ua)
    desktop_ipad = os == 'ios' and p_os == 'macos' and browser == 'safari'
    if p_browser != browser:
        out.append('user agent names another browser')
    if p_os != os and not desktop_ipad:
        out.append('user agent names another OS')
    if p_major is not None and fp.browser_version is not None and p_major != fp.browser_version:
        out.append('user agent names another version')
    if device == 'mobile' and p_device != 'mobile':
        out.append('phone with a desktop user agent')
    if device == 'desktop' and p_device == 'mobile':
        out.append('desktop with a phone user agent')
    if headers.get('user-agent') != ua:
        out.append('user-agent header differs')
    if nodes.get('userAgent') != ua:
        out.append('navigator.userAgent differs')
    if not _platform_ok(os, nodes.get('platform')):
        out.append('navigator.platform names another OS')
    vendor = nodes.get('vendor')
    if browser in VENDOR and isinstance(vendor, str) and vendor != VENDOR[browser]:
        out.append('navigator.vendor of another browser')
    if browser != 'firefox' and nodes.get('oscpu'):
        out.append('oscpu outside Firefox')
    memory = nodes.get('deviceMemory')
    if memory is not None and (browser in ('firefox', 'safari') or memory not in DEVICE_MEMORY):
        out.append('impossible deviceMemory')
    cores = nodes.get('hardwareConcurrency')
    if cores is not None and not (isinstance(cores, int) and 1 <= cores <= 256):
        out.append('impossible hardwareConcurrency')

    # Client hints exist in Chromium only, and say what the user agent says.
    ua_data = nodes.get('userAgentData')
    hints = {k: v for k, v in headers.items() if k.startswith('sec-ch-ua')}
    if browser in CHROMIUM:
        if fp.http_version == '2' and os != 'ios' and 'sec-ch-ua' not in hints:
            out.append('Chromium without client hints')
        expected = UA_PLATFORM.get(os or '')
        if os != 'ios' and not (isinstance(ua_data, dict) and ua_data.get('brands')):
            out.append('Chromium without userAgentData')
        stock = STOCK_BRANDS.get(browser or '', ())
        # The stock brand carries the browser's own version, Chromium the engine's (Opera 126 runs
        # Chromium 142); a browser always reports both as its user agent does.
        engine = re.search(r'Chrome/(\d+)', fp.user_agent or '')
        expected_brands = {b: str(fp.browser_version) for b in stock}
        expected_brands['Chromium'] = engine.group(1) if engine else str(fp.browser_version)
        sec_ch_ua = re.findall(r'"([^"]+)";v="(\d+)', hints.get('sec-ch-ua', ''))
        for source, pairs in (
            ('userAgentData', [(b.get('brand'), b.get('version')) for b in (ua_data or {}).get('brands') or []
                               if isinstance(b, dict)] if isinstance(ua_data, dict) else []),
            ('sec-ch-ua', sec_ch_ua),
        ):  # fmt: skip
            if fp.browser_version is not None and any(
                brand in expected_brands and str(version).split('.')[0] != expected_brands[brand]
                for brand, version in pairs
            ):
                out.append(f'{source} brand version differs from the user agent')
        if isinstance(ua_data, dict):
            if expected and ua_data.get('platform') not in (None, '', expected):
                out.append('userAgentData.platform names another OS')
            if 'mobile' in ua_data and ua_data['mobile'] != (device == 'mobile'):
                out.append('userAgentData.mobile contradicts the device')
        brands = [b.get('brand', '') for b in ua_data.get('brands') or [] if isinstance(b, dict)] if isinstance(ua_data, dict) else []
        if REBRANDED.search(ua) or any(REBRANDED.search(b) for b in brands):
            out.append('rebranded Chromium')
        elif brands and browser in STOCK_BRANDS and not any(b in STOCK_BRANDS[browser] for b in brands):
            out.append(f'brands without {STOCK_BRANDS[browser][0]}')
        if expected and 'sec-ch-ua-platform' in hints and hints['sec-ch-ua-platform'] != f'"{expected}"':
            out.append('sec-ch-ua-platform names another OS')
        if 'sec-ch-ua-mobile' in hints and hints['sec-ch-ua-mobile'] != ('?1' if device == 'mobile' else '?0'):
            out.append('sec-ch-ua-mobile contradicts the device')
    else:
        if hints:
            out.append('client hints outside Chromium')
        if isinstance(ua_data, dict) and ua_data.get('brands'):
            out.append('userAgentData outside Chromium')

    # Languages.
    languages, language = nodes.get('navigator.languages'), nodes.get('navigator.language')
    if isinstance(languages, list) and languages and language and languages[0] != language:
        out.append('navigator.language is not the first of navigator.languages')
    accept = headers.get('accept-language')
    if isinstance(language, str) and accept:
        if accept.split(',')[0].split(';')[0].strip().split('-')[0].lower() != language.split('-')[0].lower():
            out.append('accept-language leads with another language')

    # Screen and window.
    screen = nodes.get('screen') if isinstance(nodes.get('screen'), dict) else {}
    width, height = screen.get('width') or 0, screen.get('height') or 0
    if screen:
        if (screen.get('availWidth') or 0) > width or (screen.get('availHeight') or 0) > height:
            out.append('available screen larger than the screen')
        if device == 'desktop' and 0 < width < 600:
            out.append('desktop with a phone-sized screen')
        if device == 'mobile' and width > 1100:
            out.append('phone with a desktop-sized screen')
        if device == 'desktop' and not (screen.get('outerWidth') and screen.get('outerHeight')):
            out.append('desktop window with no outer size')
        elif device == 'desktop':
            # A maximised Windows window reaches past the screen by its invisible 8px borders.
            if screen['outerWidth'] > width + 16 or screen['outerHeight'] > height + 16:
                out.append('desktop window larger than its screen')
            if screen['outerWidth'] < 300 or screen['outerHeight'] < 200:
                out.append('desktop window too small to browse in')
        if (screen.get('innerWidth') or 0) <= 0 or (screen.get('innerHeight') or 0) <= 0:
            out.append('window with no page area')
        if (screen.get('devicePixelRatio') or 1) <= 0:
            out.append('impossible devicePixelRatio')
    if device in ('mobile', 'tablet') and nodes.get('maxTouchPoints') == 0:
        out.append(f'{device} without touch')

    # The GPU belongs to the OS and the browser.
    card = nodes.get('videoCard') if isinstance(nodes.get('videoCard'), dict) else {}
    renderer = f"{card.get('vendor') or ''} {card.get('renderer') or ''}"
    if D3D.search(renderer) and os != 'windows':
        out.append('Direct3D renderer outside Windows')
    if APPLE_GPU.search(renderer) and os not in ('macos', 'ios'):
        out.append('Apple GPU outside Apple systems')
    if 'Mesa' in renderer and os in ('windows', 'macos', 'ios'):
        out.append(f'Mesa renderer on {os}')
    # WebGL reads out the GPU the fingerprint names: limits, extensions and precision are its own.
    if card.get('renderer'):
        for name in ('webgl', 'webgl2'):
            readout = nodes.get(name)
            if isinstance(readout, dict) and readout.get('renderer') not in (None, card['renderer']):
                out.append(f'{name} readout of another GPU')
        if 'webgl' in nodes and not isinstance(nodes.get('webgl'), dict):
            out.append('GPU without its WebGL readout')
    gpu_kind = G.kind(card or None)
    if gpu_kind == 'virtual':
        out.append('virtual machine GPU')
    elif gpu == 'hardware' and gpu_kind == 'software':
        out.append('software renderer where a GPU was asked for')
    elif gpu == 'software' and gpu_kind != 'software':
        out.append('GPU where a software renderer was asked for')
    if gpu_kind == 'software' and os not in G.SOFTWARE_OSES:
        out.append(f'software renderer on {os}')
    if MOBILE_GPU.search(renderer) and device == 'desktop' and os in ('windows', 'macos'):
        out.append('phone GPU on a desktop')
    if os == 'macos' and card.get('renderer'):
        cores = nodes.get('hardwareConcurrency')
        size = (screen.get('width'), screen.get('height')) if isinstance(screen, dict) else None
        if APPLE_GPU.search(renderer):
            if M_SERIES.search(renderer) and isinstance(cores, int) and cores < APPLE_SILICON_MIN_CORES:
                out.append('Apple M-series Mac with fewer than 8 cores')
        elif INTEL_GPU.search(renderer) or AMD_GPU.search(renderer):
            if size in APPLE_SILICON_PANELS:
                out.append('Intel Mac with an Apple Silicon panel')
            if INTEL_GPU.search(renderer) and isinstance(cores, int) and cores not in INTEL_MAC_IGP_CORES:
                out.append('Intel Mac with a core count no Intel Mac reports')
    if browser == 'safari' and card.get('renderer') and 'Apple' not in renderer:
        out.append('Safari on a non-Apple GPU')
    if (card.get('renderer') or '').strip() == 'Brave':
        out.append("Brave's masked renderer")

    fonts = nodes.get('fonts')
    if fonts is not None and not fonts:
        out.append('no fonts')
    out.extend(font_problems(fp))
    return out


def font_problems(fp: Any) -> List[str]:
    """The contradictions in a fingerprint's fonts, for a data release that draws them as an OS
    base, font groups and extra families (format 3); [] for an older release, which has only a list.

    fonts.ts holds the same rules, with the same wording.
    """
    nodes: Dict[str, Any] = fp.nodes
    catalogue = getattr(fp, '_font_groups', None)
    if catalogue is None or 'fonts.base' not in nodes:
        return []
    out: List[str] = []
    os, base = fp.os, nodes.get('fonts.base')
    groups = nodes.get('fonts.groups') if isinstance(nodes.get('fonts.groups'), list) else []
    extra = nodes.get('fonts.extra') if isinstance(nodes.get('fonts.extra'), list) else []
    fonts = nodes.get('fonts') if isinstance(nodes.get('fonts'), list) else None
    known = catalogue.groups(os)

    # 1. The base is one of the OS's own.
    if base is not None and base not in catalogue.bases(os):
        out.append('font base of another OS')
    if base is None and (groups or extra):
        out.append('font groups without a base')
    # 2. Every group is a bundle of that OS.
    if any(not isinstance(g, str) or known.get(g, {}).get('kind') != 'bundle' for g in groups):
        out.append("font group outside the OS's catalogue")
    if base is not None:
        # 3. The list is the base, the groups and the extra families, exactly: nothing more, nothing
        # less, and a bundle is there whole or not at all.
        have = {f for f in fonts or () if isinstance(f, str)}
        if fonts is None or len(have) != len(fonts) or have != set(catalogue.families(os, base, groups, extra)):
            out.append('fonts differ from their base, groups and extra')
        for group in known.values():
            if group['kind'] == 'bundle' and 0 < sum(f in have for f in group['fonts']) < len(group['fonts']):
                out.append('partial font bundle')
                break
        # 4. No family that only another OS ships.
        foreign = catalogue.foreign(os)
        if any(f in foreign for f in have):
            out.append('font of another OS')
    # 5. Extra families come from the OS's alacarte pools, once each, and repeat nothing.
    loose = {f for group in known.values() if group['kind'] == 'alacarte' for f in group['fonts']}
    if len({f for f in extra if isinstance(f, str)}) != len(extra) or any(f not in loose for f in extra if isinstance(f, str)):
        out.append("extra font outside the OS's alacarte groups")
    # 6. A group for one locale is on a device that speaks it.
    language = F.first_language(nodes)
    if any(isinstance(g, str) and not catalogue.applies(os, g, language) for g in groups):
        out.append('font group for another locale')
    # 7. Nothing is installed onto a phone's fonts.
    if fp.device in ('mobile', 'tablet') and (base is not None or groups or extra):
        out.append(f'font groups on a {fp.device}')
    # 8. A family that measures like a generic one (baseFonts) is installed.
    base_fonts = nodes.get('baseFonts')
    if fonts is not None and isinstance(base_fonts, dict):
        have = {f for f in fonts if isinstance(f, str)}
        if any(
            not isinstance(f, str) or f not in have
            for families in base_fonts.values()
            if isinstance(families, list)
            for f in families
        ):
            out.append('baseFonts family missing from fonts')
    return out


def audit(generator: Any, count: int, gpu: str = 'hardware') -> Dict[str, Any]:
    """Generates `count` fingerprints, half unconstrained and half cycling through every browser, OS
    and device class the data has, and checks each. Returns counts and a few examples per problem.

    gpu: the kind generated and checked for, as in Generator.generate.
    """
    classes = []
    for browser in generator.values('client.browser'):
        for os in generator.values('client.os'):
            for device in generator.values('client.device'):
                spec = {'browser': browser, 'os': os, 'device': device}
                if browser and os and device and generator.probability(**spec, gpu=gpu) > 0:
                    classes.append(spec)
    failures: Dict[str, List[str]] = {}
    failed = 0
    for i in range(count):
        spec = classes[(i // 2) % len(classes)] if classes and i % 2 else {}
        fp = generator.generate(**spec, gpu=gpu)
        found = problems(fp, gpu)
        for key in ('browser', 'os', 'device'):
            if key in spec and getattr(fp, key) != spec[key]:
                found.append(f'{key} constraint ignored')
        if found:
            failed += 1
        for problem in found:
            examples = failures.setdefault(problem, [])
            examples.append(f'{fp.browser}/{fp.os}/{fp.device}: {fp.user_agent}')
    return {
        'count': count,
        'gpu': gpu,
        'classes': len(classes),
        'failed': failed,
        'problems': {name: {'count': len(ex), 'examples': ex[:3]} for name, ex in
                     sorted(failures.items(), key=lambda kv: -len(kv[1]))},  # fmt: skip
    }
