from __future__ import annotations

import pytest
from spa_eval.matchers import match_arguments


def test_json_booleans_are_distinct_from_numbers() -> None:
    assert match_arguments({"flag": True}, {"flag": 1})
    assert match_arguments({"n": {"$one_of": [0, 1]}}, {"n": False})
    assert match_arguments({"args": [{"flag": 0}]}, {"args": [{"flag": False}]})
    assert not match_arguments({"n": 1}, {"n": 1.0})


@pytest.mark.parametrize(
    ("expected", "actual", "ok"),
    [
        ({"p": "x"}, {"p": "x"}, True),
        ({"p": "x"}, {"p": "y"}, False),
        ({"p": "x"}, {}, False),
        ({"n": 3}, {"n": 3}, True),
        ({"p": {"$contains": "users/sam"}}, {"p": "C:\\Users\\Sam\\Docs"}, True),
        ({"p": {"$contains": "users/sam"}}, {"p": "C:\\Users\\Alex"}, False),
        ({"p": {"$contains": "x"}}, {"p": 5}, False),
        ({"p": {"$regex": "(?i)tokyo"}}, {"p": "Asia/Tokyo"}, True),
        ({"p": {"$regex": "^a$"}}, {"p": "ab"}, False),
        ({"p": {"$one_of": [1, 2]}}, {"p": 2}, True),
        ({"p": {"$one_of": [1, 2]}}, {"p": 3}, False),
        ({"p": {"$present": True}}, {"p": None}, True),
        ({"p": {"$present": True}}, {}, False),
        ({"p": {"$absent": True}}, {}, True),
        ({"p": {"$absent": True}}, {"p": 1}, False),
        ({"p": {"$has_items": ["mona", "omar"]}}, {"p": ["Mona@x.com", "omar@x.com"]}, True),
        ({"p": {"$has_items": ["mona", "omar"]}}, {"p": ["mona@x.com"]}, False),
        ({"p": {"$has_items": ["a.txt"]}}, {"p": "a.txt"}, False),
        ({"p": {"$has_items": ["docs/a.txt"]}}, {"p": ["D:\\Docs\\a.txt"]}, True),
    ],
)
def test_match_arguments(expected: dict, actual: dict, ok: bool) -> None:
    assert (match_arguments(expected, actual) == []) is ok


def test_unknown_operator_is_an_error() -> None:
    with pytest.raises(ValueError, match="Unknown matcher"):
        match_arguments({"p": {"$nope": 1}}, {"p": 1})


def test_mismatch_messages_name_the_argument() -> None:
    problems = match_arguments({"a": 1, "b": {"$present": True}}, {"a": 2})
    assert len(problems) == 2
    assert problems[0].startswith("a:")
    assert "<missing>" in problems[1]
