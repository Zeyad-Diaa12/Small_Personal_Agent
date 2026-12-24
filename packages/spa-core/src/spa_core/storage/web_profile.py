"""The agent profile (ADR-0077): the details SPA fills into websites for the user.

It has a file of its own, encrypted for the Windows user apart from other secrets. Only the user
changes it, in Settings. No tool can, and no value goes to the model, a log or an error text."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from spa_core.config import replace_file
from spa_core.shared.labels import clean, plain, squash, words_of
from spa_core.storage.secrets import protect, unprotect

DETAILS = (
    "full_name", "given_name", "family_name", "email", "phone", "company", "job_title", "street",
    "street2", "city", "region", "postcode", "country", "birthday", "website",
)  # fmt: skip
MAX_ANSWERS = 20
MAX_CHARS = 200
FILE = "web_profile.bin"
_ENTROPY = b"SPA web profile v1"

_YOURSELF = (
    "SPA keeps no passwords, codes, PINs, card or bank account details: you fill those in yourself."
)


@dataclass(frozen=True)
class WebProfile:
    """What the user saved. The values stay out of its ``repr``, so no log or error shows them."""

    details: dict[str, str] = field(repr=False)  # only names from DETAILS, only filled ones
    answers: dict[str, str] = field(repr=False)  # the user's own label -> answer
    revision: str  # new with every save, and never made from the values


def values_of(profile: WebProfile) -> dict[str, str]:
    """The details that can be filled in. First and last name come from the full name only when
    it has exactly two words: with more, where to split is a guess."""
    values = dict(profile.details)
    names = values.get("full_name", "").split()
    if len(names) == 2:
        for detail, name in zip(("given_name", "family_name"), names, strict=True):
            values.setdefault(detail, name)
    return {d: values[d] for d in DETAILS if d in values}


@dataclass(frozen=True)
class Cipher:
    protect: Callable[[bytes], bytes]
    unprotect: Callable[[bytes], bytes]


class WebProfileStore:
    """Without ``cipher`` nothing is ever kept."""

    def __init__(self, path: Path, cipher: Cipher | None) -> None:
        self._path = path
        self._cipher = cipher
        self._lock = threading.RLock()
        self.unreadable = False  # there is a file, and SPA leaves it alone until it is cleared
        self._profile = self._empty()
        if cipher is not None and path.exists():
            try:
                self._profile = self._load(cipher)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.unreadable = True

    @property
    def available(self) -> bool:
        return not self.reason

    @property
    def reason(self) -> str:
        """Why nothing can be saved now, for the user; "" when it can."""
        if self._cipher is None:
            return "SPA can keep this profile only on Windows for now, where it can encrypt it."
        if self.unreadable:
            return "The saved profile can't be read. Clear it to start again."
        return ""

    def get(self) -> WebProfile:
        with self._lock:
            now = self._profile
            return WebProfile(dict(now.details), dict(now.answers), now.revision)

    def save(
        self, details: dict[str, str], answers: dict[str, str], *, revision: str | None = None
    ) -> WebProfile:
        """Keep the whole profile. ValueError says why not, without repeating what was typed.
        ``revision`` is the one the user was looking at: another window may have saved since."""
        with self._lock:
            if self._cipher is None or self.unreadable:
                raise ValueError(self.reason)
            if revision is not None and revision != self._profile.revision:
                raise ValueError("The profile was changed in another window. Open it again first.")
            new = WebProfile(_checked_details(details), _checked_answers(answers), uuid.uuid4().hex)
            try:
                self._write(self._cipher, new)
            except OSError:  # its text holds the path, and with it the user's name
                raise ValueError("The profile could not be saved. Nothing was changed.") from None
            self._profile = new
            return self.get()

    def clear(self) -> None:
        """Remove everything. The new revision ends each permission given for the old one."""
        with self._lock:
            self._profile = self._empty()  # first: a file that stays must not keep it in use
            try:
                for path in (self._path, self._part):
                    path.unlink(missing_ok=True)
            except OSError:
                self.unreadable = self._path.exists()
                raise ValueError("The profile's file could not be removed. Try again.") from None
            self.unreadable = False

    @staticmethod
    def _empty() -> WebProfile:
        return WebProfile({}, {}, uuid.uuid4().hex)

    @property
    def _part(self) -> Path:
        return self._path.with_suffix(".tmp")

    def _load(self, cipher: Cipher) -> WebProfile:
        data = json.loads(cipher.unprotect(self._path.read_bytes()).decode("utf-8"))
        details = {k: v for k, v in data["details"].items() if k in DETAILS and isinstance(v, str)}
        answers = {k: v for k, v in data["answers"].items() if isinstance(v, str)}
        return WebProfile(details, answers, str(data["revision"]))

    def _write(self, cipher: Cipher, new: WebProfile) -> None:
        kept = {"details": new.details, "answers": new.answers, "revision": new.revision}
        blob = cipher.protect(json.dumps(kept, ensure_ascii=False).encode("utf-8"))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._part.open("wb") as part:
                part.write(blob)
                part.flush()
                os.fsync(part.fileno())
            replace_file(self._part, self._path)
        finally:
            self._part.unlink(missing_ok=True)


def open_web_profile(folder: Path) -> WebProfileStore:
    cipher = None
    if sys.platform == "win32":
        cipher = Cipher(
            lambda data: protect(data, _ENTROPY), lambda data: unprotect(data, _ENTROPY)
        )
    return WebProfileStore(folder / FILE, cipher)


# ---- what may be kept ------------------------------------------------------------------------
def _checked_details(given: object) -> dict[str, str]:
    kept = {}
    for name, value in _texts(given).items():
        if name not in DETAILS:
            raise ValueError("SPA does not know one of these details.")
        if value := _allowed(value, name.replace("_", " ").capitalize(), phone=name == "phone"):
            kept[name] = value
    return kept


def _checked_answers(given: object) -> dict[str, str]:
    kept: dict[str, str] = {}
    known = {squash(name) for name in DETAILS}
    labels: set[str] = set()
    for i, (label, value) in enumerate(_texts(given).items(), 1):
        label = _allowed(label, f"The label of answer {i}")
        value = _allowed(value, f"Answer {i}")
        if not value:
            continue
        if not label:
            raise ValueError(f"Answer {i} needs a label.")
        if asks_for_secret(label):
            raise ValueError(f"Answer {i} can't be kept. {_YOURSELF}")
        if squash(label) in known:
            raise ValueError(f"The label of answer {i} is already one of your details above.")
        if squash(label) in labels:
            raise ValueError(f"Answer {i} has the same label as another one.")
        labels.add(squash(label))
        kept[label] = value
    if len(kept) > MAX_ANSWERS:
        raise ValueError(f"SPA keeps at most {MAX_ANSWERS} own answers.")
    return kept


def _texts(given: object) -> dict[str, str]:
    if not isinstance(given, dict) or not all(
        isinstance(part, str) for pair in given.items() for part in pair
    ):
        raise ValueError("Every detail and answer must be text.")
    return given


def _allowed(text: str, what: str, *, phone: bool = False) -> str:
    """``text`` as it is kept; ValueError when it is too long or a number SPA never keeps."""
    text = clean(text)
    if len(text) > MAX_CHARS:
        raise ValueError(f"{what} is longer than {MAX_CHARS} characters.")
    if not (phone and _has_country_code(text)) and _has_card_number(text):
        raise ValueError(f"{what} looks like a card number. {_YOURSELF}")
    if _has_iban(text):
        raise ValueError(f"{what} looks like a bank account number (IBAN). {_YOURSELF}")
    return text


def _has_country_code(text: str) -> bool:
    """A whole phone number written with + or 00 in front, which has at most 15 digits. About one
    long number in ten also passes the check digit of a card."""
    number = re.fullmatch(r"\s*(?:\+|00)([\d\W]+)", plain(text))
    return number is not None and sum(c.isdigit() for c in number[1]) <= 15


def _has_card_number(text: str) -> bool:
    """13 to 19 digits that pass the check digit, however they are grouped, also with a date or
    a code after them."""
    for run in re.findall(r"\d(?:[\d\W_]*\d)?", plain(text)):
        groups = re.findall(r"\d+", run)
        for start in range(len(groups)):
            digits = ""
            for group in groups[start:]:
                digits += group
                if len(digits) > 19:
                    break
                if len(digits) >= 13 and _luhn(digits):
                    return True
    return False


def _luhn(digits: str) -> bool:
    total = 0
    for i, digit in enumerate(reversed(digits)):
        n = int(digit) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0 and digits.strip("0") != ""


_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")


def _has_iban(text: str) -> bool:
    """An international bank account number, with or without spaces: its check digits fit."""
    tokens = re.findall(r"[A-Z0-9]+", plain(text).upper())
    for start in range(len(tokens)):
        joined = ""
        for token in tokens[start:]:
            joined += token
            number = joined.removeprefix("IBAN")
            if len(number) > 34:
                break
            if _IBAN.fullmatch(number) and sum(c.isdigit() for c in number) >= 8:
                moved = number[4:] + number[:4]
                if int("".join(str(int(c, 36)) for c in moved)) % 97 == 1:
                    return True
    return False


# ---- labels ----------------------------------------------------------------------------------
_SECRET_WORDS = frozenset(
    [
        "pin",
        "pins",
        "code",
        "codes",
        "cvv",
        "cvv2",
        "cvc",
        "cvc2",
        "csc",
        "iban",
        "otp",
        "pwd",
        "card",
        "cards",
        "رمز",
        "رمزي",
        "رموز",
        "كود",
        "كودي",
        "سري",
        "سريه",
        "بطاقه",
        "بطاقتي",
        "بطاقات",
        "ايبان",
    ]
)
_SECRET_PARTS = (
    "password", "passcode", "passphrase", "bankaccount", "accountnumber", "routingnumber",
    "secretkey", "privatekey", "apikey", "seedphrase", "recoveryphrase", "creditcard", "debitcard",
    "كلمهسر", "كلمهمرور", "حساببنكي", "حسابيبنكي", "حسابمصرفي", "رقمحساب",
)  # fmt: skip
# Codes everybody may know.
_OPEN_CODES = frozenset({
    ("postal", "code"), ("post", "code"), ("zip", "code"), ("area", "code"), ("country", "code"),
    ("رمز", "بريدي"), ("رمز", "دوله"), ("رمز", "منطقه"),
})  # fmt: skip


def asks_for_secret(label: str) -> bool:
    """Whether a label asks for a password, a code, a PIN, a card or a bank account."""
    words = [w.removeprefix("ال") if len(w) > 3 else w for w in words_of(label)]
    left: list[str] = []
    for word in words:
        if left and (left[-1], word) in _OPEN_CODES:
            left.pop()
        else:
            left.append(word)
    return bool(_SECRET_WORDS.intersection(left)) or any(p in "".join(left) for p in _SECRET_PARTS)
