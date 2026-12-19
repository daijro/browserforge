"""Build the test fixtures from a small fp-process release.

The devices are synthetic. Two steps, each writing a fixture the tests read:

1. tests/fixtures/format2: a format-2 release, built by fp-process itself. It keeps the original
   manifest and the files used by the tests. Run with the interpreter of an fp-process checkout,
   which uses the pinned BrowserForge 1.2.4:

       <fp-process>/.venv/bin/python scripts/make-fixture.py <fp-process> tests/fixtures/format2

2. tests/fixtures/release: the same release in format 3, with font groups. Every desktop device
   gets a font base, bundles and extra families from the small catalogue below (FONT_GROUPS); the
   fingerprint network gains fonts.base, fonts.groups, fonts.extra and baseFonts and carries the
   catalogue as `fontGroups`. Needs nothing but this repository:

       python scripts/make-fixture.py --font-groups tests/fixtures/format2 tests/fixtures/release

The output is committed; tests never run this.
"""

import gzip
import hashlib
import json
import random
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
T0 = datetime(2026, 12, 1, tzinfo=UTC)
rng = random.Random(20261215)

# (browser, os, device, weight)
PROFILES = [
    ('chrome', 'windows', 'desktop', 30),
    ('chrome', 'macos', 'desktop', 12),
    ('chrome', 'linux', 'desktop', 6),
    ('chrome', 'android', 'mobile', 8),
    ('edge', 'windows', 'desktop', 8),
    ('firefox', 'windows', 'desktop', 10),
    ('firefox', 'linux', 'desktop', 6),
    ('firefox', 'macos', 'desktop', 4),
    ('safari', 'macos', 'desktop', 7),
    ('safari', 'ios', 'mobile', 6),
    ('opera', 'windows', 'desktop', 3),
]
VERSIONS = {'chrome': [157, 158], 'edge': [158], 'firefox': [152, 153], 'safari': [18, 26], 'opera': [123]}

# os -> [(gpu vendor, gpu model, class, weight)]
GPUS = {
    'windows': [
        ('NVIDIA', 'NVIDIA GeForce RTX 3060', 'discrete-mid', 4, '0x00002504'),
        ('NVIDIA', 'NVIDIA GeForce RTX 4070', 'discrete-high', 3, '0x00002786'),
        ('Intel', 'Intel(R) UHD Graphics 620', 'integrated-low', 4, '0x00005917'),
        ('Intel', 'Intel(R) Iris(R) Xe Graphics', 'integrated-mid', 5, '0x00009A49'),
        ('AMD', 'AMD Radeon RX 6600', 'discrete-mid', 2, '0x000073FF'),
        # no GPU driver: Windows' software renderer (WARP)
        ('Microsoft', 'Microsoft Basic Render Driver', 'software', 1, '0x0000008C'),
    ],
    'linux': [
        ('Intel', 'Intel(R) UHD Graphics 620', 'integrated-low', 3, None),
        ('NVIDIA', 'NVIDIA GeForce GTX 1660', 'discrete-mid', 2, None),
        ('Mesa', 'llvmpipe (LLVM 19.1.7, 256 bits)', 'software', 1, None),  # Mesa's software renderer
    ],
    'macos': [
        ('Apple', 'Apple M1', 'integrated-mid', 4, None),
        ('Apple', 'Apple M2', 'integrated-mid', 3, None),
        ('Apple', 'Apple M3 Pro', 'integrated-high', 2, None),
    ],
    'android': [('Qualcomm', 'Adreno (TM) 740', 'mobile', 3, None), ('ARM', 'Mali-G78', 'mobile', 2, None)],
    'ios': [('Apple', 'Apple GPU', 'mobile', 1, None)],
}
CORES = {
    'software': [2, 4, 8],
    'discrete-high': [16, 20, 24],
    'discrete-mid': [8, 12, 16],
    'integrated-high': [12],
    'integrated-mid': [8, 8, 12],
    'integrated-low': [4, 8],
    'mobile': [8],
}
SCREENS = {
    'windows': [((1920, 1080, 1), 6), ((2560, 1440, 1), 3), ((1536, 864, 1.25), 3), ((1366, 768, 1), 2)],
    'linux': [((1920, 1080, 1), 4), ((2560, 1440, 1), 1)],
    'macos': [((1440, 900, 2), 3), ((1512, 982, 2), 3), ((1728, 1117, 2), 1)],
    'android': [((412, 915, 2.625), 3), ((384, 832, 2.8125), 1)],
    'ios': [((390, 844, 3), 2), ((430, 932, 3), 1)],
}
LANGUAGES = [
    (['en-US', 'en'], 14),
    (['de-DE', 'de', 'en-US', 'en'], 2),
    (['fr-FR', 'fr'], 2),
    (['en-GB', 'en'], 2),
]
FONTS = {
    "windows": ["Arial", "Calibri", "Cambria", "Consolas", "Courier New", "Segoe UI", "Tahoma", "Times New Roman",
                "Verdana", "Bahnschrift", "Candara", "Ebrima"],
    "macos": ["Arial", "Avenir", "Courier New", "Geneva", "Helvetica", "Helvetica Neue", "Menlo", "Monaco",
              "Times", "Times New Roman", "Futura", "Optima"],
    "linux": ["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono", "Liberation Sans", "Liberation Mono",
              "Noto Sans", "Ubuntu", "Ubuntu Mono"],
    "android": ["Roboto", "Noto Sans", "Droid Sans Mono"],
    "ios": ["Helvetica", "Helvetica Neue", "Menlo", "Times New Roman"],
}  # fmt: skip
OS_TOKEN = {
    'windows': 'Windows NT 10.0; Win64; x64',
    'macos': 'Macintosh; Intel Mac OS X 10_15_7',
    'linux': 'X11; Linux x86_64',
    'android': 'Linux; Android 10; K',
    'ios': 'iPhone; CPU iPhone OS 18_5 like Mac OS X',
}
PLATFORM = {"windows": "Win32", "macos": "MacIntel", "linux": "Linux x86_64", "android": "Linux armv81",
            "ios": "iPhone"}  # fmt: skip
HINT_PLATFORM = {'windows': 'Windows', 'macos': 'macOS', 'linux': 'Linux', 'android': 'Android'}
CHROMIUM = ('chrome', 'edge', 'opera')


def pick(options):
    values, weights = zip(*options, strict=True)
    return rng.choices(values, weights)[0]


def engine(browser, major):
    """The Chromium version under a browser's own: Opera 123 runs Chromium 139."""
    return major + 16 if browser == 'opera' else major


def user_agent(browser, os, major):
    token = OS_TOKEN[os]
    if browser == 'firefox':
        ff = {"windows": "Windows NT 10.0; Win64; x64", "macos": "Macintosh; Intel Mac OS X 10.15",
              "linux": "X11; Linux x86_64"}[os]  # fmt: skip
        return f'Mozilla/5.0 ({ff}; rv:{major}.0) Gecko/20100101 Firefox/{major}.0'
    if browser == 'safari':
        mobile = ' Mobile/15E148' if os == 'ios' else ''
        return f'Mozilla/5.0 ({token}) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/{major}.0{mobile} Safari/604.1'
    mobile = ' Mobile' if os == 'android' else ''
    chromium = engine(browser, major)
    base = f'Mozilla/5.0 ({token}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chromium}.0.0.0{mobile} Safari/537.36'
    if browser == 'edge':
        return f'{base} Edg/{major}.0.0.0'
    if browser == 'opera':
        return f'{base} OPR/{major}.0.0.0'
    return base


def brands(browser, major):
    name = {'chrome': 'Google Chrome', 'edge': 'Microsoft Edge', 'opera': 'Opera'}[browser]
    return [{"brand": "Chromium", "version": str(engine(browser, major))}, {"brand": name, "version": str(major)},
            {"brand": "Not.A/Brand", "version": "99"}]  # fmt: skip


def renderer(browser, os, vendor, model, device_id):
    if browser in CHROMIUM and os == 'windows':
        return (
            f'Google Inc. ({vendor})',
            f'ANGLE ({vendor}, {model} ({device_id}) Direct3D11 vs_5_0 ps_5_0, D3D11)',
        )
    if browser in CHROMIUM and os == 'macos':
        return 'Google Inc. (Apple)', f'ANGLE (Apple, ANGLE Metal Renderer: {model}, Unspecified Version)'
    if browser in CHROMIUM and os == 'linux':
        return f'Google Inc. ({vendor})', f'ANGLE ({vendor}, {model}, OpenGL 4.6)'
    if browser == 'firefox':
        return vendor, f'{model}, or similar' if os != 'linux' else model
    if os in ('ios', 'macos'):
        return 'Apple Inc.', 'Apple GPU'
    return vendor, model


def navigation(browser, os, major, ua, h2=True):
    if browser == 'firefox':
        headers = {
            'user-agent': ua,
            'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'accept-encoding': 'gzip, deflate, br, zstd',
            'upgrade-insecure-requests': '1',
            'te': 'trailers',
        }
        order = ["user-agent", "accept", "accept-language", "accept-encoding", "referer", "upgrade-insecure-requests",
                 "sec-fetch-dest", "sec-fetch-mode", "sec-fetch-site", "priority", "te"]  # fmt: skip
    elif browser == 'safari':
        headers = {
            'user-agent': ua,
            'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'accept-encoding': 'gzip, deflate, br',
        }
        order = ["sec-fetch-dest", "user-agent", "accept", "referer", "sec-fetch-site", "sec-fetch-mode",
                 "accept-language", "priority", "accept-encoding"]  # fmt: skip
    else:
        platform = HINT_PLATFORM[os]
        brand_list = brands(browser, major)
        headers = {
            'sec-ch-ua': ', '.join(f'"{b["brand"]}";v="{b["version"]}"' for b in brand_list),
            'sec-ch-ua-mobile': '?1' if os == 'android' else '?0',
            'sec-ch-ua-platform': f'"{platform}"',
            'upgrade-insecure-requests': '1',
            'user-agent': ua,
            'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,'
            '*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
            'accept-encoding': 'gzip, deflate, br, zstd',
        }
        order = ["sec-ch-ua", "sec-ch-ua-mobile", "sec-ch-ua-platform", "upgrade-insecure-requests", "user-agent",
                 "accept", "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest", "referer", "accept-encoding",
                 "accept-language", "priority"]  # fmt: skip
    return {'httpVersion': '2.0' if h2 else '1.1', 'headers': headers}, order


def device(i):
    browser, os, kind = pick([(p[:3], p[3]) for p in PROFILES])
    major = rng.choice(VERSIONS[browser])
    ua = user_agent(browser, os, major)
    vendor, model, gpu_class, _, device_id = pick([(g, g[3]) for g in GPUS[os]])
    gl_vendor, gl_renderer = renderer(browser, os, vendor, model, device_id)
    cores = rng.choice(CORES[gpu_class])
    (width, height, dpr) = pick(SCREENS[os])
    mobile = kind == 'mobile'
    taskbar = 0 if mobile else {'windows': 48, 'macos': 25, 'linux': 27}[os]
    toolbar = 0 if mobile else rng.choice([85, 133]) if browser in CHROMIUM else 79
    screen = {
        "availHeight": height - taskbar, "availWidth": width, "availTop": 25 if os == "macos" else 0,
        "availLeft": 0, "colorDepth": 30 if os == "macos" else 24, "height": height,
        "pixelDepth": 30 if os == "macos" else 24, "width": width, "devicePixelRatio": dpr,
        "pageXOffset": 0, "pageYOffset": 0, "innerHeight": height - taskbar - toolbar,
        "outerHeight": height - taskbar, "outerWidth": width, "innerWidth": width,
        "screenX": 0, "clientWidth": width - (0 if mobile or os == "macos" else 15),
        "clientHeight": height - taskbar - toolbar, "hasHDR": os == "macos" and rng.random() < 0.5,
    }  # fmt: skip
    languages = pick(LANGUAGES)
    fonts = sorted(f for f in FONTS[os] if rng.random() < 0.97)
    chromium = browser in CHROMIUM
    memory = (8 if cores >= 8 else 4) if chromium and not mobile else (8 if chromium else None)
    hz = rng.choice([60, 60, 120]) if os in ('macos', 'ios', 'android') else rng.choice([60, 60, 144])
    nav, order = navigation(browser, os, major, ua, h2=rng.random() < 0.9)
    arch = 'arm' if os in ('android', 'ios') or model.startswith('Apple M') else 'x86'
    nodes = {
        "userAgent": ua,
        "userAgentData": {
            "brands": brands(browser, major), "mobile": mobile, "platform": HINT_PLATFORM[os],
            "architecture": arch, "bitness": "64", "fullVersionList": brands(browser, major), "model": "",
            "platformVersion": {"windows": "19.0.0", "macos": "15.5.0", "linux": "6.8.0", "android": "10.0.0"}[os],
            "uaFullVersion": f"{major}.0.0.0",
        } if chromium else None,
        "appCodeName": "Mozilla",
        "appName": "Netscape",
        "appVersion": "5.0 (Windows)" if browser == "firefox" and os == "windows" else ua.split("/", 1)[1],
        "doNotTrack": "1" if browser == "firefox" and rng.random() < 0.2 else None,
        "extraProperties": {"vendorFlavors": ["chrome"] if chromium else [], "globalPrivacyControl": None,
                            "pdfViewerEnabled": not mobile, "installedApps": []},
        "maxTouchPoints": 5 if mobile else 0,
        "oscpu": {"windows": "Windows NT 10.0; Win64; x64", "linux": "Linux x86_64",
                  "macos": "Intel Mac OS X 10.15"}.get(os) if browser == "firefox" else None,
        "webdriver": False,
        "deviceMemory": memory,
        "product": "Gecko",
        "productSub": "20100101" if browser == "firefox" else "20030107",
        "hardwareConcurrency": cores,
        "vendor": "" if browser == "firefox" else ("Apple Computer, Inc." if browser == "safari" else "Google Inc."),
        "vendorSub": None,
        "platform": PLATFORM[os],
        "screen": screen,
        "pluginsData": {"plugins": [], "mimeTypes": []} if mobile else {
            "plugins": [{"name": "PDF Viewer", "description": "Portable Document Format", "filename": "internal-pdf-viewer",
                         "mimeTypes": [{"type": "application/pdf", "suffixes": "pdf",
                                        "description": "Portable Document Format", "enabledPlugin": "PDF Viewer"}]}],
            "mimeTypes": ["Portable Document Format~~application/pdf~~pdf"]},
        "audioCodecs": {"ogg": "probably", "mp3": "probably", "wav": "probably", "m4a": "maybe", "aac": "probably"},
        "videoCodecs": {"ogg": "" if browser == "safari" else "probably", "h264": "probably", "webm": "probably"},
        "battery": {"charging": True, "chargingTime": 0, "dischargingTime": None, "level": 1} if chromium else None,
        "videoCard": {"renderer": gl_renderer, "vendor": gl_vendor},
        "multimediaDevices": {"speakers": [{"deviceId": "", "kind": "audiooutput", "label": "", "groupId": ""}],
                              "micros": [], "webcams": []},
        "fonts": fonts,
        "navigator.languages": languages,
        "navigator.language": languages[0],
        "webgl": {"renderer": gl_renderer, "vendor": gl_vendor,
                  "supportedExtensions": ["ANGLE_instanced_arrays", "EXT_blend_minmax", "OES_texture_float"],
                  "parameters": {"MAX_TEXTURE_SIZE": 16384 if gpu_class.startswith("discrete") else 8192}},
        "cpu.arch": arch,
        "gpu.class": gpu_class,
        "gpu.model": model,
        "display.hz": hz,
        "network.navigation": nav,
        "network.navigationHeaderOrder": order,
    }  # fmt: skip
    return {
        'record_id': i,
        'received_at': T0 + timedelta(minutes=i),
        'device_sig': f'device{i}',
        'browser': browser,
        'browser_version': f'{major}.0' if browser in ('firefox', 'safari') else f'{major}.0.0.0',
        'os': os,
        'device': kind,
        'nodes': nodes,
    }


# Font groups (format 3) ---------------------------------------------------------------------------

# A small catalogue in the shape fp-process publishes: real family names, far fewer of them.
FONT_GROUPS = {
    'windows': {
        'bases': [{'id': 'win11', 'fonts': FONTS['windows']}],
        'groups': [
            {'id': 'office', 'kind': 'bundle', 'fonts': ['Aptos', 'Bodoni MT', 'Perpetua']},
            {'id': 'cascadia', 'kind': 'bundle', 'fonts': ['Cascadia Code', 'Cascadia Mono']},
            {'id': 'lang-de', 'kind': 'bundle', 'fonts': ['DIN 1451'], 'requiresLocale': 'de'},
            {'id': 'web', 'kind': 'alacarte', 'fonts': ['Lato', 'Montserrat', 'Open Sans', 'Roboto']},
        ],
    },
    'macos': {
        'bases': [
            {'id': 'sonoma', 'fonts': [*FONTS['macos'], 'Academy Engraved LET']},
            {'id': 'tahoe26', 'fonts': [*FONTS['macos'], 'SF Pro']},
        ],
        'groups': [
            {'id': 'apple-optional', 'kind': 'bundle', 'fonts': ['Bodoni 72', 'Skia']},
            {'id': 'web', 'kind': 'alacarte', 'fonts': ['Lato', 'Montserrat', 'Open Sans']},
        ],
    },
    'linux': {
        'bases': [
            {'id': 'ubuntu2404', 'fonts': FONTS['linux']},
            {'id': 'ubuntu2604', 'fonts': [*FONTS['linux'], 'Adwaita Sans']},
        ],
        'groups': [
            {'id': 'libreoffice', 'kind': 'bundle', 'fonts': ['Caladea', 'Carlito']},
            {'id': 'dev', 'kind': 'alacarte', 'fonts': ['Fira Code', 'Hack', 'JetBrains Mono']},
        ],
    },
    'android': {'bases': [], 'groups': []},
    'ios': {'bases': [], 'groups': []},
}
# How often a device has each base, bundle, or any family of an alacarte pool.
BASE_WEIGHTS = {'win11': 1, 'sonoma': 1, 'tahoe26': 3, 'ubuntu2404': 2, 'ubuntu2604': 3}
GROUP_ODDS = {'office': 0.5, 'cascadia': 0.7, 'lang-de': 0.8, 'apple-optional': 0.8, 'libreoffice': 0.4,
              'web': 0.3, 'dev': 0.4}  # fmt: skip
# Families whose width a generic family matches (baseFonts), where the device has them.
GENERIC_MATCHES = {
    'monospace': ['Consolas', 'Cascadia Mono', 'Menlo', 'DejaVu Sans Mono', 'Droid Sans Mono'],
    'sans-serif': ['Arial', 'Helvetica', 'Liberation Sans', 'Carlito', 'DIN 1451', 'Noto Sans'],
}
HARDWARE_CLASS = ('client.device', 'client.os', 'client.browser')
FONT_STRUCTURE = {
    'fonts': HARDWARE_CLASS,
    'fonts.base': HARDWARE_CLASS,
    'fonts.groups': (*HARDWARE_CLASS, 'fonts.base'),
    'fonts.extra': (*HARDWARE_CLASS, 'fonts.groups'),
    # `fonts` too: a phone's list is drawn whole, and what matches a generic family depends on it
    'baseFonts': (*HARDWARE_CLASS, 'fonts', 'fonts.base', 'fonts.groups'),
}
MISSING, STRINGIFIED = '*MISSING_VALUE*', '*STRINGIFIED*'


def encode(value):
    if value is None:
        return MISSING
    if isinstance(value, str):
        return value
    return STRINGIFIED + json.dumps(value, separators=(',', ':'), ensure_ascii=False)


def draw_fonts(nodes, os, kind, draw):
    """Gives one device's nodes its fonts as a base, bundles and extra families (in place)."""
    entry = FONT_GROUPS[os]
    base, groups, extra = None, [], []
    if kind == 'desktop' and entry['bases']:
        ids = [b['id'] for b in entry['bases']]
        base = draw.choices(ids, [BASE_WEIGHTS[i] for i in ids])[0]
        language = nodes['navigator.languages'][0].lower()
        for group in entry['groups']:
            wanted = group.get('requiresLocale')
            if (wanted and not language.startswith(wanted)) or draw.random() >= GROUP_ODDS[group['id']]:
                continue
            if group['kind'] == 'bundle':
                groups.append(group['id'])
            else:
                extra += draw.sample(group['fonts'], draw.choice([1, 1, 2]))
        families = set(next(b['fonts'] for b in entry['bases'] if b['id'] == base))
        for group in entry['groups']:
            if group['id'] in groups:
                families.update(group['fonts'])
        nodes['fonts'] = sorted(families | set(extra))
    nodes['fonts.base'] = base
    nodes['fonts.groups'] = sorted(groups)
    nodes['fonts.extra'] = sorted(extra)
    nodes['baseFonts'] = {
        generic: [f for f in matches if f in nodes['fonts']] for generic, matches in GENERIC_MATCHES.items()
    }


def table(rows, name, parents):
    """A BrowserForge conditional probability table, one strict level per parent."""
    if not parents:
        counts = Counter(r[name] for r in rows)
        return {v: n / len(rows) for v, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))}
    by_value = {}
    for r in rows:
        by_value.setdefault(r[parents[0]], []).append(r)
    return {'deeper': {v: table(group, name, parents[1:]) for v, group in sorted(by_value.items())}}


def digest(path):
    data = path.read_bytes()
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def font_groups(source, out):
    """The format-2 fixture in `source` as a format-3 release with font groups, written to `out`."""
    draw = random.Random(20261218)
    with gzip.open(source / 'devices.jsonl.gz', 'rt', encoding='utf-8') as f:
        devices = [json.loads(line) for line in f if line.strip()]
    rows = []
    for device in devices:
        client, nodes = device['client'], device['nodes']
        draw_fonts(nodes, client['os'], client['device'], draw)
        row = {f'client.{key}': encode(value) for key, value in client.items()}
        row.update({name: encode(nodes[name]) for name in FONT_STRUCTURE})
        if nodes['fonts.base'] is not None:
            row['fonts'] = MISSING  # computed from the base, groups and extra; only phones keep a list
        rows.append(row)

    with zipfile.ZipFile(source / 'fingerprint-network-definition.zip') as z:
        definition = json.loads(z.read('network.json'))
    built = {}
    for name, parents in FONT_STRUCTURE.items():
        counts = Counter(r[name] for r in rows)
        built[name] = {
            'name': name,
            'parentNames': list(parents),
            'possibleValues': sorted(counts, key=lambda v: (-counts[v], v)),
            'conditionalProbabilities': table(rows, name, parents),
        }
    nodes = [built.pop(n['name'], n) for n in definition['nodes']]
    definition = {'nodes': [*nodes, *built.values()], 'fontGroups': FONT_GROUPS}

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(source, out)
    info = zipfile.ZipInfo('network.json', date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(out / 'fingerprint-network-definition.zip', 'w') as z:
        z.writestr(info, json.dumps(definition, separators=(',', ':'), ensure_ascii=False))
    with (out / 'devices.jsonl.gz').open('wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as gz:
        for device in devices:
            gz.write(json.dumps(device, separators=(',', ':'), ensure_ascii=False).encode() + b'\n')

    manifest = json.loads((source / 'manifest.json').read_text())
    manifest['format'] = 3
    summary = manifest['browserforge']
    summary['fingerprint_nodes'] = [n['name'] for n in definition['nodes']]
    summary['values'].update({name: len(node['possibleValues']) for name, node in built.items()})
    summary['values']['fonts'] = len(definition['nodes'][summary['fingerprint_nodes'].index('fonts')]['possibleValues'])
    manifest['files']['browserforge/fingerprint-network-definition.zip'] = digest(out / 'fingerprint-network-definition.zip')
    manifest['files']['devices.jsonl.gz'] = digest(out / 'devices.jsonl.gz')
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    print(f'{len(devices)} devices, {sum(1 for r in rows if r["fonts.base"] != MISSING)} with font groups -> {out}')


def main():
    if sys.argv[1] == '--font-groups':
        font_groups(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
        return
    fp_process, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    sys.path.insert(0, str(fp_process / 'src'))
    from fpproc.export import release

    rows = [device(i) for i in range(1500)]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        manifest = release.build_release(rows, out, tag="2026.12.01", window=(T0 - timedelta(days=90), T0 + timedelta(days=1)),
                                         k=5, min_devices=100, previous=None)  # fmt: skip
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
        for name in (
            'fingerprint-network-definition.zip',
            'header-network-definition.zip',
            'headers-order.json',
        ):
            shutil.copy(out / 'browserforge' / name, OUT / name)
        shutil.copy(out / 'devices.jsonl.gz', OUT / 'devices.jsonl.gz')
        # The manifest as a release has it: files, public list and counts.
        (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    print(f'{manifest["devices"]} devices, {manifest["browserforge"]["user_agents"]} user agents -> {OUT}')


main()
