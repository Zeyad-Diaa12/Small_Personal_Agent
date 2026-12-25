"""Code picks the skills a message is about (ADR-0079): at most two, or none when in doubt."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from spa_core.agent.skill_match import suggest, tokens
from spa_core.storage.skills import Skill


def _skill(name: str, description: str, *triggers: str) -> Skill:
    return Skill(name, description, "", "", triggers=list(triggers))


def _set(name: str) -> dict[str, Any]:
    return json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))


def _skills(*sets: dict[str, Any]) -> list[Skill]:
    return [
        _skill(s["name"], s["description"], *s.get("triggers", []))
        for data in sets
        for s in data["skills"]
    ]


def _judged(skills: list[Skill], messages: list[dict[str, Any]]) -> tuple[float, list[str]]:
    """The share answered right, and the messages given a suggestion that needed none."""
    right, false = 0, []
    for case in messages:
        got = [s.name for s in suggest(case["text"], skills)]
        if case["want"] is None:
            right += not got
            false += [case["text"]] if got else []
        else:
            right += got[:1] == [case["want"]]
    return right / len(messages), false


FIRST, MORE = "skill_practice.json", "skill_practice_more.json"


def test_the_practice_set() -> None:
    first = _set(FIRST)
    share, false = _judged(_skills(first), first["messages"])
    print(f"practice: {share:.0%} of {len(first['messages'])} right, {len(false)} false")
    assert share >= 0.9 and not false


def test_both_sets_among_sixty_skills() -> None:
    first, more = _set(FIRST), _set(MORE)
    skills = _skills(first, more)
    assert len(skills) == 60
    for data in (first, more):
        share, false = _judged(skills, data["messages"])
        print(f"60 skills: {share:.0%} of {len(data['messages'])} right, {len(false)} false")
        assert share >= 0.9 and not false


def test_a_match_among_sixty_skills_takes_under_20_ms() -> None:
    first, more = _set(FIRST), _set(MORE)
    skills = _skills(first, more)
    messages = [m["text"] for m in [*first["messages"], *more["messages"]]]
    begun = time.perf_counter()
    for text in messages:
        suggest(text, skills)
    each = (time.perf_counter() - begun) / len(messages)
    print(f"{each * 1000:.2f} ms a match")
    assert each < 0.02


def test_a_whole_phrase_counts_more_than_the_words() -> None:
    skills = [
        _skill("garden-notes", "Keep notes about a garden."),
        _skill("minutes", "Record a meeting.", "write it up"),
    ]
    assert suggest("write it up: the garden notes", skills)[0].name == "minutes"


def test_a_phrase_missing_its_asking_word_helps_only_the_skill_named_for_the_rest() -> None:
    skills = [
        _skill("invoice-maker", "Bill for work, with tax.", "make an invoice"),
        _skill("meeting-notes", "Minutes of a meeting.", "write the minutes"),
        _skill("tax-guide", "Explain tax on a meeting of the board."),
    ]
    assert suggest("I need an invoice with tax", skills)[0].name == "invoice-maker"
    assert suggest("the meeting is at three, remind me ten minutes before", skills) == []


def test_at_most_two_and_the_second_only_when_close() -> None:
    alike = [_skill(f"oak-survey-{i}", "Count the oak trees in a survey.") for i in range(3)]
    got = suggest("survey the oak trees", alike)
    assert [s.name for s in got] == ["oak-survey-0", "oak-survey-1"]
    near_and_far = [
        _skill("oak-survey", "Count the oak trees in a wood.", "survey the oak trees"),
        _skill("wood-list", "List the trees in a wood."),
    ]
    assert [s.name for s in suggest("survey the oak trees in the wood", near_and_far)] == [
        "oak-survey"
    ]


def test_one_word_is_not_enough() -> None:
    skills = [_skill("poem-writer", "Write a poem in a chosen form and mood.", "write a poem")]
    assert suggest("I read a poem yesterday", skills) == []
    assert [s.name for s in suggest("write a poem about rain", skills)] == ["poem-writer"]


def test_a_word_that_every_skill_uses_counts_for_little() -> None:
    one = [_skill("ledger", "Keep the accounts of a club.")]
    assert [s.name for s in suggest("club accounts", one)] == ["ledger"]
    many = [_skill(f"ledger-{i}", "Keep the accounts of a club.") for i in range(6)]
    assert suggest("club accounts", many) == []


def test_arabic_without_marks_article_or_plural() -> None:
    skills = [_skill("bayan", "تلخيص.", "بطاقة للمذاكرة")]
    assert [s.name for s in suggest("أريدُ بطاقات المذاكرة", skills)] == ["bayan"]
    assert tokens("الإيجار وللمدرسة") == tokens("ايجار") + tokens("وللمدرسه")
    assert tokens("الْعَقْد") == tokens("عقد")


def test_the_middle_of_a_long_paste_is_skipped() -> None:
    skills = [_skill("lesson-plan", "Plan a school lesson.", "plan a lesson")]
    filler = "word " * 200
    assert suggest(f"{filler} plan a lesson {filler}", skills) == []
    assert suggest(f"plan a lesson from this: {filler}", skills)
    assert suggest(f"{filler} now plan a lesson", skills)


def test_nothing_to_go_on_suggests_nothing() -> None:
    skills = [_skill("lesson-plan", "Plan a school lesson.", "plan a lesson")]
    assert suggest("", skills) == []
    assert suggest("yes, do it", skills) == []
    assert suggest("plan a lesson", []) == []
