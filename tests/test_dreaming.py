import json
from datetime import date, timedelta

import pytest
from swapkit.memory.base import NOTE_MAX_CHARS
from swapkit.memory.consolidate import MemoryChanged
from swapkit.memory.files import BACKUPS_KEPT

from core.dreaming import dream, run_due
from core.memory_setup import Memory
from llm.base import Reply

TODAY = date(2026, 12, 2)


class Scripted:
    """A backend that returns the given replies in order and records the prompts."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.prompts.append(prompt)
        text = self.replies.pop(0)
        return Reply(text if isinstance(text, str) else json.dumps(text), "s", 10, 5)


def plan(write=(), delete=()):
    return {
        "write": [dict(zip(("name", "content", "summary"), w, strict=True)) for w in write],
        "delete": list(delete),
    }


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "mem")


def test_expired_lines_go_without_asking_the_model(mem):
    mem.save("Flight on Dec 1 (expires: 2026-12-01)\nHotel booked\n", "trip", "trip", replace=True)
    mem.save("Parcel due (expires: 2026-11-30)\n", "temp", "parcel", replace=True)
    mem.save("Visa (expires: 2026-12-02)\nPassport expires 2030\n", "later", "docs", replace=True)
    backend = Scripted()
    report = dream(mem, backend, TODAY, consolidate=False)
    assert mem.read("trip") == "Hotel booked\n"
    assert mem.topics() == ["later", "trip"]  # "temp" had nothing left
    assert "Visa" in mem.read("later")  # expires today, so still valid
    assert report.expired_lines == 2 and backend.prompts == []


def test_plan_merges_duplicates_and_keeps_a_backup(mem):
    mem.save("Likes vim", "editor", "editor", replace=True)
    mem.save("Likes helix now", "editor-2", "editor", replace=True)
    mem.save("Tea", "food", "drinks", replace=True)
    backend = Scripted(plan([("editor", "Uses helix (switched from vim)", "editor")], ["editor-2"]))

    report = dream(mem, backend, TODAY)

    assert mem.topics() == ["editor", "food"]
    assert mem.read("editor") == "Uses helix (switched from vim)"
    assert (report.notes_before, report.notes_after, report.consolidated) == (3, 2, True)
    assert (report.input_tokens, report.output_tokens) == (10, 5)
    (backup,) = (mem.directory / ".backups").iterdir()
    assert (backup / "notes" / "editor-2.md").read_text() == "Likes helix now\n"
    assert "2026-12-02" in backend.prompts[0] and "Likes vim" in backend.prompts[0]


def test_reply_wrapped_in_text_and_code_fence_is_accepted(mem):
    mem.save("x", "a", "s", replace=True)
    fenced = "Here you go:\n```json\n" + json.dumps(plan([("a", "y", "s")])) + "\n```"
    dream(mem, Scripted(fenced), TODAY)
    assert mem.read("a") == "y"


def test_bad_reply_is_retried_once_with_the_reason(mem):
    mem.save("x", "a", "s", replace=True)
    backend = Scripted("sorry, no", plan([("a", "y", "s")]))
    report = dream(mem, backend, TODAY)
    assert mem.read("a") == "y" and report.consolidated
    assert "rejected" in backend.prompts[1] and len(backend.prompts) == 2


@pytest.mark.parametrize(
    "bad",
    [
        plan(delete=["ghost"]),
        plan([("a", "x", "s")], ["a"]),
        plan([("../evil", "x", "s")]),
        plan([("a", "x" * (NOTE_MAX_CHARS + 1), "s")]),
        {"write": "nope", "delete": []},
        plan(delete=["a", "b"]),  # would empty the memory
    ],
)
def test_unsafe_plans_change_nothing(mem, bad):
    mem.save("keep me", "a", "s", replace=True)
    mem.save("and me", "b", "s", replace=True)
    before = mem.fingerprint()
    report = dream(mem, Scripted(bad, bad), TODAY)
    assert mem.fingerprint() == before
    assert not report.consolidated and report.problem


def test_failed_plan_still_applies_expiry(mem):
    mem.save("old (expires: 2026-01-01)\nnew\n", "a", "s", replace=True)
    report = dream(mem, Scripted("junk", "junk"), TODAY)
    assert mem.read("a") == "new\n" and not report.consolidated and report.expired_lines == 1


def test_everything_expiring_is_allowed(mem):
    mem.save("old (expires: 2026-01-01)\n", "a", "s", replace=True)
    dream(mem, Scripted(), TODAY)
    assert mem.topics() == []


def test_notes_changed_during_the_dream_are_not_overwritten(mem):
    mem.save("x", "a", "s", replace=True)

    class Interrupted:
        def run(self, prompt, session_id=None, tools=None, system=None):
            mem.save("the user just changed this", "a", "s", replace=True)
            return Reply(json.dumps(plan([("a", "y", "s")])), "s", 0, 0)

    report = dream(mem, Interrupted(), TODAY)
    assert mem.read("a") == "the user just changed this\n"
    assert "changed during" in report.problem


def test_apply_rolls_back_when_a_write_fails_halfway(mem):
    mem.save("x", "a", "s", replace=True)
    with pytest.raises(ValueError):
        mem.apply([("b", "new", "s"), ("../c", "x", "s")], ["a"])
    assert mem.topics() == ["a"] and "[b]" not in mem.index()
    with pytest.raises(MemoryChanged):
        mem.apply([], [], expect="stale")


def test_backups_are_pruned(mem):
    mem.save("x", "a", "s", replace=True)
    root = mem.directory / ".backups"
    root.mkdir()
    for day in range(1, 10):
        (root / f"2026-01-0{day}T00-00-00" / "notes").mkdir(parents=True)
    mem.apply([("a", "y", "s")], [])
    assert len(list(root.iterdir())) == BACKUPS_KEPT


def test_run_due_follows_the_schedule_and_skips_unchanged_notes(tmp_path):
    root = tmp_path / "memory"
    mem = Memory(root / "assistant")
    mem.save("x", "a", "s", replace=True)
    backend = Scripted(plan([("a", "y", "s")]), plan([("a", "z", "s")]))

    assert list(run_due(backend, TODAY, 1, root)) == ["assistant"]
    assert run_due(backend, TODAY, 1, root) == {}  # same day
    assert len(backend.prompts) == 1

    run_due(backend, TODAY + timedelta(days=1), 1, root)  # nothing new since: no model call
    assert len(backend.prompts) == 1

    mem.save("new fact", "a", "s", replace=True)
    assert run_due(backend, TODAY + timedelta(days=2), 7, root) == {}  # weekly: too soon
    run_due(backend, TODAY + timedelta(days=8), 7, root)
    assert len(backend.prompts) == 2 and mem.read("a") == "z"


def test_a_crashing_backend_does_not_stop_the_other_agents(tmp_path):
    root = tmp_path / "memory"
    Memory(root / "a").save("x", "n", "s", replace=True)
    Memory(root / "b").save("x", "n", "s", replace=True)

    class Flaky:
        calls = 0

        def run(self, prompt, session_id=None, tools=None, system=None):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("down")
            return Reply(json.dumps(plan()), "s", 0, 0)

    assert list(run_due(Flaky(), TODAY, 1, root)) == ["b"]
