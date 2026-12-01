import io
import json
import urllib.request

import pytest

from core import db, timers
from llm.base import ToolContext
from llm.openai_compat import MAX_TOOL_ROUNDS, OpenAICompat


def serve(monkeypatch, replies):
    """Fake server: returns the given messages in order and records each request body."""
    requests = []

    def urlopen(request, timeout):
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({"choices": [{"message": next(replies)}]}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return requests


def tool_call(name, arguments, call_id="c1"):
    function = {"name": name, "arguments": json.dumps(arguments)}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": call_id, "function": function}],
    }


def test_session_keeps_history_and_sends_no_tools_without_context(monkeypatch):
    requests = serve(monkeypatch, iter([{"role": "assistant", "content": "ok"}] * 2))
    backend = OpenAICompat()
    first = backend.run("one")
    backend.run("two", first.session_id)
    assert [m["role"] for m in requests[1]["messages"]] == ["system", "user", "assistant", "user"]
    assert "tools" not in requests[0]


def test_model_can_set_a_timer(monkeypatch, tmp_path):
    conn = db.connect(tmp_path / "test.db")
    ctx = ToolContext(str(tmp_path / "test.db"), "console", "1", 7)
    replies = iter(
        [
            tool_call("set_followup", {"minutes": 5, "note": "tea"}),
            {"role": "assistant", "content": "Reminder set."},
        ]
    )
    requests = serve(monkeypatch, replies)

    reply = OpenAICompat().run("remind me in 5 minutes", tools=ctx)

    assert reply.text == "Reminder set."
    assert [t["function"]["name"] for t in requests[0]["tools"]][:2] == [
        "send_message",
        "set_followup",
    ]
    assert "ctx" not in json.dumps(requests[0]["tools"])
    assert requests[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "timer 1 set",
    }
    assert [r["text"] for r in timers.list_timers(conn, "console", "1")] == ["tea"]


def test_bad_tool_arguments_go_back_to_the_model(monkeypatch, tmp_path):
    db.connect(tmp_path / "test.db").close()
    ctx = ToolContext(str(tmp_path / "test.db"), "console", "1", 7)
    sorry = {"role": "assistant", "content": "sorry"}
    replies = iter([tool_call("set_followup", {"minutes": "soon"}), sorry])
    requests = serve(monkeypatch, replies)
    OpenAICompat().run("hi", tools=ctx)
    assert requests[1]["messages"][-1]["content"].startswith("error:")


def test_endless_tool_calls_stop(monkeypatch, tmp_path):
    db.connect(tmp_path / "test.db").close()
    ctx = ToolContext(str(tmp_path / "test.db"), "console", "1", 7)
    serve(monkeypatch, iter([tool_call("list_timers", {})] * (MAX_TOOL_ROUNDS + 1)))
    with pytest.raises(RuntimeError):
        OpenAICompat().run("hi", tools=ctx)
