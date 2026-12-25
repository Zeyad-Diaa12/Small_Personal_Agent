"""``browser_fill_profile``: the user's own details, put into a page by code (ADR-0077).

What a page says about its fields is data written by someone else. Code decides which field takes
which detail, and only when it is sure; the user sees every value before the first one is typed;
and the model never sees one. Nothing here puts a value into a call's arguments, which are logged
and kept: they hold only names, and the values are looked up when they are needed."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from spa_core.integrations.browser.reader import Element, PageView, as_read
from spa_core.shared.countries import code_of
from spa_core.shared.labels import clean, squash, words_of
from spa_core.shared.urls import exact_address, host_of
from spa_core.storage.web_profile import WebProfile, WebProfileStore, values_of
from spa_core.tools.base import Given, Tool, ToolFailed, tool

NAME = "browser_fill_profile"
MAX_FIELDS = 40  # on one card: more than this nobody reads
LABEL_CHARS = 80

# ---- which detail a field takes ----------------------------------------------------------------
# What the ``autocomplete`` attribute calls each detail (HTML standard, "autofill field names").
DECLARED = {
    "name": "full_name", "given-name": "given_name", "family-name": "family_name",
    "email": "email", "tel": "phone", "organization": "company",
    "organization-title": "job_title", "street-address": "street", "address-line1": "street",
    "address-line2": "street2", "address-level2": "city", "address-level1": "region",
    "postal-code": "postcode", "country": "country", "country-name": "country",
    "bday": "birthday", "url": "website",
}  # fmt: skip
_REACHED_AT = ("home", "work", "mobile")  # may stand before these two only

# Whole labels, without spaces and marks (``squash``) and without the words in ``_NO_MEANING``.
_LABELS = {
    "full_name": "name, full name, first and last name, الاسم, الاسم الكامل, الاسم بالكامل, اسمك, "
    "اسمك الكامل",
    "given_name": "first name, given name, forename, الاسم الاول, اسمك الاول",
    "family_name": "last name, family name, surname, الاسم الاخير, اسم العائلة, اسم عائلتك",
    "email": "email, email address, confirm email, confirm email address, email confirmation, "
    "repeat email, re enter email, retype email, verify email, email again, البريد الالكتروني, "
    "بريد الكتروني, بريدك الالكتروني, عنوان البريد الالكتروني, الايميل, ايميل, "
    "تاكيد البريد الالكتروني, تاكيد الايميل",
    "phone": "phone, phone number, telephone, telephone number, tel, mobile, mobile number, "
    "mobile phone, mobile phone number, cell, cell phone, cell phone number, contact number, "
    "confirm phone number, confirm mobile number, الهاتف, هاتف, هاتفك, رقم الهاتف, رقم هاتفك, "
    "الجوال, جوال, رقم الجوال, رقم جوالك, الموبايل, موبايل, رقم الموبايل, الهاتف المحمول, "
    "رقم الهاتف المحمول, رقم الهاتف الجوال, التليفون, رقم التليفون",
    "company": "company, company name, organization, organisation, organization name, "
    "organisation name, business name, الشركة, اسم الشركة, المؤسسة, اسم المؤسسة, جهة العمل",
    "job_title": "job title, المسمى الوظيفي, الوظيفة",
    "street": "address, street, street address, street and number, street and house number, "
    "address 1, address line 1, street address line 1, home address, mailing address, العنوان, "
    "عنوانك, الشارع, عنوان الشارع, العنوان 1, سطر العنوان 1, العنوان سطر 1",
    "street2": "address 2, address line 2, street address line 2, street 2, العنوان 2, "
    "سطر العنوان 2, العنوان سطر 2",
    "city": "city, town, town city, city town, city or town, town or city, المدينة, مدينة, مدينتك",
    "region": "state, region, province, county, state province, state region, state or province, "
    "state province region, المحافظة, الولاية, المنطقة, المقاطعة",
    "postcode": "postcode, postal code, post code, zip, zip code, zip postal code, "
    "zip or postal code, postal zip code, postcode zip, الرمز البريدي, رمز بريدي, الرقم البريدي",
    "country": "country, country region, country or region, الدولة, البلد, بلد, الدولة المنطقة",
    "birthday": "birthday, birth date, date of birth, dob, تاريخ الميلاد, تاريخ ميلادك",
    "website": "website, website url, website address, homepage, personal website, "
    "الموقع الالكتروني, موقعك الالكتروني, موقع الويب",
}
LABELS = {squash(label): d for d, labels in _LABELS.items() for label in labels.split(",")}
_NO_MEANING = frozenset({
    "required", "optional", "your", "please", "enter", "مطلوب", "مطلوبه", "اختياري", "الزامي",
    "اجباري", "ادخل",
})  # fmt: skip
# A field for somebody else, or for signing in, whatever the page declares about it.
_NOT_THE_USERS = frozenset({
    "friend", "friends", "emergency", "recipient", "recipients", "guest", "guests", "spouse",
    "partner", "husband", "wife", "child", "children", "parent", "parents", "mother", "father",
    "guardian", "referral", "referrer", "referee", "reference", "gift", "colleague", "manager",
    "supervisor", "username", "login", "userid", "صديق", "صديقك", "صديقتك", "صديقي", "طوارئ",
    "الطوارئ", "المستلم", "مستلم", "المرسل", "ضيف", "الضيف", "زوج", "زوجه", "زوجك", "زوجتك",
    "الام", "الاب", "والد", "والدك", "والدتك", "الوالد", "الوالده", "طفل", "طفلك", "ابنك", "ابنتك",
    "مدير", "مديرك", "المستخدم",
})  # fmt: skip
_SIGN_IN = frozenset(map(squash, ("sign in", "log in", "log on", "تسجيل الدخول", "دخول")))
_SAMPLE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")  # "name@example.com" shown as a hint

ROLES = ("textbox", "combobox", "spinbutton")
_TEXT = ("", "text")  # "" is a list, a text area or a page's own kind of field
_TYPES = {
    "email": (*_TEXT, "email"), "phone": (*_TEXT, "tel", "number"),
    "postcode": (*_TEXT, "tel", "number"), "birthday": (*_TEXT, "date"),
    "website": (*_TEXT, "url"),
}  # fmt: skip
_BY_TYPE = {"email": "email", "tel": "phone"}


def usable(el: Element) -> bool:
    """A field SPA may put a detail in at all: text or a list, not switched off, not private and
    not part of signing in. One without a mark is known only from the accessibility tree, so
    nothing says what the page declares about it or whether a person sees it."""
    return (
        el.role in ROLES
        and not el.kind
        and not el.off
        and bool(el.token)
        and el.input_type in (*_TEXT, "email", "tel", "number", "date", "url")
        and squash(el.submit) not in _SIGN_IN
    )


def detail_of(el: Element) -> str | None:
    """The detail this field surely asks for: by what the page declares, then by its type, then
    by its whole label. What a person reads on the label can only make it less sure, because
    the page may declare one thing and show another."""
    if not usable(el):
        return None
    words = [w for w in words_of(el.name) if w not in _NO_MEANING]
    if _SAMPLE.fullmatch(el.name.strip()):
        words = []
    label = "".join(words)
    read = LABELS.get(label)
    declared = el.autocomplete.split()
    if declared and declared not in (["on"], ["off"]):
        found = _declared(declared)
        if (read and read != found) or _NOT_THE_USERS.intersection(words) or "username" in label:
            return None
    else:
        found = read if label else _BY_TYPE.get(el.input_type)
    return found if found and el.input_type in _TYPES.get(found, _TEXT) else None


def _declared(tokens: list[str]) -> str | None:
    """``[section-*] [shipping|billing] [home|work|mobile] field``, in that order."""
    left = list(tokens)
    if left[0].startswith("section-"):
        left.pop(0)
    if left and left[0] in ("shipping", "billing"):
        left.pop(0)
    if len(left) == 2 and left[0] in _REACHED_AT and left[1] in ("email", "tel"):
        left.pop(0)
    return DECLARED.get(left[0]) if len(left) == 1 else None


# ---- the values --------------------------------------------------------------------------------
def same(detail: str, held: str, value: str) -> bool:
    """Whether a field already holds ``value``, apart from how it is written."""
    if detail == "phone":
        mine = re.sub(r"\D", "", value)
        return bool(mine) and re.sub(r"\D", "", held) == mine
    if detail == "country" and (code := code_of(value)) and code_of(held) == code:
        return True
    return _flat(held) == _flat(value)


def option_for(detail: str, value: str, options: list[tuple[str, str]]) -> int | None:
    """Which option of a list, given as (text, value), is exactly this detail. For a country its
    two-letter code counts too. None when there is none, or more than one."""
    wanted = [_flat(value)]
    if detail == "country" and (code := code_of(value)):
        wanted.append(code.casefold())
    for want in wanted:
        for part in (0, 1):  # what a person reads comes before what the page calls it
            found = [i for i, option in enumerate(options) if _flat(option[part]) == want]
            if found:
                return found[0] if len(found) == 1 else None
    return None


def _flat(text: str) -> str:
    return " ".join(text.split()).casefold()


_HINT = frozenset(["select", "choose", "please", "pick", "اختر", "حدد", "اختار", "يرجي", "الرجاء"])


def empty(el: Element) -> bool:
    """Nothing in it yet. A list always shows something: "Choose a country" is only a hint."""
    held = el.value.strip()
    if not held:
        return True
    if el.role != "combobox" or el.input_type:
        return False
    words = words_of(held)
    return not words or words[0] in _HINT or "".join(words) == squash(el.name)


# ---- the plan ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class Slot:
    """One field and the detail that belongs in it. It never holds the value."""

    n: int
    token: str
    label: str  # as the page writes it, short, for the card
    detail: str  # a name from DETAILS, or the user's own label
    own: bool = False
    replaces: bool = False  # it holds something else now, and the model asked for it by name


@dataclass(frozen=True)
class Plan:
    """What one call would do on the page as it was read last. Only names, never a value."""

    address: str  # scheme, host and port
    revision: str  # the version of the profile it was made from
    fill: tuple[Slot, ...] = ()
    right: tuple[Slot, ...] = ()  # hold the detail already
    other: tuple[Slot, ...] = ()  # hold something else
    missing: tuple[Slot, ...] = ()  # ask for a detail the profile does not have
    framed: tuple[tuple[int, str], ...] = ()  # in a frame of another address
    unsure: tuple[tuple[int, str], ...] = ()
    too_many: bool = False
    epoch: str = ""  # which load of the page it was


def make_plan(view: PageView, profile: WebProfile, only: list[str]) -> Plan:
    address = exact_address(view.url)
    if not address:
        raise ToolFailed(
            "Error: this page is not a website, so SPA fills in no details here.",
            kind="PERMISSION_OR_LOCKED",
        )
    values = values_of(profile)
    named, own = _named(only, values, profile.answers)
    found: dict[str, list[Slot]] = {k: [] for k in ("fill", "right", "other", "missing")}
    framed: list[tuple[int, str]] = []
    unsure: list[tuple[int, str]] = []
    fields = [el for el in view.all_elements if usable(as_read(el))]
    labels = [same_label(as_read(el).name) for el in fields]
    for el, label in zip(fields, labels, strict=True):
        shown = short_label(el)
        answer = own.get(label)
        detail = answer or detail_of(as_read(el))
        if detail is None:
            unsure.append((el.n, shown))
        elif el.frame_index and exact_address(el.frame_url) != address:
            framed.append((el.n, shown))
        elif answer:
            if labels.count(label) > 1:  # which of them the user meant is a guess
                unsure.append((el.n, shown))
                continue
            held = same("", as_read(el).value, profile.answers[answer])
            slot = Slot(el.n, el.token, shown, answer, True, not empty(as_read(el)))
            found["right" if held else "fill"].append(slot)
        elif only and detail not in named:
            continue
        else:
            slot = Slot(el.n, el.token, shown, detail)
            if detail not in values:
                found["missing"].append(slot)
            elif same(detail, as_read(el).value, values[detail]):
                found["right"].append(slot)
            elif empty(as_read(el)):
                found["fill"].append(slot)
            elif detail in named:
                found["fill"].append(replace(slot, replaces=True))
            else:
                found["other"].append(slot)
    return Plan(
        address,
        profile.revision,
        fill=tuple(found["fill"][:MAX_FIELDS]),
        right=tuple(found["right"]),
        other=tuple(found["other"]),
        missing=tuple(found["missing"]),
        framed=tuple(framed),
        unsure=tuple(unsure),
        too_many=len(found["fill"]) > MAX_FIELDS,
        epoch=view.epoch,
    )


def _named(
    only: list[str], values: dict[str, str], answers: dict[str, str]
) -> tuple[set[str], dict[str, str]]:
    """What ``only`` names: details, and own answers by how their label is compared."""
    named: set[str] = set()
    own: dict[str, str] = {}
    known = {squash(detail): detail for detail in values}
    labels = {same_label(label): label for label in answers}
    for name in only:
        if detail := known.get(squash(name)):
            named.add(detail)
        elif label := labels.get(same_label(name)):
            own[same_label(name)] = label
        else:
            has = ", ".join([*values, *(f"'{label}'" for label in answers)])
            raise ToolFailed(
                f"Error: the user's profile has no such name. It has: {has}.",
                kind="INVALID_ARGS",
            )
    return named, own


def same_label(label: str) -> str:
    """Own answers go only where the label is the user's own, apart from case and spaces."""
    return "".join(label.split()).casefold()


def short_label(el: Element) -> str:
    """A field's label for the card: one line, without marks that change how it reads."""
    label = clean(el.name) or "(no label)"
    return label if len(label) <= LABEL_CHARS else label[: LABEL_CHARS - 1] + "…"


# ---- telling the model -------------------------------------------------------------------------
class Offer:
    """The line above a page that says saved details fit its empty fields. A small model that only
    sees the tool in its list asks the user for what SPA already has (measured 2026-12-25). It
    holds names only and nothing the page wrote."""

    def __init__(self, store: WebProfileStore, may_fill: Callable[[], bool]) -> None:
        self._store = store
        self._may_fill = may_fill
        self._told: tuple[str, frozenset[str]] = ("", frozenset())  # the page load, its fields

    def __call__(self, view: PageView, *, whole: bool) -> str:
        """For a page read as a ``whole``, or when an action brought fields not told before."""
        now = self._store.get()
        if not now.details or not self._may_fill() or not exact_address(view.url):
            return ""
        fill = make_plan(view, now, []).fill
        epoch, told = self._told
        told = told if epoch == view.epoch else frozenset()
        new = {slot.token for slot in fill} - told
        self._told = (view.epoch, told | new)
        if not fill or not (whole or new):
            return ""
        names = ", ".join(dict.fromkeys(slot.detail for slot in fill))
        return (
            "The user saved these details in SPA, and they fit empty fields on this page: "
            f"{names}. If the task needs the user's own details, call {NAME}. Do not ask the user "
            "for them."
        )


# ---- the tool ----------------------------------------------------------------------------------
def grant_key(address: str, revision: str, detail: str) -> str:
    """What one yes covers for the rest of the task: this address, this version of the profile
    and this detail."""
    return f"profile:{address}|{revision}|{detail}"


def profile_tool(
    store: WebProfileStore,
    view: Callable[[], PageView | None],
    fill: Callable[[Plan], str],
    common: dict[str, Any],
) -> list[Tool]:
    """The tool for the profile as it is now; no tool while it is empty, so the model is never
    offered details that do not exist. ``fill`` carries out a plan the user agreed to."""
    now = store.get()
    names = list(values_of(now))
    if not names and not now.answers:
        return []

    def prepare(a: dict[str, Any]) -> dict[str, Any]:
        """The plan, worked out by SPA alone: only ``only`` is taken from the model."""
        if (page := view()) is None:
            raise ToolFailed("Error: read the page first (browser_read).", kind="STALE_STATE")
        only = [str(name) for name in a.get("only") or []]
        plan = make_plan(page, store.get(), only)
        fields = [
            {"n": s.n, "field": s.label, "detail": s.detail}
            | ({"replaces": True} if s.replaces else {})
            for s in plan.fill
        ]
        return {
            **({"only": only} if only else {}),
            "address": plan.address,
            "fields": fields,
            "revision": plan.revision,
            "_plan": plan,
            "_site": host_of(plan.address),
        }

    def gives(a: dict[str, Any]) -> tuple[Given, ...]:
        plan = _plan(a)
        return tuple(
            Given(
                key="" if s.own else grant_key(plan.address, plan.revision, s.detail),
                n=s.n,
                field=s.label,
                detail=s.detail,
            )
            for s in plan.fill
        )

    def given_values(a: dict[str, Any]) -> tuple[str, ...]:
        plan, profile = _plan(a), store.get()
        if profile.revision != plan.revision:
            raise ToolFailed(CHANGED, kind="STALE_STATE")
        values = values_of(profile)
        return tuple((profile.answers if s.own else values)[s.detail] for s in plan.fill)

    def logged(a: dict[str, Any]) -> dict[str, Any]:
        plan = _plan(a)
        details = sorted({"own answer" if s.own else s.detail for s in plan.fill})
        return {"address": plan.address, "details": details, "fields": len(plan.fill)}

    own = ", ".join(f'"{label}"' for label in now.answers)
    asked = f" Own answers, only when named in only: {own}." if own else ""
    return [
        tool(
            NAME,
            "Fill in the user's saved details on this page in one step. SPA types them; you see "
            f"only their names: {', '.join(names) or 'none'}.{asked}"
            " Never presses Enter or a button.",
            {
                "type": "object",
                "properties": {
                    "only": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Only these names. Also replaces what a field holds.",
                    }
                },
                "required": [],
                "additionalProperties": False,
            },
            risk="sensitive",
            run=lambda a: fill(_plan(a)),
            side_effects=("profile",),
            always_ask=True,
            prepare=prepare,
            sends=lambda a: True,
            gives=gives,
            given_values=given_values,
            logged=logged,
            **common,
        )
    ]


CHANGED = "Error: the user changed their profile meanwhile. Nothing was typed. Call it again."


def _plan(a: dict[str, Any]) -> Plan:
    plan = a.get("_plan")
    if not isinstance(plan, Plan):  # only ``prepare`` makes one
        raise ToolFailed("Error: this call was not prepared. Nothing was typed.")
    return plan
