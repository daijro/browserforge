"""Browser, major version, OS and device class from a user agent.

Only for releases older than format 2, whose fingerprint network lacks the client.* nodes:
fp-process concludes these per device (with client hints) and a format-2 release carries them.
The rules are fp-process's (fpproc/infer/ua.py), so both agree on every user agent.
"""

import re
from typing import Optional, Tuple

_FIREFOX = re.compile(r'Firefox/(\d+)\.(\d+)')
_EDGE = re.compile(r'Edg(?:e|A|iOS)?/(\d+)\.(\d+)\.(\d+)\.(\d+)')
_OPERA = re.compile(r'OPR/(\d+)')
_CHROME = re.compile(r'(?:Headless)?Chrome/(\d+)\.(\d+)\.(\d+)\.(\d+)')
_SAFARI = re.compile(r'Version/(\d+)(?:\.(\d+))?(?:\.\d+)? (?:Mobile/\S+ )?Safari/')
_IOS = re.compile(r'(?:iPhone|iPad|iPod).* OS (\d+)(?:_(\d+))?')
_IOS_DEVICE = re.compile(r'iPhone|iPad|iPod')


def parse(ua: str) -> Tuple[Optional[str], Optional[int], Optional[str], str]:
    """(browser, major version, os, device)."""
    browser: Optional[str] = None
    major: Optional[int] = None
    ios = _IOS.search(ua)
    if ios and not (_FIREFOX.search(ua) or _CHROME.search(ua)):
        browser = 'safari'
        m = _SAFARI.search(ua)
        major = int(m.group(1)) if m else int(ios.group(1))
    else:
        for name, pattern in (('firefox', _FIREFOX), ('edge', _EDGE), ('opera', _OPERA), ('chrome', _CHROME)):
            m = pattern.search(ua)
            if m:
                browser, major = name, int(m.group(1))
                break
        else:
            m = _SAFARI.search(ua)
            if m and 'Chrome' not in ua:
                browser, major = 'safari', int(m.group(1))

    if 'Android' in ua:
        os: Optional[str] = 'android'
    elif _IOS_DEVICE.search(ua):
        os = 'ios'
    elif 'Windows' in ua:
        os = 'windows'
    elif 'Macintosh' in ua or 'Mac OS X' in ua:
        os = 'macos'
    elif 'CrOS' in ua:
        os = 'chromeos'
    elif 'Linux' in ua or 'X11' in ua:
        os = 'linux'
    else:
        os = None
    device = 'mobile' if os in ('android', 'ios') or 'Mobile' in ua else 'desktop'
    return browser, major, os, device
