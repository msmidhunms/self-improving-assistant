import io
import json
import urllib.request

from llm.openai_compat import OpenAICompat


def test_session_keeps_history(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append(json.loads(request.data)["messages"])
        body = {"choices": [{"message": {"content": "ok"}}]}
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    backend = OpenAICompat()
    first = backend.run("one")
    backend.run("two", first.session_id)
    assert [m["role"] for m in sent[1]] == ["system", "user", "assistant", "user"]
