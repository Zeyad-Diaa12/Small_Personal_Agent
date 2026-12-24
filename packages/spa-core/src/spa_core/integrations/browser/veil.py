"""What the user saved in the agent profile stays unread by the model (ADR-0077).

Code types these details into a page, and the page then shows them again: in the field, in its
text, its title, its address. One ``Veil`` per browser knows them and which fields SPA filled, and
puts a name such as "(your email)" in their place before any text leaves the browser tools or a
read of that browser's window. It works on text alone and never asks the page.

A page that wants to give a detail away in another form (reversed, one letter per line) can: it
got the detail with the user's yes. This stops the ordinary ways it comes back."""

from __future__ import annotations

import re
import threading
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from spa_core.integrations.browser.reader import Element, PageView
from spa_core.shared.urls import registrable_domain
from spa_core.storage.web_profile import WebProfile, values_of
from spa_core.tools.base import ToolFailed, with_text

ALWAYS = ("email", "phone", "street")  # these point at one person: hidden before they are used
# Ordinary words: hidden only as what a field holds, so the rest of a page stays readable.
_COMMON = ("given_name", "family_name", "city", "region", "country", "company", "job_title")
MIN_CHARS = 4  # a shorter value is part of too many words to be replaced in running text
_CUT_CHARS = 8  # a value cut off at the end of a text is known by this many characters


@dataclass(frozen=True)
class _Secret:
    detail: str
    value: str = field(repr=False)
    site: str = ""  # hidden only there; "" is everywhere

    @property
    def mark(self) -> str:
        return f"(your {self.detail.replace('_', ' ') if self.detail.islower() else self.detail})"


class Veil:
    """The saved details as one browser shows them. Safe to use from any thread."""

    def __init__(self, profile: Callable[[], WebProfile]) -> None:
        self._profile = profile
        self._lock = threading.Lock()
        self._filled: dict[str, _Secret] = {}  # by the field's token; kept while SPA runs
        self._typed: dict[str, str] = {}  # what the model itself typed into such a field later

    # ---- what SPA put where ----------------------------------------------------------------
    @property
    def on(self) -> bool:
        """There is something to hide."""
        now = self._profile()
        return bool(now.details or now.answers or self._filled)

    def filling(self, token: str, detail: str, value: str, url: str) -> None:
        """SPA is about to type ``value`` into the field with this token."""
        plain = len(value) < 6 or (len(value.split()) < 2 and value.isalpha())
        site = registrable_domain(url) if plain or detail in _COMMON else ""
        with self._lock:
            self._filled[token] = _Secret(detail, value, site)
            self._typed.pop(token, None)

    def typed(self, token: str, text: str) -> None:
        """The model types its own text into a field, so that text is no secret to it."""
        with self._lock:
            if token in self._filled:
                self._typed[token] = text

    def holds(self, token: str) -> str | None:
        """The detail SPA filled into the field with this token."""
        secret = self._filled.get(token)
        return secret.detail if secret else None

    def names_in(self, *texts: str) -> bool:
        """Whether a text holds a name such as "(your email)" that stands for a detail."""
        now = self._profile()
        named = [_Secret(d, "") for d in [*values_of(now), *now.answers]]
        with self._lock:
            named += self._filled.values()
        marks = {secret.mark.casefold() for secret in named}
        return any(mark in text.casefold() for text in texts for mark in marks)

    def refuse_names(self, *texts: str) -> None:
        """The model reads "(your email)" and may type that: a field would then hold these words
        and look as if it held the detail."""
        if self.names_in(*texts):
            raise ToolFailed(
                "Error: that is only the name SPA shows in place of a saved detail. Nothing was "
                "typed. In SPA's browser, browser_fill_profile fills in the detail itself: name it "
                "in only.",
                kind="INVALID_ARGS",
            )

    # ---- hiding ----------------------------------------------------------------------------
    def hide(self, text: str, *urls: str) -> str:
        """``text`` with every detail replaced by its name, except common words. ``urls`` say
        which pages it is from; a detail that is a plain word is hidden only on the site that got
        it. Without any, nothing is known about where it comes from and all are hidden."""
        return self._cover(urls).hide(text) if text else text

    def whole(self, text: str, *urls: str) -> str:
        """``hide`` for a text that stands alone, such as a title: there also a short value is
        hidden."""
        return self._cover(urls).whole(text) if text else text

    def held(self, text: str, *urls: str) -> str:
        """``whole`` for what a field holds: there also a common word is hidden."""
        return self._cover(urls).held(text) if text else text

    def element(self, el: Element, url: str) -> Element:
        """``el`` as it may be shown. ``as_read`` gives back what the page says."""
        return self._shown(el, self._cover((url, el.frame_url) if el.frame_url else (url,)))

    def view(self, view: PageView) -> PageView:
        """``view`` as it may be shown. Its addresses stay as they are: the policy needs them,
        and whoever writes one out hides it with ``hide``."""
        if not self.on:
            return view
        elements = list({id(el): el for el in [*view.all_elements, *view.elements]}.values())
        # Most details are nowhere on the page, so each control is searched for the others only.
        said = "\n".join(text for el in elements for text in _texts(el) if text)
        covers = {
            url: self._cover((view.url, url) if url else (view.url,)).on_page(said)
            for url in {el.frame_url for el in elements}
        }
        shown = {id(el): self._shown(el, covers[el.frame_url]) for el in elements}
        return replace(
            view,
            title=self.whole(view.title, view.url),
            text=self.hide(view.text, view.url, *view.frame_urls),
            elements=[shown[id(el)] for el in view.elements],
            all_elements=[shown[id(el)] for el in view.all_elements],
            _by_n={},
        )

    def shows(self, got: dict[str, Any], *urls: str) -> bool:
        """Whether a page shows a detail now, from what ``LIVE`` read there: then no picture of
        it goes to the model."""
        tokens = got.get("tokens") or {}
        if any(str(value).strip() for token, value in tokens.items() if token in self._filled):
            return True
        cover = self._cover(urls)
        if any(cover.held(str(v)) != str(v) for v in got.get("values") or []):
            return True
        return any(cover.hide(t) != t for t in (str(got["title"]), str(got["text"]), *urls))

    def _shown(self, el: Element, cover: _Cover) -> Element:
        filled = self._filled.get(el.token) if el.token else None
        if filled and el.value.strip() and el.value != self._typed.get(el.token):
            value = filled.mark
        else:
            value = cover.held(el.value)
        # A field without a label is named by what it holds.
        named = cover.whole if value == el.value else cover.held
        shown = replace(
            el,
            value=value,
            name=named(el.name),
            near=cover.whole(el.near),
            match=cover.whole(el.match),
            submit=cover.whole(el.submit),
            error=cover.hide(el.error),
            frame=cover.hide(el.frame),
            raw=el,
        )
        return el if _texts(shown) == _texts(el) else shown

    # ---- what a tool gives back ------------------------------------------------------------
    def result(self, out: str, *urls: str) -> str:
        """A tool's result with its text hidden and everything else it carries kept."""
        text = self.hide(out, *urls)
        return out if text == out else with_text(out, text)

    def error(self, exc: Exception, *urls: str) -> None:
        """Hide what an error says. It stays the same object: its kind, and what the user can do
        about it, go on with it."""
        if not self.on:
            return
        exc.args = tuple(self.hide(a, *urls) if isinstance(a, str) else a for a in exc.args)
        if isinstance(exc, ToolFailed):
            exc.target = self.whole(exc.target, *urls)
        # What it came from says the same in other words.
        exc.__cause__ = exc.__context__ = None

    def _cover(self, urls: Iterable[str]) -> _Cover:
        """What to hide on these pages, the longest first: one may be part of another."""
        now = self._profile().details
        # An empty tab or a frame without an address belongs to a page that is not known here.
        sites = {registrable_domain(url) for url in urls} - {""}
        found = [_Secret(d, now[d]) for d in ALWAYS if d in now]
        found += [
            s for s in list(self._filled.values()) if not sites or not s.site or s.site in sites
        ]
        unique = {(s.detail, s.value): s for s in reversed(found)}
        return _Cover(sorted(unique.values(), key=lambda s: -len(s.value)))


class _Cover:
    """The details to hide in one text or on one page."""

    def __init__(self, secrets: list[_Secret], anywhere: list[_Secret] | None = None) -> None:
        self._secrets = secrets if anywhere is None else anywhere
        self._all = secrets
        self._held = {_flat(s.value): s.mark for s in reversed(secrets)}
        self._alone = {_flat(s.value): s.mark for s in reversed(secrets) if s.detail not in _COMMON}

    def on_page(self, said: str) -> _Cover:
        """The same for parts of ``said``, one per line, without looking for what is not in it."""
        there = [s for s in self._all if _pattern(s.detail, s.value).search(said)]
        return _Cover(self._all, there)

    def hide(self, text: str) -> str:
        out = text
        for i, secret in enumerate(self._secrets):  # a mark that is there stays as it is
            out = out.replace(secret.mark, f"\ufdd0{i}\ufdd1")
        for i, secret in enumerate(self._secrets):
            out = _pattern(secret.detail, secret.value).sub(f"\ufdd0{i}\ufdd1", out)
        if out == text:
            return text
        marks = [s.mark for s in self._secrets]
        return re.sub(r"\ufdd0(\d{1,3})\ufdd1", lambda m: _nth(marks, int(m.group(1))), out)

    def whole(self, text: str) -> str:
        if not text:
            return text
        return self._alone.get(_flat(text)) or self.hide(text)

    def held(self, text: str) -> str:
        return self._held.get(_flat(text)) or self.hide(text) if text else text


def _texts(el: Element) -> tuple[str, ...]:
    return (el.name, el.value, el.near, el.match, el.submit, el.error, el.frame)


# Everything a picture of the page would show, read at the moment of the picture.
LIVE = """() => {
  const values = [], tokens = {}, text = [];
  const walk = (root) => {
    text.push(root.body ? root.body.innerText : [...root.children].map(e => e.innerText || "").join("\\n"));
    for (const el of root.querySelectorAll("*")) {
      if (el.shadowRoot) walk(el.shadowRoot);
      const token = el.getAttribute("data-spa-n");
      let held = "";
      if (el.tagName === "SELECT") held = [...el.selectedOptions].map(o => o.label).join(" ");
      else if ("value" in el && typeof el.value === "string") held = el.value;
      else if (el.isContentEditable) held = el.innerText || "";
      if (token) tokens[token] = held;
      if (held) values.push(held);
      if (el.placeholder) text.push(el.placeholder);
    }
  };
  walk(document);
  return { title: document.title, text: text.join("\\n"), values, tokens };
}"""  # noqa: E501


def _nth(marks: list[str], i: int) -> str:
    return marks[i] if i < len(marks) else ""


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()


# ---- how a value may be written -----------------------------------------------------------------
# A page chooses the text these run over, and a search stops everything else in SPA meanwhile. So
# no two neighbours here can take the same character: there is one way to read a run, however long
# it is, and no pattern begins with a run.
_UNSEEN_MARKS = "\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
_UNSEEN = f"[{_UNSEEN_MARKS}]*"
_CODED = "%(?:25)*"  # a percent-encoded address may itself be encoded again
_GAPS = r"\s,.+"
_GAP = rf"(?:[{_GAPS}]|{_CODED}(?:20|0A|0D|09|2C|2E|2B)|\\[nrt])"
_AROUND_AT = rf"(?:[\s+]|{_CODED}(?:20|0A|0D|09))*"
_DASHES = "\u2010-\u2015\u2212"
_BETWEEN = rf"(?:[\s().\-/·_+{_DASHES}{_UNSEEN_MARKS}]|{_CODED}(?:20|28|29|2D|2E|2B|2F|A0)){{0,4}}"
_BEFORE = r"(?:(?<![^\W_])|(?<=%[0-9A-Fa-f]{2})|(?<=\\[nrt]))"
_AFTER = r"(?![^\W_])"
_END = r"(?=[\"'…\n)\]\\]|$)"  # where a text was cut
_ESCAPED = {'"': "&quot;", "'": "&#39;", "&": "&amp;"}
_PHONE_DIGITS = 20  # more is no phone number


@lru_cache(maxsize=256)
def _pattern(detail: str, value: str) -> re.Pattern[str]:
    if detail in _COMMON:  # as a window's controls are printed
        return re.compile(rf"(?<=value=\"){_joined(_units(value))}(?=\")", re.IGNORECASE)
    ways = [_as_argument(value)]
    if detail == "phone" and (number := _phone(value)):
        ways.insert(0, number)
    elif detail == "birthday" and (day := _birthday(value)):
        ways.append(day)
    if len(value) >= MIN_CHARS:
        forms = dict.fromkeys(unicodedata.normalize(f, value) for f in ("NFC", "NFD"))
        ways += [_words(form) for form in forms]
    return re.compile("|".join(ways), re.IGNORECASE)


def _joined(units: list[str]) -> str:
    return "".join(units) or r"(?!)"  # nothing to look for is found nowhere


def _as_argument(value: str) -> str:
    """The whole of one argument, however short: forms put values into addresses, and a window's
    controls are printed with ``value="..."``."""
    whole = _joined(_units(value))
    return rf"(?:(?<==){whole}(?=[&#;\s\"'<>)]|$)|(?<==\"){whole}(?=\"))"


def _words(value: str) -> str:
    units = _units(re.sub(r"^https?://|/+$", "", value.strip(), flags=re.IGNORECASE), alone=False)
    whole = _joined(units)
    if len(value) < 6 or value.isalnum():
        return f"{_BEFORE}{whole}{_AFTER}"  # one word: not inside another
    if len(units) < _CUT_CHARS + 4:
        return whole
    return f"(?:{whole}|{''.join(units[:_CUT_CHARS])}{_start_of(units[_CUT_CHARS:])}{_END})"


def _units(value: str, alone: bool = True) -> list[str]:
    """One pattern for each character, and one for each run of spaces with the commas, points and
    plus signs around it. In running text (not ``alone``) such a run at either end is no part of
    the value: the search would begin at every space."""
    space = r"\s" if "@" in value or "://" in value else r"[\s,]"
    value = re.sub(r"\s*@\s*", "@", value)
    parts = re.findall(rf"[{_GAPS}]*?{space}[{_GAPS}]*|.", value, flags=re.DOTALL)
    runs = [len(part) > 1 or re.fullmatch(space, part) is not None for part in parts]
    if not alone:
        while runs and runs[0]:
            del parts[0], runs[0]
        while runs and runs[-1]:
            del parts[-1], runs[-1]
    units = []
    for i, (part, run) in enumerate(zip(parts, runs, strict=True)):
        if run:
            units.append(f"{_GAP}+{_UNSEEN}")
        elif part == "@":
            before = _AROUND_AT if i or alone else ""
            units.append(f"{before}(?:@|{_CODED}40|&#64;){_AROUND_AT}{_UNSEEN}")
        else:
            units.append(f"{_char(part)}{_UNSEEN}")
    return units


def _char(c: str) -> str:
    same = [c]
    if c.isdecimal():
        digit = unicodedata.decimal(c)
        same = [chr(zero + digit) for zero in (0x30, 0x660, 0x6F0, 0xFF10)]
    ways = [re.escape(s) for s in same]
    for s in {s for one in same for s in (one, one.lower(), one.upper())}:
        ways.append("".join(f"{_CODED}{byte:02X}" for byte in s.encode()))
    if c in _ESCAPED:
        ways += [rf"\\{{1,8}}{c}", _ESCAPED[c]]
    return f"(?:{'|'.join(dict.fromkeys(ways))})"


def _start_of(units: list[str]) -> str:
    """Any beginning of ``units``, also none or all of it."""
    out = ""
    for i in range((len(units) - 1) // 8 * 8, -1, -8):  # in groups: nested groups have a limit
        chunk, part = units[i : i + 8], ""
        for unit in reversed(chunk[:-1]):
            part = f"(?:{unit}{part})?"
        out = f"(?:{''.join(chunk)}{out}|{part})"
    return out


def _phone(value: str) -> str:
    """The number however it is grouped, with or without the country code and a leading zero.
    The last seven digits are enough."""
    digits = [str(unicodedata.decimal(c)) for c in value if c.isdecimal()]
    while digits and digits[0] == "0":
        digits.pop(0)
    if len(digits) < MIN_CHARS:
        return ""
    units = [f"{_char(d)}{_BETWEEN}" for d in digits[-_PHONE_DIGITS:]]
    if len(units) < 7:
        return rf"(?<!\d){''.join(units)[: -len(_BETWEEN)]}(?!\d)"
    first = ""
    for unit in units[:-7]:  # its end, from any digit on
        first = f"(?:{first}{unit})?"
    # A sign or a zero right before it goes too, but not the 0 of %20: that is a space.
    lead = r"(?:[+(]{1,3}+)?(?:(?<![\w%])0{1,2}[\s()\-]{0,2})?"
    last = "".join(units[-7:])[: -len(_BETWEEN)]
    cut = f"{''.join(units[:7])}{_END}" if len(units) > 7 else ""
    return f"{lead}(?:{first}{last}{f'|{cut}' if cut else ''})"


def _birthday(value: str) -> str:
    """The date in numbers, in the orders people write it."""
    found = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value.strip())
    if not found:
        return ""
    year = found[1]
    month, day = (f"0?{int(part)}" for part in found.group(2, 3))
    gap = rf"(?:[./\-\s]|{_CODED}(?:2F|20|2D|2E))"
    orders = ((year, month, day), (day, month, year), (month, day, year))
    return rf"(?<!\d)(?:{'|'.join(gap.join(order) for order in orders)})(?!\d)"
