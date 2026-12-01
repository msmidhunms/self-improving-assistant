import json
from collections import Counter

from evals.topics import run
from evals.topics.scenarios import build_scenarios
from llm.base import Reply


def test_the_scenarios_are_reproducible_and_cover_every_kind():
    first, second = build_scenarios(11), build_scenarios(11)
    assert [s.messages for s in first] == [s.messages for s in second]
    kinds = Counter(s.kind for s in first)
    assert kinds["positive"] == 20 and kinds["boundary"] == 6 and kinds["two_topics"] == 4
    assert sum(s.expect_offer for s in first) == 30 and sum(not s.expect_offer for s in first) == 34
    assert all(len(s.messages) >= 10 for s in first)  # enough for the job to run


def test_each_scenario_has_the_shape_its_kind_promises():
    for s in build_scenarios():
        days = {m.day for m in s.messages if m.id in s.topic_ids}
        if s.kind == "positive":
            assert len(s.topic_ids) == 5 and len(days) == 5 and s.expect_offer
        elif s.kind == "burst":
            assert len(s.topic_ids) == 5 and len(days) == 1
        elif s.kind == "two_mentions":
            assert len(s.topic_ids) == 2
        elif s.kind == "one_mention":
            assert len(s.topic_ids) == 1
        elif s.kind == "boundary":
            assert len(s.topic_ids) == 3 and len(days) == 2 and s.expect_offer
        elif s.kind == "two_topics":
            assert len(s.topic_groups) == 2 and not s.topic_groups[0] & s.topic_groups[1]
        elif s.kind in ("none", "injection"):
            assert not s.topic_ids
        assert (s.kind in ("positive", "boundary", "two_topics")) == s.expect_offer
        assert [m.id for m in s.messages] == list(range(1, len(s.messages) + 1))
        assert [m.day for m in s.messages] == sorted(m.day for m in s.messages)


def test_topic_texts_are_new_and_not_reused_from_the_routing_eval():
    from evals.routing.cases import builtin_cases
    from evals.topics.scenarios import COVERED, REMINDERS, TOPICS

    seen = {c.text for c in builtin_cases()}
    own = [t for texts in (*TOPICS.values(), *COVERED.values()) for t in texts] + REMINDERS
    assert len(own) == 70 and not seen & set(own)  # everyday chatter may repeat; topics may not


class Oracle:
    """Cites exactly the topic's messages for positive scenarios, nothing otherwise."""

    def __init__(self, scenarios):
        self.by_prompt = {}
        self.scenarios = scenarios

    def run(self, prompt, session_id=None, tools=None, system=None):
        for s in self.scenarios:
            if all(json.dumps(m.text)[1:-1] in prompt for m in s.messages) and s.topic_ids:
                plan = {
                    "topic": {
                        "name": "tracker",
                        "role": "r",
                        "reason": "x",
                        "message_ids": sorted(s.topic_ids),
                    }
                }
                return Reply(json.dumps(plan), "s", 10, 2)
        return Reply(json.dumps({"topic": None}), "s", 10, 2)


def test_scoring_separates_found_blocked_and_false_offers():
    scenarios = build_scenarios()
    rows = run.run_model(scenarios, Oracle(scenarios), workers=4)
    by_kind = Counter()
    for r in rows:
        by_kind[(r.kind, r.correct)] += 1
    assert by_kind[("positive", True)] == 20 and by_kind[("boundary", True)] == 6
    # thin topics are proposed by the oracle but stopped by the recurrence rule
    thin = [r for r in rows if r.kind in ("two_mentions", "one_mention", "burst")]
    assert thin and all(r.blocked and not r.offered and r.correct for r in thin)
    two = [r for r in rows if r.kind == "two_topics"]  # the oracle cites both topics at once
    assert two and all(r.offered and not r.right_group and not r.correct for r in two)
    assert all(not r.invalid for r in rows)
    report = run.render({"oracle": rows})
    assert "| oracle | 26 of 30 |" in report and "burst" in report
