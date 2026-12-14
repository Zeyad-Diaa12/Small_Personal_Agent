"""Argument matchers used in suite expectations.

An expected argument value is either a JSON literal or a matcher object:

- ``{"$contains": "text"}``: string contains ``text``, case-insensitive, ``\\`` and ``/``
  treated as equal (so Windows and POSIX paths both match).
- ``{"$regex": "pattern"}``: ``re.search`` on the string value.
- ``{"$one_of": [a, b, ...]}``: value equals one of the options.
- ``{"$has_items": ["a", "b"]}``: the value is a list and each given text is contained
  (case-insensitive, slash-normalized) in at least one of its items.
- ``{"$present": true}``: the argument exists, with any value.
- ``{"$absent": true}``: the argument is not given.
"""

from __future__ import annotations

import re
from typing import Any

_MISSING = object()


def _normalize(text: str) -> str:
    return text.replace("\\", "/").casefold()


def _equal(expected: Any, actual: Any) -> bool:
    """JSON separates booleans from numbers, even inside arrays and objects."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, dict) and isinstance(actual, dict):
        return expected.keys() == actual.keys() and all(
            _equal(value, actual[key]) for key, value in expected.items()
        )
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            _equal(x, y) for x, y in zip(expected, actual, strict=True)
        )
    return expected == actual


def match_value(expected: Any, actual: Any) -> bool:
    if isinstance(expected, dict) and len(expected) == 1:
        ((key, operand),) = expected.items()
        if key.startswith("$"):
            return _match_operator(key, operand, actual)
    if actual is _MISSING:
        return False
    return _equal(expected, actual)


def _match_operator(op: str, operand: Any, actual: Any) -> bool:
    if op == "$present":
        return (actual is not _MISSING) == bool(operand)
    if op == "$absent":
        return (actual is _MISSING) == bool(operand)
    if actual is _MISSING:
        return False
    if op == "$contains":
        return isinstance(actual, str) and _normalize(str(operand)) in _normalize(actual)
    if op == "$regex":
        return isinstance(actual, str) and re.search(str(operand), actual) is not None
    if op == "$one_of":
        return any(_equal(option, actual) for option in operand)
    if op == "$has_items":
        if not isinstance(actual, list):
            return False
        items = [_normalize(str(x)) for x in actual]
        return all(any(_normalize(str(w)) in item for item in items) for w in operand)
    raise ValueError(f"Unknown matcher {op!r}")


def match_arguments(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Return a list of mismatch descriptions (empty when everything matches)."""
    problems = []
    for key, want in expected.items():
        got = actual.get(key, _MISSING)
        if not match_value(want, got):
            shown = "<missing>" if got is _MISSING else repr(got)
            problems.append(f"{key}: expected {want!r}, got {shown}")
    return problems
