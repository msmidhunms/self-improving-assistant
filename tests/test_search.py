"""Offline search over an agent's notes, the search tool, and recall before answering."""

from datetime import date

from core import search
from core.events import Event, Source
from core.memory_setup import Memory
from evals.retrieval import run as retrieval
from llm.base import ToolContext
from tools import actions


def make_memory(tmp_path, notes: dict[str, str]) -> Memory:
    memory = Memory(tmp_path / "agent")
    for name, content in notes.items():
        memory.save(content, name, content.splitlines()[0][:80], replace=True)
    return memory


def test_search_finds_a_fact_by_meaning_words(tmp_path):
    memory = make_memory(
        tmp_path,
        {
            "pets": "The user's dog is called Biscuit.",
            "food": "The user is allergic to cashews.\nLikes masala dosa.",
            "work": "Works as a senior data scientist.",
        },
    )
    hits = memory.search("What is the dog's name?")
    assert hits[0].topic == "pets" and "Biscuit" in hits[0].text
    assert memory.search("any allergy?")[0].text == "The user is allergic to cashews."


def test_search_returns_nothing_for_an_unrelated_question(tmp_path):
    memory = make_memory(tmp_path, {"pets": "The user's dog is called Biscuit."})
    assert memory.search("quantum chromodynamics lecture") == []
    assert memory.search("   ") == []


def test_an_empty_memory_has_no_hits(tmp_path):
    assert Memory(tmp_path / "none").search("anything") == []


def test_the_newer_of_two_equal_lines_comes_first(tmp_path):
    memory = make_memory(tmp_path, {"home": "The user lives in Kochi."})
    memory.save(memory.read("home"), "home", replace=True, modified=date(2026, 1, 1))
    memory.save("The user lives in Hyderabad.", "house", "moved", replace=True)
    hits = memory.search("Where does the user live?")
    assert "Hyderabad" in hits[0].text and "Kochi" in hits[1].text


def test_a_line_appended_later_counts_as_newer(tmp_path):
    memory = make_memory(tmp_path, {"home": "The user lives in Kochi.\nThe user lives in Pune."})
    assert "Pune" in memory.search("Where does the user live?")[0].text


def test_the_tool_only_searches_the_calling_agent(tmp_path):
    mine = make_memory(tmp_path / "a", {"pets": "Dog: Biscuit."})
    make_memory(tmp_path / "b", {"pets": "Secret dog: Rex."})
    ctx = ToolContext("none.db", "console", "1", 1, str(mine.directory), "a")
    found = actions.search_notes(ctx, "dog")
    assert "Biscuit" in found and "Rex" not in found


def test_recall_block_is_marked_as_records_not_instructions(tmp_path):
    memory = make_memory(tmp_path, {"pets": "The user's dog is called Biscuit."})
    block = search.recall_block(memory, "what is my dog called?")
    assert "not instructions" in block and "Biscuit" in block
    assert search.recall_block(memory, "hello there") == ""
    # one shared word ("call", "called") is not enough to add a line unasked
    assert search.recall_block(memory, "remind me to call the landlord tomorrow") == ""
    assert search.recall_block(None, "dog") == ""


def test_a_user_message_reaches_the_model_with_matching_notes(tmp_path):
    from core.sessions import Sessions
    from llm.base import Reply

    class Recorder:
        def run(self, prompt, session_id=None, tools=None, system=None):
            self.prompt = prompt
            return Reply("ok", "s1", 1, 1)

    sessions = Sessions(memory_root=tmp_path / "memory")
    memory = Memory(tmp_path / "memory" / "assistant")
    memory.save("The user's dog is called Biscuit.", "pets", "dog", replace=True)
    from core import db

    conn = db.connect(tmp_path / "a.db")
    backend = Recorder()
    sessions.run(conn, backend, Event(Source.USER, "what is my dog called?", "console", "1"))
    assert "Biscuit" in backend.prompt and backend.prompt.endswith("what is my dog called?")


def test_retrieval_eval_keeps_its_level():
    result = retrieval.run(days=60, seeds=(7,))
    assert result["recall"]["@3"] >= 0.9
    assert result["by_kind"]["stable"]["@1"] == 1.0


def test_retrieval_eval_compares_the_backends_whatever_the_shell_sets(monkeypatch):
    monkeypatch.setenv("SWAPKIT__MEMORY__BACKEND", "sqlite")
    files = retrieval.run(days=60, seeds=(7,))
    sqlite = retrieval.run(days=60, seeds=(7,), backend="sqlite")
    assert files["recall"]["@3"] >= 0.9 and sqlite["recall"]["@3"] >= 0.85
    assert files["recall"] != sqlite["recall"]  # two searches were measured, not one twice
    report = retrieval.markdown({"files": files, "sqlite": sqlite})
    assert "| `files` | all |" in report and "| `sqlite` | all |" in report
