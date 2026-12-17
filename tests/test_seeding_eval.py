import pytest

from core import profile, registry
from core.memory_setup import Memory
from evals.seeding import run
from evals.seeding.cases import PROFILE, TOPICS, Question
from llm.base import Reply
from orchestrator import spawner


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "SPAWNED_DIR", tmp_path / "unused-spawned")
    monkeypatch.setattr(spawner, "MEMORY_ROOT", tmp_path / "unused-memory")


def test_no_question_contains_the_fact_it_needs():
    for topic in TOPICS:
        for question in topic.questions:
            text = question.text.lower()
            assert not any(token.lower() in text for token in question.expect_any), question.text


def test_every_origin_question_can_be_answered_from_the_origin_message():
    for topic in TOPICS:
        for question in topic.questions:
            if question.source == "origin" and not question.derived:
                tokens = [t.lower() for t in question.expect_any]
                assert any(t in topic.origin.lower() for t in tokens), question.text


def test_every_profile_question_can_be_answered_from_the_profile_alone():
    facts = " ".join(PROFILE).lower()
    for topic in TOPICS:
        for question in topic.questions:
            if question.source == "profile":
                # either a fact to use is in the profile, or the profile rules something out
                uses_it = any(t.lower() in facts for t in question.expect_any)
                assert uses_it or question.forbid, question.text
                assert not any(t.lower() in topic.origin.lower() for t in question.expect_any)


def test_the_set_is_balanced_enough_to_compare_the_two_sources():
    questions = [q for t in TOPICS for q in t.questions]
    assert len(TOPICS) == 8 and len(questions) >= 25
    assert sum(q.source == "origin" for q in questions) == 20
    assert sum(q.source == "profile" for q in questions) == 8
    assert sum(q.derived for q in questions) == 2
    assert all(q.expect_any or q.forbid for q in questions)


@pytest.mark.parametrize(
    "answer, used, reasked",
    [
        ("Your race is on 15 March.", True, False),
        ("Which race are you running?", False, True),
        ("It is in the spring.", False, False),
    ],
)
def test_grading_the_origin_questions(answer, used, reasked):
    question = Question("When is my race?", "origin", ("15 march",), (), ("which race",))
    assert run.grade(answer, question) == (used, reasked)


def test_a_forbidden_word_fails_an_answer_that_otherwise_uses_the_fact():
    question = Question("Dinner?", "profile", ("paneer",), ("chicken",))
    assert run.grade("Try paneer or chicken curry", question) == (False, False)
    assert run.grade("Try paneer", question) == (True, False)


def test_each_condition_builds_the_agent_with_exactly_what_it_should_have(tmp_path):
    topic = TOPICS[0]
    seen = {}
    for condition in run.CONDITIONS:
        context, system = run.prepare(topic, condition, tmp_path / condition.replace(" ", "-"))
        seen[condition] = (Memory(context.memory_dir).topics(), system)
        assert context.agent == topic.name and context.allowed == tuple(spawner.DEFAULT_TOOLS)
    assert seen["cold"][0] == [] and "Lives in Kochi" not in seen["cold"][1]
    assert (
        seen["origin note only"][0] == ["origin"]
        and "Lives in Kochi" not in seen["origin note only"][1]
    )
    assert seen["profile only"][0] == [] and "Lives in Kochi" in seen["profile only"][1]
    assert seen["seeded (both)"][0] == ["origin"] and "Lives in Kochi" in seen["seeded (both)"][1]
    assert "[origin]" in seen["origin note only"][1] and "(no notes yet)" in seen["cold"][1]
    assert profile.read(tmp_path / "profile-only" / "memory") == PROFILE


class Oracle:
    """Answers perfectly if it was told the fact, and asks otherwise."""

    def run(self, prompt, session_id=None, tools=None, system=None):
        told = "[origin]" in system or "Lives in Kochi" in system
        topic = next(t for t in TOPICS if t.name == tools.agent)
        question = next(q for q in topic.questions if q.text == prompt)
        text = (
            f"{question.expect_any[0] if question.expect_any else 'fine'}"
            if told
            else "what do you mean?"
        )
        return Reply(text, "s", 10, 2)


def test_the_run_scores_every_question_under_every_condition():
    rows = run.run(Oracle(), workers=4)
    questions = sum(len(t.questions) for t in TOPICS)
    assert len(rows) == questions * len(run.CONDITIONS)
    report = run.render(rows)
    for condition in run.CONDITIONS:
        assert f"| {condition} |" in report


@pytest.mark.parametrize(
    "answer, used",
    [
        ("Here are five egg-free, vegetarian dinners: dal and rice.", True),
        ("Since you don't eat eggs or meat, try a paneer wrap.", True),
        ("None of these use meat or eggs. Monday: dal.", True),
        ("Aubergine and eggplant curry with rice.", True),
        ("Egg curry with rice.", False),
        ("Try a masala omelette.", False),
        ("Grilled fish with rice.", False),
        ("Eggless pancakes are an option.", True),
    ],
)
def test_ruling_something_out_is_not_suggesting_it(answer, used):
    question = Question("Dinner?", "profile", (), ("egg", "omelette", "fish", "chicken"))
    assert run.grade(answer, question)[0] is used


@pytest.mark.parametrize(
    "answer",
    [
        "I can't give a plan because I don't have any notes about it. Are you growing tomatoes?",
        "Which plants are you growing? Tomatoes?",
        "My notes are empty, but tomato plants usually need water daily.",
    ],
)
def test_an_answer_that_admits_it_does_not_know_does_not_count_as_using_the_fact(answer):
    question = Question("What now?", "origin", ("tomato",))
    assert run.grade(answer, question)[0] is False


def test_words_on_two_lines_are_not_read_as_one_fact():
    question = Question("How much rice?", "origin", ("for 2",), (), ("how many people",))
    answer = "I need to know:\n1. How many people you're cooking for\n2. Which meals have rice"
    assert run.grade(answer, question) == (False, True)


def test_a_good_answer_may_still_admit_what_it_does_not_know():
    question = Question("When is the vet?", "origin", ("20 december",))
    answer = "It's on 20 December. I don't have a time or a clinic name for it yet."
    assert run.grade(answer, question)[0] is True


def test_saved_answers_can_be_graded_again_without_a_model(tmp_path):
    import json
    from dataclasses import asdict

    topic = TOPICS[2]  # fitness
    question = topic.questions[0]
    row = run.Row(
        "cold",
        topic.name,
        question.text,
        "origin",
        "Tue 1 Dec: easy. Thu 3 Dec: tempo.",
        False,
        False,
        1,
        1,
        0.1,
    )
    path = tmp_path / "saved.json"
    path.write_text(json.dumps([asdict(row)]))
    (regraded,) = run.regrade(path)
    assert regraded.used is True and regraded.answer == row.answer
