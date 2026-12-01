import json

import pytest

from core import db, memory, worker
from core.events import Event, Source
from core.memory import Memory, system_prompt
from core.sessions import Sessions
from llm.base import Reply, ToolContext
from tools import actions


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "mem")


def test_notes_are_written_listed_and_deleted(mem):
    mem.write("editor", "vim", "favourite editor")
    mem.write("food", "tea", "drinks\nmostly tea")
    assert mem.read("editor") == "vim"
    assert mem.index() == (
        "- [editor](notes/editor.md) — favourite editor\n"
        "- [food](notes/food.md) — drinks mostly tea\n"
    )
    mem.write("editor", "helix", "favourite editor")  # replaces, no duplicate index line
    assert mem.index().count("[editor]") == 1
    mem.delete("food")
    assert mem.names() == ["editor"] and "food" not in mem.index()


@pytest.mark.parametrize("name", ["../x", "a/b", "A", "", "-x", "x" * 65, "x.md"])
def test_bad_note_names_are_rejected(mem, name):
    with pytest.raises(ValueError):
        mem.write(name, "x", "s")
    assert list(mem.directory.rglob("*.md")) == []


def test_limits(mem, monkeypatch):
    with pytest.raises(ValueError):
        mem.write("big", "x" * (memory.NOTE_MAX_CHARS + 1), "s")
    monkeypatch.setattr(memory, "MAX_NOTES", 1)
    mem.write("one", "x", "s")
    mem.write("one", "y", "s")  # replacing is allowed at the limit
    with pytest.raises(ValueError):
        mem.write("two", "x", "s")
    with pytest.raises(ValueError):
        mem.read("missing")


def test_system_prompt_has_instructions_and_index(mem, tmp_path):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "instructions.md").write_text("# Bot\nBe kind.")
    assert "(no notes yet)" in system_prompt("bot", mem, tmp_path)
    mem.write("editor", "vim", "favourite editor")
    prompt = system_prompt("bot", mem, tmp_path)
    assert prompt.startswith("# Bot\nBe kind.") and "[editor]" in prompt


def test_huge_index_is_cut(mem, tmp_path, monkeypatch):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "instructions.md").write_text("x")
    monkeypatch.setattr(memory, "INDEX_PROMPT_MAX_CHARS", 50)
    for n in range(5):
        mem.write(f"note-{n}", "x", "a summary")
    assert "index cut short" in system_prompt("bot", mem, tmp_path)


def test_model_tools_work_on_the_run_memory_only(tmp_path):
    ctx = ToolContext("unused", "console", "1", 1, str(tmp_path / "mem"))
    args = json.dumps({"name": "editor", "content": "vim", "summary": "editor"})
    assert actions.call(ctx, "write_note", args) == "saved"
    assert actions.call(ctx, "read_note", json.dumps({"name": "editor"})) == "vim"
    assert actions.call(ctx, "read_note", json.dumps({"name": "../etc"})).startswith("error")
    assert actions.call(ToolContext("u", "c", "1", 1), "read_note", '{"name": "a"}').startswith(
        "error: this run has no memory"
    )


class Spy:
    def __init__(self):
        self.calls = []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.calls.append((tools, system))
        return Reply("ok", "s", 0, 0)


def test_session_gives_the_backend_instructions_and_memory_location(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.add_event(conn, Event(Source.USER, "hi", "console", "1"))
    spy = Spy()
    sessions = Sessions(agent="assistant", memory_root=tmp_path / "memory")
    worker.run_once(conn, spy, sessions)
    tools, system = spy.calls[0]
    assert tools.memory_dir == str(tmp_path / "memory" / "assistant")
    assert "personal assistant" in system and "Your memory" in system
