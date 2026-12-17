"""What this app adds to swapkit's chat backends. swapkit tests the backends themselves."""

import io
import json
import os
import subprocess
import urllib.request

import pytest

from core import config, db, timers, vault
from core.__main__ import make_backend
from llm import chat
from llm.base import ToolContext

KEY = "sk-fake-0123456789abcdefABCD"


@pytest.fixture
def ran(monkeypatch):
    """Stand in for the claude and codex commands."""

    class Ran:
        stdout = json.dumps(
            {"result": "hi", "session_id": "s", "usage": {"input_tokens": 5, "output_tokens": 4}}
        )
        stderr, returncode = "", 0

        def __call__(self, command, **kwargs):
            self.command, self.kwargs = command, kwargs
            return subprocess.CompletedProcess(command, self.returncode, self.stdout, self.stderr)

    fake = Ran()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


def serve(monkeypatch, messages):
    """A fake OpenAI-compatible server: returns the messages in order, records each request."""
    requests, replies = [], iter(messages)

    def urlopen(request, timeout):
        requests.append(request)
        return io.BytesIO(json.dumps({"choices": [{"message": next(replies)}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return requests


def tool_call(name, arguments):
    function = {"name": name, "arguments": json.dumps(arguments)}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "c1", "function": function}],
    }


def context(tmp_path, **options):
    return ToolContext(str(tmp_path / "test.db"), "console", "1", 7, **options)


def test_every_backend_in_the_settings_can_be_opened():
    assert set(chat.BACKENDS) == set(config.BACKENDS)
    for name in config.BACKENDS:
        assert make_backend(config.Config(backend=name))


def test_the_settings_pick_the_model():
    def model(backend, *override, **options):
        return make_backend(config.Config(backend=backend, **options), *override).chat.model

    assert model("claude") == "sonnet" and model("claude", model="opus") == "opus"
    assert model("claude", "haiku", model="opus") == "haiku"  # the router's own model
    assert model("codex") is None and model("codex", model="o4-mini") == "o4-mini"
    assert model("openai", model="qwen3") == "qwen3"


def test_the_openai_backend_reads_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://box:1234/v1/")
    monkeypatch.setenv("LLM_MODEL", "qwen3")
    monkeypatch.setenv("LLM_API_KEY", KEY)
    requests = serve(monkeypatch, [{"role": "assistant", "content": "ok"}])
    assert chat.open_backend("openai").run("hi").text == "ok"
    assert requests[0].full_url == "http://box:1234/v1/chat/completions"
    assert requests[0].get_header("Authorization") == f"Bearer {KEY}"
    assert json.loads(requests[0].data)["model"] == "qwen3"


@pytest.mark.parametrize("allowed", [None, ("send_message",)])
def test_the_tool_server_gets_the_run_and_the_prompt_gets_the_time(ran, tmp_path, allowed):
    ctx = context(tmp_path, memory_dir="/m/research", agent="research", allowed=allowed)
    chat.open_backend("claude").run("hi", tools=ctx)
    spec = json.loads(ran.command[ran.command.index("--mcp-config") + 1])
    server = spec["mcpServers"]["assistant"]
    assert server["args"] == ["-m", "tools.server"] and server["env"]["PYTHONPATH"] == chat.ROOT
    assert server["env"]["ASSISTANT_CHAT_ID"] == "1" and server["env"]["ASSISTANT_EVENT_ID"] == "7"
    assert server["env"]["ASSISTANT_AGENT"] == "research"
    assert server["env"]["ASSISTANT_MEMORY_DIR"] == "/m/research"
    assert server["env"].get("ASSISTANT_TOOLS") == (allowed and "send_message")
    assert ran.kwargs["input"].startswith("[Current local time: ")


def test_a_run_without_tools_offers_none(ran, tmp_path):
    for tools in (None, context(tmp_path, allowed=())):
        chat.open_backend("claude").run("hi", tools=tools)
        assert "--mcp-config" not in ran.command


@pytest.mark.parametrize("backend", ["claude", "codex"])
def test_no_key_reaches_the_command_or_an_error(ran, monkeypatch, backend):
    vault.set_secret("ODD_NAME", "not-a-known-shape-7731")
    monkeypatch.setitem(os.environ, "ODD_NAME", "not-a-known-shape-7731")
    monkeypatch.setitem(os.environ, "LLM_API_KEY", KEY)
    ran.stdout, ran.stderr, ran.returncode = "", "failed with not-a-known-shape-7731", 1
    with pytest.raises(RuntimeError, match="failed with") as error:
        chat.open_backend(backend).run("hi")
    assert "7731" not in str(error.value)
    assert "PATH" in ran.kwargs["env"]
    assert not {"ODD_NAME", "LLM_API_KEY"} & set(ran.kwargs["env"])


def test_a_model_behind_an_api_can_set_a_timer(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "test.db")
    requests = serve(
        monkeypatch,
        [
            tool_call("set_followup", {"minutes": 5, "note": "tea"}),
            {"role": "assistant", "content": "Reminder set."},
        ],
    )
    reply = chat.open_backend("openai").run("remind me", tools=context(tmp_path))
    assert reply.text == "Reminder set."
    first, second = (json.loads(r.data) for r in requests)
    names = [t["function"]["name"] for t in first["tools"]]
    assert names[:2] == ["send_message", "set_followup"] and "ctx" not in json.dumps(first["tools"])
    assert second["messages"][-1]["content"] == "timer 1 set"
    assert [r["text"] for r in timers.list_timers(conn, "console", "1")] == ["tea"]


def test_bad_tool_arguments_go_back_to_the_model(monkeypatch, tmp_path):
    db.connect(tmp_path / "test.db").close()
    sorry = {"role": "assistant", "content": "sorry"}
    requests = serve(monkeypatch, [tool_call("set_followup", {"minutes": "soon"}), sorry])
    chat.open_backend("openai").run("hi", tools=context(tmp_path))
    assert json.loads(requests[1].data)["messages"][-1]["content"].startswith("error:")
