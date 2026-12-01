import json
import subprocess

import pytest

from llm.claude_cli import ClaudeCLI


def fake_run(monkeypatch, stdout, returncode=0):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return subprocess.CompletedProcess(command, returncode, stdout, "boom")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_parses_reply_and_resumes_session(monkeypatch):
    usage = {"input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4}
    out = json.dumps({"result": "hi", "session_id": "abc", "usage": usage, "is_error": False})
    calls = fake_run(monkeypatch, out)

    reply = ClaudeCLI().run("--help", session_id="abc")

    command, stdin = calls[0]
    assert (reply.text, reply.session_id, reply.input_tokens, reply.output_tokens) == (
        "hi",
        "abc",
        5,
        4,
    )
    assert stdin == "--help" and "--help" not in command
    assert command[-2:] == ["--resume", "abc"]
    assert command[command.index("--tools") + 1] == ""


@pytest.mark.parametrize(
    "stdout, returncode",
    [("not json", 1), (json.dumps({"is_error": True, "result": "limit reached"}), 0)],
)
def test_failures_raise(monkeypatch, stdout, returncode):
    fake_run(monkeypatch, stdout, returncode)
    with pytest.raises(RuntimeError):
        ClaudeCLI().run("hi")
