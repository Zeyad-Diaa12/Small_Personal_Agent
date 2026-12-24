"""Which field takes which detail (ADR-0077): code decides, and only when it is sure."""

from __future__ import annotations

from typing import Any

import pytest
from spa_core.integrations.browser.reader import Element, PageView
from spa_core.storage.web_profile import DETAILS, WebProfile
from spa_core.tools.base import ToolFailed
from spa_core.tools.builtin.browser.profile import detail_of, make_plan, option_for, values_of

HERE = "https://example.org/join?step=1"
PROFILE = WebProfile(
    {"full_name": "Alex Doe", "email": "alex.doe@example.org", "phone": "+1 202 555 0143",
     "street": "20 Example Street", "city": "Oslo", "country": "Norway"},
    {"Shirt size": "Medium", "Dietary needs": "No nuts"},
    "rev1",
)  # fmt: skip


def field(name: str, n: Any = 1, **kw: Any) -> Element:
    base: dict[str, Any] = {
        "role": "textbox", "value": "", "frame": "", "kind": "", "token": f"e:{n}",
        "input_type": "text",
    }  # fmt: skip
    return Element(n=n, name=name, **{**base, **kw})


def page(*fields: Element, url: str = HERE, **kw: Any) -> PageView:
    return PageView(epoch="e", url=url, title="Join", elements=list(fields), text="", **kw)


SURE = {
    "full_name": ["Name", "Full name *", "Your name", "full_name", "الاسم", "الاسم الكامل",
                  "الإسم بالكامل"],
    "given_name": ["First name", "Given name (required)", "firstName", "الاسم الأول"],
    "family_name": ["Last name", "Surname", "Family name:", "اسم العائلة", "الاسم الأخير"],
    "email": ["Email", "E-mail address *", "Confirm email", "Your e-mail (optional)",
              "البريد الإلكتروني",
              "الايميل", "تأكيد البريد الإلكتروني *"],
    "phone": ["Phone", "Phone number", "Mobile", "Telephone", "رقم الهاتف", "رقم الجوال (مطلوب)",
              "الموبايل"],
    "company": ["Company", "Company name", "Organisation", "الشركة", "اسم الشركة"],
    "job_title": ["Job title", "المسمى الوظيفي"],
    "street": ["Address", "Street address", "Address line 1", "العنوان", "عنوان الشارع"],
    "street2": ["Address line 2 (optional)", "Address 2", "العنوان 2"],
    "city": ["City", "Town/City", "المدينة"],
    "region": ["State", "State / Province", "Region", "المحافظة"],
    "postcode": ["ZIP", "Postal code", "Postcode", "ZIP / Postal code", "الرمز البريدي"],
    "country": ["Country", "Country/Region", "الدولة", "البلد"],
    "birthday": ["Date of birth", "Birthday", "تاريخ الميلاد"],
    "website": ["Website", "الموقع الإلكتروني"],
}  # fmt: skip
NOT_SURE = [
    "Friend's email", "Emergency contact phone", "Email or username", "Company email",
    "Work phone 2",
    "Name on card", "Company phone", "Mother's name", "Nickname", "Username", "Title", "Subject",
    "Message", "Card number", "Email subject", "Fax", "City of birth", "Country code", "Phone code",
    "Name of your pet", "Email password", "Search", "", "Referral code", "Billing name",
    "بريد صديقك الإلكتروني", "هاتف الطوارئ", "اسم الأم", "اسم المستخدم", "مدينة الميلاد",
    "كلمة المرور",
    "رقم البطاقة", "الرسالة",
]  # fmt: skip


@pytest.mark.parametrize(
    ("detail", "label"), [(d, label) for d, labels in SURE.items() for label in labels]
)
def test_a_whole_label_in_english_or_arabic(detail: str, label: str) -> None:
    assert detail_of(field(label)) == detail


@pytest.mark.parametrize("label", NOT_SURE)
def test_any_other_label_is_not_sure(label: str) -> None:
    assert detail_of(field(label)) is None


def test_every_detail_has_labels_in_both_languages() -> None:
    assert set(SURE) == set(DETAILS)
    assert all(any(c.isascii() and c.isalpha() for c in "".join(v)) for v in SURE.values())
    assert all(any("\u0600" <= c <= "\u06ff" for c in "".join(v)) for v in SURE.values())


@pytest.mark.parametrize(
    ("declared", "detail"),
    [
        ("email", "email"), ("section-a shipping home email", "email"),
        ("billing work tel", "phone"),
        ("mobile tel", "phone"), ("shipping street-address", "street"), ("address-line1", "street"),
        ("address-line2", "street2"), ("address-level2", "city"), ("address-level1", "region"),
        ("postal-code", "postcode"), ("country", "country"), ("country-name", "country"),
        ("organization", "company"), ("organization-title", "job_title"), ("bday", "birthday"),
        ("url", "website"), ("name", "full_name"), ("given-name", "given_name"),
        ("family-name", "family_name"),
        # Something else, or not as the standard has it: never what it looks like.
        ("fax tel", None), ("pager tel", None), ("tel-area-code", None), ("nickname", None),
        ("bday-day", None), ("honorific-prefix", None), ("street email", None), ("home name", None),
        ("email shipping", None), ("transaction-amount", None), ("new-password", None),
    ],
)  # fmt: skip
def test_what_the_page_declares_comes_first(declared: str, detail: str | None) -> None:
    assert detail_of(field("Box 7", autocomplete=declared)) == detail
    assert detail_of(field("", autocomplete=declared)) == detail


def test_a_label_a_person_reads_can_only_make_it_less_sure() -> None:
    assert detail_of(field("Email", autocomplete="off")) == "email"
    assert detail_of(field("Email", autocomplete="new-password")) is None
    # The label names another detail, or another person, than the page declares.
    assert detail_of(field("Company", autocomplete="email")) is None
    assert detail_of(field("Friend's email", autocomplete="email")) is None
    assert detail_of(field("Emergency contact", autocomplete="tel")) is None
    assert detail_of(field("بريد صديقك", autocomplete="email")) is None
    assert detail_of(field("Email or username", autocomplete="email")) is None


def test_the_type_says_so_only_without_another_label() -> None:
    assert detail_of(field("", input_type="email")) == "email"
    assert detail_of(field("name@example.com", input_type="email")) == "email"  # only a sample
    assert detail_of(field("", input_type="tel")) == "phone"
    assert detail_of(field("Friend's email", input_type="email")) is None
    assert detail_of(field("Emergency contact phone", input_type="tel")) is None
    assert detail_of(field("Address", input_type="email")) is None  # says two things
    assert detail_of(field("Phone", input_type="email")) is None
    assert detail_of(field("Email", input_type="email", autocomplete="tel")) is None


@pytest.mark.parametrize(
    "kw",
    [
        {"role": "button"}, {"role": "link"}, {"role": "checkbox", "input_type": "checkbox"},
        {"role": "searchbox"}, {"kind": "signin"}, {"kind": "password"}, {"kind": "card"},
        {"kind": "captcha"}, {"off": True}, {"token": ""}, {"input_type": "password"},
        {"input_type": "file"}, {"submit": "Sign in"}, {"submit": "Log in"},
        {"submit": "تسجيل الدخول"},
    ],
)  # fmt: skip
def test_fields_spa_never_fills(kw: dict[str, Any]) -> None:
    assert detail_of(field("Email", **kw)) is None
    plan = make_plan(
        page(field("Email", **kw), field("Shirt size", 2, **kw)), PROFILE, ["Shirt size"]
    )
    assert not plan.fill


# ---- the values ------------------------------------------------------------------------------
def test_first_and_last_name_come_from_a_full_name_of_two_words() -> None:
    def names(full: str, **more: str) -> dict[str, str]:
        return values_of(WebProfile({"full_name": full, **more}, {}, "r"))

    assert names("Alex Doe") == {
        "full_name": "Alex Doe",
        "given_name": "Alex",
        "family_name": "Doe",
    }
    assert names("Alex") == {"full_name": "Alex"}
    assert names("Alex van Doe") == {"full_name": "Alex van Doe"}
    assert names("Alex Doe", given_name="Al")["given_name"] == "Al"


def test_a_list_takes_only_an_exact_match() -> None:
    cities = [("Choose", ""), ("Oslo", "1"), ("Oslo Municipality", "2")]
    assert option_for("city", "oslo", cities) == 1
    assert option_for("city", "Bergen", cities) is None
    assert option_for("city", "Oslo", [("Oslo", "1"), ("Oslo", "2")]) is None  # which one?
    names = [("Germany", "x1"), ("Norway", "x2")]
    codes = [("DE", "a"), ("NO", "b")]
    values = [("Allemagne", "DE"), ("Norvège", "NO")]
    assert [option_for("country", "Norway", o) for o in (names, codes, values)] == [1, 1, 1]
    assert [option_for("country", "NO", o) for o in (names, codes, values)] == [None, 1, 1]
    assert option_for("country", "النرويج", values) == 1
    assert option_for("city", "Norway", codes) is None  # only a country has a code
    assert option_for("country", "USA", [("US", ""), ("UM", "")]) == 0
    assert option_for("country", "Atlantis", codes) is None


# ---- the plan --------------------------------------------------------------------------------
def said(slots: Any) -> list[tuple[int, str]]:
    return [(s.n, s.detail) for s in slots]


def test_the_plan_has_what_is_sure_and_empty() -> None:
    view = page(
        field("Full name", 1),
        field("Email", 2, value="ALEX.DOE@example.org"),
        field("Confirm email", 3),
        field("City", 4, value="Bergen"),
        field("Phone", 5, value="+12025550143"),
        field("Friend's email", 6, input_type="email"),
        field("Company", 7),
        field("Send", 8, role="button"),
        field("Shirt size", 9),
    )
    plan = make_plan(view, PROFILE, [])
    assert plan.address == "https://example.org:443" and plan.revision == "rev1"
    assert said(plan.fill) == [(1, "full_name"), (3, "email")]
    assert said(plan.right) == [(2, "email"), (5, "phone")]
    assert said(plan.other) == [(4, "city")]
    assert said(plan.missing) == [(7, "company")]
    assert [n for n, _ in plan.unsure] == [6, 9], "an own answer is never part of everything"
    assert "Doe" not in repr(plan) and "Oslo" not in repr(plan)


def test_a_field_that_holds_something_else_needs_its_name() -> None:
    view = page(field("City", 1, value="Bergen"), field("Email", 2))
    plan = make_plan(view, PROFILE, ["city"])
    assert said(plan.fill) == [(1, "city")] and not plan.other


def test_a_list_that_shows_only_a_hint_is_empty() -> None:
    pick = {"role": "combobox", "input_type": ""}
    for hint in ("", "Select a country", "-- Choose --", "Please select", "Country", "اختر الدولة"):
        plan = make_plan(page(field("Country", value=hint, **pick)), PROFILE, [])
        assert said(plan.fill) == [(1, "country")], hint
    assert said(make_plan(page(field("Country", value="Chile", **pick)), PROFILE, []).other)
    assert said(make_plan(page(field("Country", value="NO", **pick)), PROFILE, []).right)


def test_own_answers_only_by_name_and_the_same_label() -> None:
    view = page(field("shirt  SIZE", 1), field("Shirt size (EU)", 2), field("Email", 3))
    plan = make_plan(view, PROFILE, ["Shirt Size"])
    [slot] = plan.fill
    assert (slot.n, slot.detail, slot.own) == (1, "Shirt size", True)
    two = page(field("Shirt size", 1), field("Shirt size", 2))
    assert not make_plan(two, PROFILE, ["Shirt size"]).fill, "which one is a guess"


def test_a_name_the_profile_does_not_have_is_told() -> None:
    for name in ("birthday", "Passport", "https://example.org"):
        with pytest.raises(ToolFailed, match="has no") as told:
            make_plan(page(field("Email")), PROFILE, [name])
        assert "email" in str(told.value) and "alex.doe" not in str(told.value)


def test_a_frame_of_another_address_is_left_out() -> None:
    def at(url: str, index: int = 1) -> Element:
        return field("Email", frame="f", frame_index=index, frame_url=url)

    for url in ("https://other.example/", "http://example.org/", "https://example.org:8443/",
                "https://www.example.org/", "about:blank", "about:srcdoc", "",
                "data:text/html,x"):  # fmt: skip
        plan = make_plan(page(at(url)), PROFILE, [])
        assert not plan.fill and plan.framed == ((1, "Email"),), url
    assert make_plan(page(at("https://example.org/frame")), PROFILE, []).fill


@pytest.mark.parametrize(
    "url", ["about:blank", "file:///C:/a.html", "data:text/html,x", "", "chrome://version"]
)
def test_only_websites_get_details(url: str) -> None:
    with pytest.raises(ToolFailed, match="website"):
        make_plan(page(field("Email"), url=url), PROFILE, [])


def test_the_address_is_exact() -> None:
    def address(url: str) -> str:
        return make_plan(page(url=url), PROFILE, []).address

    assert address("http://example.org/a") == "http://example.org:80"
    assert address("https://www.example.org:8443/a#b") == "https://www.example.org:8443"
    assert address("https://example.org@other.example/") == "https://other.example:443"
    assert address("http://[::1]:81/") == "http://[::1]:81"


def test_a_page_with_endless_fields_can_not_flood_the_question() -> None:
    plan = make_plan(page(*(field("Email", n) for n in range(1, 200))), PROFILE, [])
    assert len(plan.fill) == 40 and plan.too_many


def test_a_label_on_the_card_is_one_short_line() -> None:
    [slot] = make_plan(
        page(field("Box\n\u202e" + "x" * 300, autocomplete="email")), PROFILE, []
    ).fill
    assert len(slot.label) <= 80 and "\n" not in slot.label and "\u202e" not in slot.label
