"""Download functions of BrowserForge before 1.2.4, kept so old imports still work.

The data has been a package dependency since 1.2.4 (bundled in the package
since 2.0): nothing is downloaded at runtime.
"""

import warnings


def _deprecated(name: str) -> None:
    warnings.warn(
        f'browserforge.download.{name} is deprecated and does nothing: the data is '
        'bundled with the package.',
        DeprecationWarning,
        stacklevel=3,
    )


def Download(headers=False, fingerprints=False) -> None:
    """**DEPRECATED**"""
    _deprecated('Download')


def DownloadIfNotExists(**flags: bool) -> None:
    """**DEPRECATED**"""


def IsDownloaded(**flags: bool) -> bool:
    """**DEPRECATED**: always True."""
    return True


def Remove() -> None:
    """**DEPRECATED**"""
    _deprecated('Remove')
