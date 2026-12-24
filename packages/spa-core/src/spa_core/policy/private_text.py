"""Is the user's own data in what a call would send? (ADR-0041)

Two plain checks: an About you value or saved fact written into the call, and text that is only
what the user themselves wrote in the chat. Neither catches a paraphrase; ADR-0041 says so.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

MIN_VALUE = 3  # a three-letter name counts; "he" would match too much ordinary text


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def mentions(text: str, values: tuple[str, ...]) -> bool:
    """Whether ``text`` contains one of ``values`` as whole words, ignoring case and spacing."""
    flat = _flat(text)
    return any(
        re.search(rf"(?<!\w){re.escape(v)}(?!\w)", flat)
        for v in map(_flat, values)
        if len(v) >= MIN_VALUE
    )


@lru_cache(maxsize=16)  # the chat's words are asked about once for every file of a large call
def _loose(text: str) -> str:
    """Lower case, with runs of spaces, underscores and hyphens read as one space."""
    return re.sub(r"[\s_-]+", " ", text).strip().casefold()


def names_path(path: Path, user_words: str) -> bool:
    """Whether the user gave both this new file's (or folder's) name and its folder, as whole
    words in their own messages (ADR-0027 note, 2026-12-05). A paraphrase does not count."""
    said = _loose(user_words)
    parts = (_loose(path.name), _loose(path.parent.name))
    return all(p and re.search(rf"(?<!\w){re.escape(p)}(?!\w)", said) for p in parts)


# What may not follow a folder the user named: more of its name, or more of a path. A colon,
# a quote or a new line ends the path the words were in.
_ENDS = (
    r"(?![\w-])(?![.']\w)"  # app-old, app.bak
    r"(?!\\+[^\s\\\"'<>|])"  # app\notes.txt
    r"(?!\\*[^\n:\"'\\]+\\)"  # app two\notes.txt
)


def _plain(text: str) -> str:
    return text.casefold().replace("/", "\\")


def _spaced(name: str) -> str:
    """A pattern for a name: "my report" is also "my-report" and "my_report"."""
    return r"[\s_-]+".join(map(re.escape, re.split(r"(?<=[^\s_-])[\s_-]+(?=[^\s_-])", name)))


def _said_alone(path: Path, user_words: str, *, whole: bool, into: str = "") -> bool:
    """Whether the user's words hold this path (``whole``) or else its bare name, and stop
    there: no longer path goes on from it, unless into the file ``into``, and it is not
    part of a longer name beside it. Read from the words as typed, so that punctuation in a
    path still counts."""
    name = path.name.casefold()
    pattern = re.escape(_plain(str(path))) if whole else _spaced(name)
    if into:
        pattern += rf"(?:\\+{_spaced(into.casefold())})?"
    said = _plain(user_words)
    found = [m.end() - len(name) if whole else m.start()
             for m in re.finditer(rf"(?<![\w-]){pattern}{_ENDS}", said)]  # fmt: skip
    if not found:
        return False
    try:
        beside = [other.name.casefold() for other in path.parent.iterdir()]
    except FileNotFoundError:  # nothing is beside what is not there
        beside = []
    except OSError:
        return False
    longer = [o for o in beside if len(o) > len(name) and name in o]

    def inside(at: int) -> bool:  # the words there spell the longer name of a neighbour
        return any(
            at >= m.start() and said.startswith(other, at - m.start())
            for other in longer
            for m in re.finditer(re.escape(name), other)
        )

    return not all(map(inside, found))


def gave_file(path: Path, user_words: str) -> bool:
    """Whether the user gave this file: its name and folder, or its full path (ADR-0073)."""
    named = names_path(path, user_words) and _said_alone(
        path.parent, user_words, whole=False, into=path.name
    )
    return named or _said_alone(path, user_words, whole=True)


def gave_folder(path: Path, user_words: str) -> bool:
    """Whether the user gave this folder itself, not only a longer path that passes through
    it or a neighbour with a longer name (ADR-0073)."""
    named = names_path(path, user_words) and _said_alone(path, user_words, whole=False)
    return named or _said_alone(path, user_words, whole=True)


MIN_OWN = 8  # shorter pieces of the user's text could spell out other data, call by call


def own_words(text: str | None, user_words: str) -> bool:
    """Whether ``text`` is something the user wrote in the chat themselves: whole words of
    theirs, at least ``MIN_OWN`` characters long."""
    flat = _flat(text or "")
    if len(flat) < MIN_OWN:
        return False
    return re.search(rf"(?<!\w){re.escape(flat)}(?!\w)", _flat(user_words)) is not None
