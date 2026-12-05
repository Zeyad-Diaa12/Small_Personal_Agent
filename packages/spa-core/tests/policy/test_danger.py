"""Payment and delete buttons on web pages (ADR-0041 §2)."""

from __future__ import annotations

from spa_core.policy import danger
from spa_core.tools.base import Tool
from spa_model import ToolSpec


def test_place_order_is_a_payment() -> None:
    assert danger.kind("Place order") == "payment"
    assert danger.kind("  BUY   now ") == "payment"


def test_going_to_checkout_is_not_paying() -> None:
    """The checkout page asks at its own Place order or Pay button (eval, 2026-12-05)."""
    assert danger.kind("Checkout") is None
    assert danger.kind("Proceed to checkout") is None
    assert danger.kind("Check out") is None


def test_payment_fields_make_any_submit_a_payment() -> None:
    assert danger.kind("Continue", payment_fields=True) == "payment"
    assert danger.kind("Continue") is None


def test_the_forms_submit_button_counts() -> None:
    assert danger.kind("", form_submit="Pay now") == "payment"


def test_arabic_and_icon_delete_buttons_ask() -> None:
    assert danger.kind("حذف") == "delete"
    assert danger.kind("Delete forever") == "delete"
    assert danger.kind("تأكيد الطلب") == "payment"


def test_whole_words_only() -> None:
    assert danger.kind("Paypal help center") is None
    assert danger.kind("Undelete") is None
    assert danger.kind("Buyer guide") is None


def test_a_pays_tool_asks_in_auto_mode(check) -> None:
    spec = ToolSpec("page__click", "", {"type": "object", "properties": {}})
    click = Tool(spec=spec, risk="sensitive", run=lambda a: "", pays=lambda a: a.get("n") == 3)
    d = check(click, {"n": 3}, mode="auto")
    assert (d.action, d.scopes) == ("ask", ("once",))
    assert check(click, {"n": 4}, mode="auto").action == "allow"
