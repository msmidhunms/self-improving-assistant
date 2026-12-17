import json
from datetime import date

import pytest
from swapkit.memory import files
from swapkit.memory.base import NOTE_MAX_CHARS

from core import config, db, dreaming, memory_setup, search, vault, worker
from core.events import Event, Source
from core.memory_setup import Memory, system_prompt
from core.sessions import Sessions
from llm import claude_cli, codex_cli
from llm.base import Reply, ToolContext
from tools import actions


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "mem")


def test_notes_are_written_listed_and_deleted(mem):
    mem.save("vim", "editor", "favourite editor", replace=True)
    mem.save("tea", "food", "drinks\nmostly tea", replace=True)
    assert mem.read("editor") == "vim\n"
    assert mem.index() == (
        "- [editor](notes/editor.md) — favourite editor\n"
        "- [food](notes/food.md) — drinks mostly tea\n"
    )
    mem.save(
        "helix", "editor", "favourite editor", replace=True
    )  # replaces, no duplicate index line
    assert mem.index().count("[editor]") == 1
    mem.delete("food")
    assert mem.topics() == ["editor"] and "food" not in mem.index()


@pytest.mark.parametrize("name", ["../x", "a/b", "A", "", "-x", "x" * 65, "x.md"])
def test_bad_note_names_are_rejected(mem, name):
    with pytest.raises(ValueError):
        mem.save("x", name, "s", replace=True)
    assert list(mem.directory.rglob("*.md")) == []


def test_limits(mem, monkeypatch):
    with pytest.raises(ValueError):
        mem.save("x" * (NOTE_MAX_CHARS + 1), "big", "s", replace=True)
    monkeypatch.setattr(files, "MAX_NOTES", 1)
    mem.save("x", "one", "s", replace=True)
    mem.save("y", "one", "s", replace=True)  # replacing is allowed at the limit
    with pytest.raises(ValueError):
        mem.save("x", "two", "s", replace=True)
    with pytest.raises(ValueError):
        mem.read("missing")


def test_system_prompt_has_instructions_and_index(mem, tmp_path):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "instructions.md").write_text("# Bot\nBe kind.")
    assert "(no notes yet)" in system_prompt("bot", mem, tmp_path)
    mem.save("vim", "editor", "favourite editor", replace=True)
    prompt = system_prompt("bot", mem, tmp_path)
    assert prompt.startswith("# Bot\nBe kind.") and "[editor]" in prompt


def test_huge_index_is_cut(mem, tmp_path, monkeypatch):
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "instructions.md").write_text("x")
    monkeypatch.setattr(memory_setup, "INDEX_PROMPT_MAX_CHARS", 50)
    for n in range(5):
        mem.save("x", f"note-{n}", "a summary", replace=True)
    assert "index cut short" in system_prompt("bot", mem, tmp_path)


def test_model_tools_work_on_the_run_memory_only(tmp_path):
    ctx = ToolContext("unused", "console", "1", 1, str(tmp_path / "mem"))
    args = json.dumps({"name": "editor", "content": "vim", "summary": "editor"})
    assert actions.call(ctx, "write_note", args) == "saved"
    assert actions.call(ctx, "read_note", json.dumps({"name": "editor"})) == "vim\n"
    assert actions.call(ctx, "read_note", json.dumps({"name": "../etc"})).startswith("error")
    assert actions.call(ToolContext("u", "c", "1", 1), "read_note", '{"name": "a"}').startswith(
        "error: this run has no memory"
    )


class Spy:
    def __init__(self, text="ok"):
        self.text, self.calls = text, []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.calls.append((tools, system))
        return Reply(self.text, "s", 0, 0)


def test_session_gives_the_backend_instructions_and_memory_location(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.add_event(conn, Event(Source.USER, "hi", "console", "1"))
    spy = Spy()
    sessions = Sessions(memory_root=tmp_path / "memory")
    worker.run_once(conn, spy, sessions)
    tools, system = spy.calls[0]
    assert tools.memory_dir == str(tmp_path / "memory" / "assistant")
    assert "personal assistant" in system and "Your memory" in system


# ---- choosing a backend


@pytest.fixture(params=["files", "sqlite"])
def backend(request):
    memory_setup.configure({"backend": request.param})
    return request.param


def test_the_whole_flow_works_on_every_backend(backend, tmp_path):
    root = tmp_path / "memory"
    ctx = ToolContext("unused", "console", "1", 1, str(root / "assistant"))
    vault.set_secret("ODD", "correct horse battery")

    def call(tool, **args):
        return actions.call(ctx, tool, json.dumps(args))

    call("write_note", name="health", content="Allergic to cashews", summary="allergies")
    call("write_note", name="work", content="Works on robotics", summary="job")
    call("write_note", name="trip", content="Parcel (expires: 2026-12-01)", summary="parcel")
    call("write_note", name="keys", content="pin: correct horse battery", summary="a pin")
    assert "Allergic to cashews" in call("search_notes", query="cashews")
    assert "correct horse" not in call("read_note", name="keys")
    assert call("read_note", name="missing") == "error: no note named missing"
    assert call("delete_note", name="missing") == "error: no note named missing"
    assert Memory(root / "career").topics() == []  # every agent has its own notes

    memory = Memory(root / "assistant")
    assert "[health]" in system_prompt("assistant", memory)
    assert "cashews" in search.recall_block(memory, "which cashews am I allergic to?")
    reply = {
        "write": [{"name": "work", "summary": "job", "content": "pin: correct horse battery"}],
        "delete": [],
    }
    model = Spy(json.dumps(reply))
    report = dreaming.run_due(model, date(2026, 12, 2), 1, root)["assistant"]
    assert report.consolidated and report.expired_lines == 1
    assert memory.topics() == ["health", "keys", "work"]
    assert "correct horse" not in memory.read("work")  # nor can a dream bring a key back
    assert (root / "assistant" / "memory.db").exists() == (backend == "sqlite")
    assert (root / "assistant" / "notes").exists() == (backend == "files")


def test_the_tool_server_is_told_the_backend(backend, tmp_path):
    ctx = ToolContext("a.db", "console", "1", 1, str(tmp_path / "assistant"))
    env = json.loads(claude_cli._mcp_config(ctx))["mcpServers"]["assistant"]["env"]
    assert json.loads(env[memory_setup.ENV])["backend"] == backend
    codex = " ".join(codex_cli._mcp_overrides(ctx))
    assert memory_setup.ENV in codex and backend in codex


def test_an_environment_variable_overrides_the_file(monkeypatch):
    monkeypatch.setenv("SWAPKIT__MEMORY__BACKEND", "sqlite")
    memory_setup.configure({"backend": "files"})
    assert memory_setup.settings()["backend"] == "sqlite"


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("memory: {backend: redis}", "should be one of files, sqlite"),
        ("memory: {backnd: files}", "unknown setting memory.backnd"),
        ("memory: {files: {path: x}}", "unknown setting memory.files.path"),
        ('memory: {files: {directory: "notes"}}', "should contain {root} and {agent}"),
        ("memory: files", "should be a mapping"),
    ],
)
def test_mistakes_in_the_settings_are_named(tmp_path, text, problem):
    path = tmp_path / "assistant.yaml"
    path.write_text(text)
    with pytest.raises(config.ConfigError, match=problem):
        config.load(path)


def test_the_settings_file_init_writes_has_the_defaults(tmp_path):
    path = tmp_path / "assistant.yaml"
    path.write_text(config.template())
    assert config.load(path).memory == memory_setup.DEFAULTS
