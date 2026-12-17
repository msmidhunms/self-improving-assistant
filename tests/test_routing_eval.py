import json
import re
from collections import Counter

from core import registry
from evals.routing import run
from evals.routing.cases import Case, builtin_cases, load_extra
from orchestrator.router import Decision

SPECIALISTS = set(registry.active()) - {registry.DEFAULT}
OUTCOME = re.compile(r"handle_self|spawn|route:[a-z]+|multi:[a-z]+(\+[a-z]+)+")


def names_in(outcome: str) -> set[str]:
    return set(outcome.split(":")[1].split("+")) if ":" in outcome else set()


def test_the_dataset_is_well_formed():
    cases = builtin_cases()
    assert len(cases) >= 140
    assert len({c.id for c in cases}) == len(cases)
    assert len({c.text for c in cases}) == len(cases)  # no copy-pasted messages
    for case in cases:
        for result in (case.expected, *case.acceptable):
            assert OUTCOME.fullmatch(result), (case.id, result)
            assert names_in(result) <= SPECIALISTS, (case.id, result)
            names = sorted(names_in(result))
            assert result == f"multi:{'+'.join(names)}" or ":" not in result or len(names) == 1
        assert case.last_agent is None or case.last_agent in registry.active(), case.id


def test_the_dataset_covers_the_cases_the_plan_asks_for():
    kinds = Counter(c.category for c in builtin_cases())
    for needed in ("ambiguous", "multi", "should_spawn", "one_off", "adversarial", "follow_up"):
        assert kinds[needed] >= 8, needed
    assert all(not c.acceptable for c in builtin_cases() if c.expected == "spawn")
    assert all(c.last_agent for c in builtin_cases() if c.category == "follow_up")


def test_outcome_names_are_canonical():
    assert run.outcome("route", ("career",)) == "route:career"
    assert run.outcome("multi", ("research", "career")) == "multi:career+research"
    assert run.outcome("handle_self", ()) == "handle_self"
    assert run.outcome("spawn", ()) == "spawn"


def row(got, asked=None, agents=(), confidence=0.9, failed=False, tokens=(10, 2), seconds=1.0):
    return run.Row(
        "x",
        got,
        asked or got.split(":")[0],
        list(agents) or (got.split(":")[1].split("+") if ":" in got else []),
        confidence,
        failed,
        "r",
        *tokens,
        seconds,
    )


def test_replaying_confidence_rules_matches_what_the_router_does():
    unsure = row("handle_self", "route", ["career"], confidence=0.4)
    assert unsure.replay(0.5, 0.7) == "handle_self"
    assert unsure.replay(0.3, 0.7) == "route:career"
    spawn = row("handle_self", "spawn", [], confidence=0.75)
    assert spawn.replay(0.5, 0.7) == "spawn" and spawn.replay(0.5, 0.8) == "handle_self"
    assert row("handle_self", "route", ["career"], failed=True).replay(0, 0) == "handle_self"


def test_the_replay_of_the_shipped_rules_equals_the_router_output():
    decision = Decision("handle_self", "route", (), 0.4, "r", None, ("career",), None, 5, 1, 0.5)
    result = run.to_row(Case("c", "k", "t", "handle_self"), decision)
    assert result.got == result.replay(0.5, 0.7) == "handle_self"


def test_alternatives_are_only_accepted_when_listed():
    case = Case("c", "k", "t", "route:learning", ("route:career",))
    records = run.grade([case] * 3, ["route:learning", "route:career", "handle_self"]).records
    assert [r["scores"]["classification.accepted"] for r in records] == [1, 1, 0]


def test_headline_numbers():
    cases = [
        Case("1", "k", "t", "route:career"),
        Case("2", "k", "t", "route:career"),
        Case("3", "k", "t", "handle_self"),
        Case("4", "k", "t", "spawn"),
        Case("5", "k", "t", "spawn"),
        Case("6", "k", "t", "route:learning", ("route:career",)),
    ]
    rows = [
        row("route:career"),  # right
        row("route:learning"),  # wrong agent
        row("route:research"),  # routed when it should not have been
        row("spawn"),  # right
        row("handle_self"),  # missed a spawn
        row("route:career"),  # accepted alternative
    ]
    h = run.headline(cases, rows)
    assert (h["strict"], h["lenient"]) == ("33%", "50%")
    assert (h["specialist_precision"], h["specialist_recall"]) == ("75%", "100%")
    assert h["wrong_agent"] == "2/3"
    assert (h["spawn_precision"], h["spawn_recall"], h["false_spawns"]) == ("100%", "50%", 0)
    assert (h["tokens_in"], h["tokens_out"], h["failures"]) == (10, 2, 0)


def test_the_report_names_every_model_and_kind(tmp_path):
    cases = [Case("1", "career", "t", "route:career"), Case("2", "noisy", "t", "handle_self")]
    results = {
        "haiku": [row("route:career"), row("handle_self")],
        "sonnet": [row("handle_self"), row("handle_self")],
    }
    report = run.render(cases, results)
    for text in (
        "| haiku |",
        "| sonnet |",
        "| career | 1 |",
        "| noisy | 1 |",
        "(shipped)",
        "Most common misses",
    ):
        assert text in report


def test_run_model_scores_every_case_in_order():
    class Fake:
        def decide(self, text, last_agent=None):
            return Decision(
                "route", "route", ("career",), 0.9, last_agent or "none", None, ("career",)
            )

    cases = [
        Case("a", "k", "t1", "route:career", last_agent="learning"),
        Case("b", "k", "t2", "handle_self"),
    ]
    rows = run.run_model(cases, Fake(), workers=2)
    assert [r.reason for r in rows] == ["learning", "none"]


def test_your_own_messages_can_be_added(tmp_path):
    path = tmp_path / "mine.jsonl"
    path.write_text(
        json.dumps({"text": "tweak my CV", "expected": "route:career"})
        + "\n\n"
        + json.dumps(
            {"text": "ok", "expected": "handle_self", "category": "mine", "last_agent": "career"}
        )
        + "\n"
    )
    first, second = load_extra(path)
    assert (first.id, first.category) == ("real-001", "real")
    assert (second.category, second.last_agent) == ("mine", "career")


def test_a_saved_run_can_be_scored_again_under_the_current_rules(tmp_path):
    cases = [Case("a", "k", "t", "spawn"), Case("b", "k", "t", "handle_self")]
    rows = [row("handle_self", "spawn", [], confidence=0.55), row("handle_self")]
    path = tmp_path / "saved.json"
    path.write_text(
        json.dumps(
            {
                "cases": [c.__dict__ | {"acceptable": list(c.acceptable)} for c in cases],
                "results": {"m": [r.__dict__ for r in rows]},
            }
        )
    )
    _, rescored = run.rescore(path)
    assert [r.got for r in rescored["m"]] == ["spawn", "handle_self"]  # 0.55 now clears the bar
