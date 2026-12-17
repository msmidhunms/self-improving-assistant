import json
import subprocess
import tomllib

import pytest

from llm import codex_cli
from llm.base import ToolContext
from llm.codex_cli import CodexCLI

EVENTS = [
    {"type": "thread.started", "thread_id": "th-1"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"type": "reasoning", "text": "thinking"}},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "Hello!"}},
    {"type": "turn.completed", "usage": {"input_tokens": 120, "output_tokens": 8}},
]


def jsonl(events) -> str:
    return "WARNING: something harmless\n" + "\n".join(json.dumps(e) for e in events)


def fake_run(monkeypatch, stdout, returncode=0, stderr=""):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_a_new_thread_is_read_only_isolated_and_reads_the_prompt_from_stdin(monkeypatch):
    calls = fake_run(monkeypatch, jsonl(EVENTS))
    reply = CodexCLI("gpt-5-codex").run("--help", system="Be brief.")
    command, kwargs = calls[0]
    assert (reply.text, reply.session_id, reply.input_tokens, reply.output_tokens) == (
        "Hello!",
        "th-1",
        120,
        8,
    )
    assert command[:2] == ["codex", "exec"] and command[-1] == "-"
    assert "--help" not in command and kwargs["input"].endswith("--help")
    assert kwargs["input"].startswith("Be brief.")
    assert command[command.index("--sandbox") + 1] == "read-only"
    for flag in ("--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--json"):
        assert flag in command
    disabled = {command[i + 1] for i, part in enumerate(command) if part == "--disable"}
    assert {"shell_tool", "unified_exec", "browser_use", "computer_use", "plugins"} <= disabled
    assert command[command.index("--model") + 1] == "gpt-5-codex"


def test_a_session_resumes_without_repeating_the_instructions(monkeypatch):
    calls = fake_run(monkeypatch, jsonl(EVENTS))
    CodexCLI().run("and then?", session_id="th-1", system="Be brief.")
    command, kwargs = calls[0]
    assert command[:4] == ["codex", "exec", "resume", "th-1"]
    assert kwargs["input"] == "and then?" and "--model" not in command


def test_the_assistant_tools_are_offered_as_a_valid_mcp_server(monkeypatch):
    calls = fake_run(monkeypatch, jsonl(EVENTS))
    ctx = ToolContext("a.db", "telegram", "42", 7, "/m/research", "research", ("send_message",))
    CodexCLI().run("hi", tools=ctx)
    command, kwargs = calls[0]
    overrides = [command[i + 1] for i, part in enumerate(command) if part == "-c"]
    table = tomllib.loads("\n".join(o for o in overrides if o.startswith("mcp_servers")))
    server = table["mcp_servers"]["assistant"]
    assert server["args"] == ["-m", "tools.server"]
    assert server["env"]["ASSISTANT_CHAT_ID"] == "42"
    assert server["env"]["ASSISTANT_TOOLS"] == "send_message"
    assert server["env"]["ASSISTANT_MEMORY_DIR"] == "/m/research"
    assert "Current local time" in kwargs["input"]


def test_the_environment_carries_no_keys(monkeypatch):
    calls = fake_run(monkeypatch, jsonl(EVENTS))
    monkeypatch.setattr(codex_cli.vault, "clean_env", lambda: {"PATH": "/bin"})
    CodexCLI().run("hi")
    assert calls[0][1]["env"] == {"PATH": "/bin"}


@pytest.mark.parametrize(
    "events, message",
    [
        ([{"type": "turn.failed", "error": {"message": "usage limit reached"}}], "usage limit"),
        ([{"type": "error", "message": "stream disconnected"}], "stream disconnected"),
    ],
)
def test_failures_raise(monkeypatch, events, message):
    fake_run(monkeypatch, jsonl(events), returncode=1)
    with pytest.raises(RuntimeError, match=message):
        CodexCLI().run("hi")


def test_a_crash_without_events_raises_with_stderr(monkeypatch):
    fake_run(monkeypatch, "", returncode=1, stderr="Error: Not logged in. Run `codex login`")
    with pytest.raises(RuntimeError, match="Not logged in"):
        CodexCLI().run("hi")


def test_the_config_picks_codex(tmp_path):
    from core import __main__ as app
    from core import config

    backend = app.make_backend(config.Config(backend="codex", model="o4-mini"))
    assert isinstance(backend, CodexCLI) and backend.model == "o4-mini"
