"""Node values: the data's string encoding, equality, paths into values, and conditions.

A release stores every value as a string: strings as they are, None as *MISSING_VALUE*, anything
else as JSON behind *STRINGIFIED*. Generated fingerprints hold the decoded values.
"""

import json
from typing import Any, Callable, Iterable, Sequence

MISSING = '*MISSING_VALUE*'
STRINGIFIED = '*STRINGIFIED*'


def _as_number(text: str) -> Any:
    # JavaScript has one number type: an integer a double cannot hold exactly is that double.
    number = int(text)
    return float(number) if abs(number) >= 2**53 else number


def decode(value: str) -> Any:
    if value == MISSING:
        return None
    if value.startswith(STRINGIFIED):
        return json.loads(value[len(STRINGIFIED) :], parse_int=_as_number)
    return value


def encode(value: Any) -> str:
    if value is None:
        return MISSING
    if isinstance(value, str):
        return value
    return STRINGIFIED + json.dumps(value, separators=(',', ':'), ensure_ascii=False)


def same(a: Any, b: Any) -> bool:
    """Deep equality with JSON's types: True is not 1, 1 is 1.0, object key order is ignored."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if a is None or b is None:
        return a is None and b is None
    return type(a) is type(b) and a == b


def get_path(value: Any, keys: Sequence[str]) -> Any:
    """`value` followed down `keys`: object keys, or list indices. None where the path ends."""
    for key in keys:
        if isinstance(value, dict):
            value = value.get(key)
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            return None
    return value


Test = Callable[[Any], bool]


def compile_condition(spec: Any) -> Test:
    """A condition as a test of a value.

    - a callable is a predicate on the value;
    - a set, frozenset or tuple lists alternatives, any of which matches;
    - anything else (a string, number, None, list or dict) must equal the value.

    A list is one value, never alternatives: ['en-US', 'en'] is a languages list.
    """
    if callable(spec):
        return lambda value: bool(spec(value))
    if isinstance(spec, (set, frozenset, tuple)):
        options = list(spec)
        return lambda value: any(same(value, option) for option in options)
    return lambda value: same(value, spec)


def all_of(tests: Iterable[Test]) -> Test:
    tests = list(tests)
    return lambda value: all(test(value) for test in tests)
