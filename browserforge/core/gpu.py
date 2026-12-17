"""What kind of GPU a videoCard node names: a real one, a software renderer, or a virtual one."""

import re
from typing import Any, Optional

# Renderers that draw on the CPU: what a browser uses on a machine without a usable GPU.
# Windows' WARP (Microsoft Basic Render Driver), Chromium's SwiftShader, Mesa's llvmpipe/softpipe.
SOFTWARE = re.compile(r'Basic Render Driver|SwiftShader|llvmpipe|softpipe', re.I)
# A hypervisor's GPU: only honest inside that exact virtual machine.
VIRTUAL = re.compile(r'VMware|VirtualBox|Parallels|Hyper-V|QEMU|virgl|Virtio|Citrix', re.I)
# Where browsers render in software at all; Apple and Android devices always have a GPU.
SOFTWARE_OSES = frozenset({'windows', 'linux', 'chromeos'})
KINDS = ('hardware', 'software', 'any')


def kind(card: Any) -> Optional[str]:
    """'hardware', 'software' or 'virtual' for a videoCard value; None when it names no GPU."""
    if not isinstance(card, dict):
        return None
    text = f"{card.get('vendor') or ''} {card.get('renderer') or ''}"
    if VIRTUAL.search(text):
        return 'virtual'
    if SOFTWARE.search(text):
        return 'software'
    return 'hardware'


def test(wanted: str):
    """A videoCard condition for generate(gpu=...): 'hardware' also allows no GPU value at all."""
    if wanted not in KINDS:
        raise ValueError(f'gpu must be one of {KINDS}, not {wanted!r}')
    if wanted == 'software':
        return lambda card: kind(card) == 'software'
    return lambda card: kind(card) in ('hardware', None)
