"""BrowserForge: realistic browser fingerprints and headers, drawn from real devices.

    from browserforge import Generator

    fp = Generator().generate(browser='firefox', os='windows')
    fp.user_agent, fp.headers, fp.nodes['screen'], fp.get('videoCard.renderer')

The data is a model trained weekly on the CamouBrowser fingerprint corpus (fp-process) and bundled
with each release. BrowserForge 1's FingerprintGenerator and HeaderGenerator remain, on the same data.
"""

from .core.dataset import Dataset
from .core.errors import (
    BrowserForgeError,
    DataError,
    InvalidConstraints,
    InvalidNode,
    RestrictiveConstraints,
)
from .core.fonts import Fonts
from .core.generator import Fingerprint, Generator, Screen
from .core.headers import accept_language
from .core.rng import Rng

__version__ = '2.0.0'

__all__ = [
    'BrowserForgeError',
    'DataError',
    'Dataset',
    'Fingerprint',
    'Fonts',
    'Generator',
    'InvalidConstraints',
    'InvalidNode',
    'RestrictiveConstraints',
    'Rng',
    'Screen',
    'accept_language',
]
