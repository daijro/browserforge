"""Font groups: a device's fonts as one OS base, the groups installed on top, and loose families.

A format-3 release does not store whole font lists. Its fingerprint network draws three nodes,

    fonts.base     the id of the OS version's own font set (None on a device without one, a phone)
    fonts.groups   the ids of the bundles installed on top, sorted
    fonts.extra    single families from the OS's alacarte pools, sorted

and carries the catalogue that says which families each id stands for (`fontGroups`, beside the
network's nodes): per OS, `bases` [{id, fonts}] and `groups` [{id, kind, fonts, requiresLocale?}].
A "bundle" is installed whole or not at all; an "alacarte" group is a pool single families are
picked from, and is never drawn as a group. `requiresLocale` names the first language a group
needs. Within one OS no family is in two places, so a list is put together in one way only.

`fonts`, the full list every release has had, is computed from the three: the base's families,
the drawn groups' and the extra ones, sorted.

The network draws the groups from the device's class and base, not its language, so a group that
needs a locale can be drawn for a device that does not speak it. Such a group is dropped from the
fingerprint (`compose`): the catalogue's rule decides, as it does in the consistency checks.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, List, Optional

from .errors import DataError

FONT_NODES = ('fonts.base', 'fonts.groups', 'fonts.extra')
KINDS = ('bundle', 'alacarte')


@dataclass(frozen=True)
class Fonts:
    """A fingerprint's fonts.

    base: the id of the OS base, or None (a release without font groups, or a phone).
    groups: the ids of the font groups installed on top of it.
    extra: families installed one by one.
    families: every family, sorted: what `nodes['fonts']` holds.
    """

    base: Optional[str] = None
    groups: List[str] = field(default_factory=list)
    extra: List[str] = field(default_factory=list)
    families: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {'base': self.base, 'groups': self.groups, 'extra': self.extra, 'families': self.families}


class FontCatalogue:
    """A release's `fontGroups`, checked: the families behind every base and group id."""

    def __init__(self, raw: Any) -> None:
        problems = lint(raw)
        if problems:
            raise DataError('font groups of the data release: ' + '; '.join(problems))
        self.raw: Dict[str, Any] = raw
        self._bases = {os: {b['id']: list(b['fonts']) for b in entry['bases']} for os, entry in raw.items()}
        self._groups = {os: {g['id']: g for g in entry['groups']} for os, entry in raw.items()}
        self._foreign: Dict[str, FrozenSet[str]] = {}

    def __deepcopy__(self, memo: Any) -> 'FontCatalogue':
        return self  # read-only, and shared by every fingerprint of a data release

    def bases(self, os: Optional[str]) -> Dict[str, List[str]]:
        """{base id: families} of an OS ({} for one the catalogue does not describe)."""
        return self._bases.get(os or '', {})

    def groups(self, os: Optional[str]) -> Dict[str, Dict[str, Any]]:
        """{group id: {id, kind, fonts, requiresLocale?}} of an OS."""
        return self._groups.get(os or '', {})

    def families(self, os: Optional[str], base: Any, groups: Any, extra: Any) -> List[str]:
        """The full list a base, groups and extra families make, sorted. Ids the OS does not have
        add nothing (the consistency rules report them)."""
        out = set(self.bases(os).get(base, ())) if isinstance(base, str) else set()
        known = self.groups(os)
        for group in _strings(groups):
            out.update(known.get(group, {}).get('fonts', ()))
        out.update(_strings(extra))
        return sorted(out)

    def applies(self, os: Optional[str], group: str, language: Any) -> bool:
        """Whether a device with this first language can have the group (requiresLocale)."""
        required = self.groups(os).get(group, {}).get('requiresLocale')
        if not required:
            return True
        return isinstance(language, str) and language.lower().startswith(required.lower())

    def foreign(self, os: Optional[str]) -> FrozenSet[str]:
        """Families that come with another OS and that this OS has in no base or group."""
        os = os or ''
        if os not in self._foreign:
            own = {f for fonts in self.bases(os).values() for f in fonts}
            own.update(f for group in self.groups(os).values() for f in group['fonts'])
            others = {
                f
                for name, bases in self._bases.items()
                if name != os
                for fonts in bases.values()
                for f in fonts
            }
            self._foreign[os] = frozenset(others - own)
        return self._foreign[os]


def _strings(value: Any) -> Iterable[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _fonts(where: str, entry: Dict[str, Any], problems: List[str]) -> List[str]:
    fonts = entry.get('fonts')
    if not isinstance(fonts, list) or not fonts or any(not isinstance(f, str) or not f for f in fonts):
        problems.append(f'{where}: fonts must be a non-empty list of family names')
        return []
    if len(set(fonts)) != len(fonts):
        problems.append(f'{where}: lists a family more than once')
    return fonts


def lint(raw: Any) -> List[str]:
    """Every rule a catalogue breaks; [] when it is sound. fp-process holds the same rules."""
    if not isinstance(raw, dict):
        return ['must be an object of operating systems']
    problems: List[str] = []
    for os, entry in raw.items():
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get('bases'), list)
            or not isinstance(entry.get('groups'), list)
        ):
            problems.append(f'{os}: must hold bases and groups')
            continue
        ids: List[str] = []
        in_base: Dict[str, str] = {}
        for base in entry['bases']:
            if not isinstance(base, dict) or not isinstance(base.get('id'), str) or not base['id']:
                problems.append(f'{os}: a base without an id')
                continue
            ids.append(base['id'])
            for family in _fonts(f'{os} base {base["id"]}', base, problems):
                in_base.setdefault(family, base['id'])
        in_group: Dict[str, str] = {}
        for group in entry['groups']:
            if not isinstance(group, dict) or not isinstance(group.get('id'), str) or not group['id']:
                problems.append(f'{os}: a group without an id')
                continue
            where = f'{os} group {group["id"]}'
            ids.append(group['id'])
            if group.get('kind') not in KINDS:
                problems.append(f'{where}: kind must be one of {", ".join(KINDS)}')
            locale = group.get('requiresLocale', 'x')
            if not isinstance(locale, str) or not locale:
                problems.append(f'{where}: requiresLocale must be a language tag')
            for family in dict.fromkeys(_fonts(where, group, problems)):
                if family in in_base:
                    problems.append(f'{where}: {family} is already in base {in_base[family]}')
                if family in in_group:
                    problems.append(f'{where}: {family} is already in group {in_group[family]}')
                in_group.setdefault(family, group['id'])
        for repeated in sorted({i for i in ids if ids.count(i) > 1}):
            problems.append(f'{os}: the id {repeated} is used more than once')
    return problems


def compose(nodes: Dict[str, Any], catalogue: Optional[FontCatalogue]) -> Dict[str, Any]:
    """Sets nodes['fonts'] from fonts.base, fonts.groups and fonts.extra (in place); returns nodes.

    Nothing changes without a catalogue or without the three nodes (an older release). A device
    with no base (a phone) keeps the list the release recorded for it, when it has one. A group
    that needs another locale than the device's first language is dropped, with its families.
    """
    if catalogue is None or 'fonts.base' not in nodes:
        return nodes
    base = nodes.get('fonts.base')
    if base is None:
        nodes.setdefault('fonts', None)
        return nodes
    os, groups = nodes.get('client.os'), nodes.get('fonts.groups')
    language = first_language(nodes)
    kept = [g for g in _strings(groups) if catalogue.applies(os, g, language)]
    dropped = isinstance(groups, list) and len(kept) != len(groups)
    if dropped:
        nodes['fonts.groups'] = kept
    nodes['fonts'] = families = catalogue.families(os, base, kept, nodes.get('fonts.extra'))
    base_fonts = nodes.get('baseFonts')
    if dropped and isinstance(base_fonts, dict):
        # A dropped group's families no longer measure like anything: they are not installed.
        have = set(families)
        nodes['baseFonts'] = {
            generic: [f for f in matches if f in have] if isinstance(matches, list) else matches
            for generic, matches in base_fonts.items()
        }
    return nodes


def first_language(nodes: Dict[str, Any]) -> Optional[str]:
    """navigator.language, or the first of navigator.languages."""
    language = nodes.get('navigator.language')
    if isinstance(language, str):
        return language
    languages = nodes.get('navigator.languages')
    if isinstance(languages, list) and languages and isinstance(languages[0], str):
        return languages[0]
    return None


def of(nodes: Dict[str, Any]) -> Fonts:
    """The Fonts of a fingerprint's nodes."""
    base = nodes.get('fonts.base')
    return Fonts(
        base=base if isinstance(base, str) else None,
        groups=list(_strings(nodes.get('fonts.groups'))),
        extra=list(_strings(nodes.get('fonts.extra'))),
        families=list(_strings(nodes.get('fonts'))),
    )
