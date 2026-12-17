import json
from collections import Counter

import pytest

from core.memory_setup import INDEX_PROMPT_MAX_CHARS, Memory
from evals.memory import run
from evals.memory.history import (
    SLOTS,
    NoteWriter,
    build_history,
    day_date,
    snapshot,
    stamp,
    stamp_changed,
)
from llm.base import Reply


def test_history_is_reproducible_and_matches_its_probes():
    first, second = build_history(60, 7), build_history(60, 7)
    assert first.events == second.events and first.probes == second.probes
    assert build_history(60, 8).events != first.events
    assert Counter(p.kind for p in first.probes) == {"stable": 12, "updated": 12, "repeated": 6}


def test_every_fact_is_stated_and_every_update_comes_after_the_first_mention():
    history = build_history(60, 7)
    stated = [e for day in history.events.values() for e in day]
    for topic, _question, values, template in SLOTS:
        mine = sorted(
            (e for e in stated if e.topic == topic and e.kind != "repeat"), key=lambda e: e.day
        )
        assert [e.text for e in mine] == [template.format(v) for v in values]


def test_answers_cannot_be_confused_with_each_other():
    for topic, _question, values, _template in SLOTS:
        lowered = [v.lower() for v in values]
        for a in lowered:
            assert not any(a in b for b in lowered if a != b), topic
    every_value = [v.lower() for *_x, values, _t in SLOTS for v in values]
    assert len(every_value) == len(set(every_value))


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("Kochi", "correct"),
        ("kochi, india", "correct"),
        ("Chennai", "stale"),
        ("Kochi (before that Chennai)", "stale"),
        ("unknown", "wrong"),
    ],
)
def test_grading(answer, expected):
    probe = next(p for p in build_history().probes if p.correct == "Kochi")
    assert run.grade(answer, probe) == expected


def test_writer_makes_the_mess_dreaming_is_meant_to_fix(tmp_path):
    history = build_history(60, 7)
    memory = Memory(tmp_path / "m")
    writer = NoteWriter(memory, 7)
    for day in range(1, 61):
        for event in history.events[day]:
            writer.save(event)
    names = memory.topics()
    assert len(names) > 60  # many small notes
    assert any(name.startswith("user-") for name in names)  # same topic under another name
    assert any(name.startswith("city-2026") for name in names) or any(
        name.startswith("job-2026") for name in names
    )
    # file times follow the simulated days, so "modified" means something
    assert max(n.modified for n in memory.notes()) <= day_date(60)
    assert len(memory.index()) > INDEX_PROMPT_MAX_CHARS  # the prompt would cut it off


def test_reader_sees_only_what_the_cut_off_index_lists(tmp_path, monkeypatch):
    memory = Memory(tmp_path / "m")
    for name in ("aaa", "bbb", "ccc"):
        memory.save(f"content of {name}", name, "summary " * 5, replace=True)
    monkeypatch.setattr(run, "INDEX_PROMPT_MAX_CHARS", 100)
    text, hidden = run.reader_context(memory)
    assert "content of aaa" in text and "content of ccc" not in text and hidden >= 1


class Oracle:
    """Stands in for the model: dreaming changes nothing and the reader knows the truth."""

    def __init__(self, probes):
        self.probes = probes

    def run(self, prompt, session_id=None, tools=None, system=None):
        if "Tidy the notes" in prompt:
            return Reply(json.dumps({"write": [], "delete": []}), "s", 100, 10)
        return Reply(json.dumps({"answers": [p.correct for p in self.probes]}), "s", 50, 5)


def test_condition_pipeline_counts_dreams_tokens_and_grades(tmp_path):
    history = build_history(14, 3)
    backend = Oracle(history.probes)
    results = {n: run.run_condition(n, history, backend, tmp_path, 3) for n in run.CONDITIONS}
    assert results["none"].dreams == 0 and results["daily"].dreams == 14
    assert results["weekly"].dreams == 2 and results["weekly"].dreams_applied == 2
    assert results["daily"].dream_tokens_in == 14 * 100
    assert all(g == "correct" for g in results["none"].grades)
    assert results["empty"].notes == 0
    table = run.render_table(list(results.values()), "fake", 14)
    assert "| daily | 100% |" in table and "| empty |" in table


def test_notes_a_dream_rewrites_keep_the_simulated_date_not_the_real_one(tmp_path):
    memory = Memory(tmp_path / "m")
    memory.save("unchanged", "old", "s", replace=True)
    memory.save("before", "edited", "s", replace=True)
    stamp(memory, "old", 3)
    stamp(memory, "edited", 3)
    before = snapshot(memory)

    memory.save("after", "edited", "s", replace=True)  # a dream's write sets the real time
    memory.save("new note", "merged", "s", replace=True)
    stamp_changed(memory, before, 40)

    modified = {n.topic: n.modified for n in memory.notes()}
    assert modified == {"old": day_date(3), "edited": day_date(40), "merged": day_date(40)}
