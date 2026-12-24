# ruff: noqa: RUF001 (digits of other scripts, on purpose)
"""The agent profile's file: what is kept, what is refused, and what is never lost (ADR-0077)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from spa_core.storage.web_profile import (
    DETAILS,
    MAX_ANSWERS,
    Cipher,
    WebProfile,
    WebProfileStore,
    open_web_profile,
)

DETAIL = {"full_name": "Alex Doe", "email": "alex.doe@example.org"}


def _flip(data: bytes) -> bytes:
    return bytes(b ^ 0x5A for b in data)


CIPHER = Cipher(protect=_flip, unprotect=_flip)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "web_profile.bin"


@pytest.fixture
def store(path: Path) -> WebProfileStore:
    return WebProfileStore(path, CIPHER)


def test_saved_details_come_back_after_a_restart(store: WebProfileStore, path: Path) -> None:
    assert store.get().details == {} and not path.exists()
    saved = store.save({**DETAIL, "city": "  Oslo ", "phone": "  "}, {" Shirt size ": " M "})
    assert saved.details == {**DETAIL, "city": "Oslo"}, "trimmed, and only the filled ones"
    assert saved.answers == {"Shirt size": "M"}
    assert WebProfileStore(path, CIPHER).get() == saved
    assert b"alex.doe" not in path.read_bytes()
    assert [p.name for p in path.parent.iterdir()] == ["web_profile.bin"], "no half-written file"


def test_every_save_and_clear_gives_a_new_revision(store: WebProfileStore, path: Path) -> None:
    seen = {store.get().revision}
    for _ in range(2):
        seen.add(store.save(DETAIL, {}).revision)
    store.clear()
    seen.add(store.get().revision)
    assert len(seen) == 4 and not path.exists() and store.get().details == {}
    store.clear()  # nothing to remove is fine


def test_a_second_window_can_not_overwrite_what_it_has_not_seen(store: WebProfileStore) -> None:
    first = store.get().revision
    store.save(DETAIL, {}, revision=first)
    with pytest.raises(ValueError, match="another window"):
        store.save({"city": "Oslo"}, {}, revision=first)
    assert store.get().details == DETAIL


def test_what_the_caller_does_with_a_profile_changes_nothing(store: WebProfileStore) -> None:
    store.save(DETAIL, {}).details["email"] = "other@example.org"
    store.get().details.clear()
    assert store.get().details == DETAIL


def test_a_profile_never_prints_its_values(store: WebProfileStore) -> None:
    saved = store.save(DETAIL, {"Shirt size": "Medium"})
    assert "Doe" not in repr(saved) and "Medium" not in repr(saved)


def test_a_file_in_use_for_a_moment_is_saved_all_the_same(
    store: WebProfileStore, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save({"city": "Riverton"}, {})
    real, tries = Path.replace, []

    def replace(self: Path, target: Path) -> Path:
        tries.append(target)
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr("spa_core.config.store.time.sleep", lambda _: None)
    store.save({"city": "Lakeside"}, {})
    assert len(tries) == 3 and path.exists() and store.get().details == {"city": "Lakeside"}


def test_details_are_the_ones_the_page_shows() -> None:
    assert len(DETAILS) == len(set(DETAILS)) == 15 and MAX_ANSWERS == 20
    assert WebProfile({}, {}, "x").details == {}


CARDS = (
    "4111111111111111", "4111 1111 1111 1111", "4111-1111-1111-1111", "4111.1111.1111.1111",
    "my card 4111 1111 1111 1111 12/27 123", "3782 822463 10005", "4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1",
    "٤١١١ ١١١١ ١١١١ ١١١١", "４１１１１１１１１１１１１１１１", "4111\u200b1111\u200b1111\u200b1111",
)  # fmt: skip
IBANS = (
    "DE89370400440532013000", "DE89 3704 0044 0532 0130 00", "de89-3704-0044-0532-0130-00",
    "IBAN: GB82 WEST 1234 5698 7654 32", "IBANNO9386011117947",
)  # fmt: skip


# Phone numbers with a country code whose digits happen to pass the check of a card number.
@pytest.mark.parametrize(
    "value",
    ["+49 30 555010002", "0049 (30) 555-010-002", "+491555010019007", "+٤٩٣٠٥٥٥٠١٠٠٠٢"],
)
def test_a_phone_number_with_a_country_code_is_no_card_number(
    store: WebProfileStore, value: str
) -> None:
    assert store.save({"phone": value}, {}).details["phone"] == value
    with pytest.raises(ValueError, match="card number"):
        store.save({"company": value}, {})


@pytest.mark.parametrize(
    "value",
    ["4930555010002", "+4111 1111 1111 1111", "+49 30 555010002 code 7", *CARDS],
)
def test_any_other_card_number_is_refused_as_a_phone_too(
    store: WebProfileStore, value: str
) -> None:
    with pytest.raises(ValueError, match="card number"):
        store.save({"phone": value}, {})


@pytest.mark.parametrize("value", [*CARDS, *IBANS])
@pytest.mark.parametrize("where", ["detail", "answer", "label"])
def test_card_and_bank_numbers_are_refused(
    store: WebProfileStore, path: Path, value: str, where: str
) -> None:
    given = {
        "detail": ({"company": value}, {}),
        "answer": ({}, {"Shirt size": value}),
        "label": ({}, {value: "M"}),
    }[where]
    with pytest.raises(ValueError) as refused:
        store.save(*given)
    said = str(refused.value)
    assert "card number" in said or "bank account" in said
    assert not any(part in said for part in value.split() if len(part) > 3 and part[-1].isdigit())
    assert not path.exists()


@pytest.mark.parametrize(
    "value",
    [
        "+1 202 555 0143", "4111 1111 1111 1112", "20 Example Street, Flat 4", "1990-05-17",
        "AB12 3CD", "DE89370400440532013001", "Unit 12, 4500 Example Road, Building 17",
    ],
)  # fmt: skip
def test_ordinary_numbers_are_kept(store: WebProfileStore, value: str) -> None:
    assert store.save({"street": value}, {}).details["street"] == value


@pytest.mark.parametrize(
    "label",
    [
        "Password", "my pass-word", "Passcode", "Access code", "Codes", "PIN", "P.I.N.",
        "Pin number", "CVV", "cvc2", "Security code (CVV)", "Card number", "Credit card",
        "Bank account", "Account number", "IBAN", "Sort code", "One-time code", "OTP",
        "كلمة السر", "كلمة المرور", "كلمه المرور", "الرقم السري", "رمز التحقق", "الرمز",
        "رقم البطاقة", "بطاقة الائتمان", "الحساب البنكي", "رقم الحساب", "الآيبان", "كود التفعيل",
        "كَلِمَة السِّر",
    ],
)  # fmt: skip
def test_own_answers_for_secrets_are_refused(store: WebProfileStore, label: str) -> None:
    with pytest.raises(ValueError, match="you fill those in yourself"):
        store.save({}, {label: "something"})


@pytest.mark.parametrize(
    "label",
    [
        "Shipping notes", "Opinion", "Dietary needs", "Postal code 2", "Area code", "Shirt size",
        "Discard after", "الرمز البريدي", "ملاحظات التوصيل", "مقاس القميص",
    ],
)  # fmt: skip
def test_other_labels_are_kept(store: WebProfileStore, label: str) -> None:
    assert store.save({}, {label: "something"}).answers == {label: "something"}


def test_what_can_not_be_kept_is_refused_with_a_plain_reason(store: WebProfileStore) -> None:
    cases: list[tuple[object, object, str]] = [
        ({"city": "x" * 201}, {}, "200 characters"),
        ({}, {"Shirt size": "x" * 201}, "200 characters"),
        ({}, {"x" * 201: "M"}, "200 characters"),
        ({"shoe_size": "44"}, {}, "does not know"),
        ({}, {str(i): "x" for i in range(MAX_ANSWERS + 1)}, "20 own answers"),
        ({}, {"  ": "M"}, "needs a label"),
        ({}, {"Shirt size": "M", "shirt  SIZE": "L"}, "same label"),
        ({}, {"Full name": "Alex"}, "already one of your details"),
        ({"city": 5}, {}, "text"),
        (["city"], {}, "text"),
        ({}, None, "text"),
    ]
    for details, answers, said in cases:
        with pytest.raises(ValueError, match=said):
            store.save(details, answers)  # type: ignore[arg-type]
    assert store.get().details == {} and store.get().answers == {}


def test_an_empty_answer_is_dropped_and_marks_nobody_sees_go(store: WebProfileStore) -> None:
    saved = store.save(
        {"phone": "\u202a+1 202 555 0143\u202c", "city": "New\n York\ud800"}, {"Size": ""}
    )
    assert saved.details == {"phone": "+1 202 555 0143", "city": "New York"} and not saved.answers


@pytest.mark.parametrize("content", [b"", b"not it", _flip(b"[1]"), _flip(b'{"details": 3}')])
def test_a_broken_file_is_kept_until_the_user_clears_it(path: Path, content: bytes) -> None:
    path.write_bytes(content)
    store = WebProfileStore(path, CIPHER)
    assert store.get().details == {} and store.unreadable and not store.available
    assert "can't be read" in store.reason
    with pytest.raises(ValueError, match="can't be read"):
        store.save(DETAIL, {})
    assert path.read_bytes() == content
    store.clear()
    assert store.available and not store.unreadable and store.reason == ""
    assert store.save(DETAIL, {}).details == DETAIL


def test_nothing_is_kept_without_encryption(path: Path) -> None:
    store = WebProfileStore(path, None)
    assert not store.available and not store.unreadable and "Windows" in store.reason
    with pytest.raises(ValueError, match="Windows"):
        store.save(DETAIL, {})
    assert not path.exists() and store.get().details == {}


def test_a_failed_save_keeps_the_old_profile(path: Path) -> None:
    broken = False

    def protect(data: bytes) -> bytes:
        if broken:
            raise OSError(5, "no", str(path))
        return _flip(data)

    store = WebProfileStore(path, Cipher(protect=protect, unprotect=_flip))
    old = store.save(DETAIL, {})
    broken = True
    with pytest.raises(ValueError, match="could not be saved") as said:
        store.save({"city": "Oslo"}, {})
    assert str(path) not in str(said.value) and said.value.__cause__ is None
    assert store.get() == old and WebProfileStore(path, CIPHER).get() == old


@pytest.mark.skipif(sys.platform != "win32", reason="Windows encrypts it for the user")
def test_windows_encrypts_it_apart_from_other_secrets(tmp_path: Path) -> None:
    from spa_core.storage.secrets import unprotect

    store = open_web_profile(tmp_path)
    saved = store.save(DETAIL, {})
    blob = (tmp_path / "web_profile.bin").read_bytes()
    assert b"alex.doe" not in blob and open_web_profile(tmp_path).get() == saved
    with pytest.raises(OSError):  # the key of the other secrets does not open it
        unprotect(blob)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows can encrypt it")
def test_other_systems_say_why(tmp_path: Path) -> None:
    assert not open_web_profile(tmp_path).available
