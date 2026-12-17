import http.client
import json
import logging
import os
import stat
import subprocess
import threading

import pytest

from core import db, profile, vault
from core.events import Event, Source
from core.memory_setup import Memory
from llm.base import ToolContext
from tools import actions

KEY = "sk-live-FAKE0123456789abcdefABCDEF"
TOKEN = "123456789:AA" + "FAKE" * 8 + "_"  # the real shape: 35 characters after the colon


# ---- the store


def test_the_vault_file_is_private_and_values_are_never_listed(tmp_path):
    vault.set_secret("MY_API_KEY", f"  {KEY}  ")
    assert vault.names() == ["MY_API_KEY"] and vault.get("MY_API_KEY") == KEY
    path = vault.path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert KEY not in " ".join(vault.names())
    assert list(path.parent.glob(".vault-*")) == []  # no half-written temporary files


def test_keys_can_be_replaced_and_deleted():
    vault.set_secret("MY_API_KEY", "first-value-123")
    vault.set_secret("MY_API_KEY", "second-value-456")
    assert vault.get("MY_API_KEY") == "second-value-456"
    assert vault.delete_secret("MY_API_KEY") and not vault.delete_secret("MY_API_KEY")
    assert vault.names() == []


@pytest.mark.parametrize("name", ["lower", "1ABC", "A", "HAS SPACE", "../X", "A" * 70, ""])
def test_bad_names_are_refused(name):
    with pytest.raises(ValueError):
        vault.set_secret(name, "value-value")


@pytest.mark.parametrize("value", ["", "   ", "x" * (vault.MAX_VALUE_CHARS + 1)])
def test_bad_values_are_refused(value):
    with pytest.raises(ValueError):
        vault.set_secret("MY_KEY", value)
    assert vault.names() == []


# ---- redaction


def test_a_stored_value_is_removed_from_text():
    vault.set_secret("MY_API_KEY", "correct-horse-battery-staple")
    text = vault.redact("the key is correct-horse-battery-staple, ok? correct-horse-battery-staple")
    assert "correct-horse" not in text and text.count(vault.MARKER) == 2


def test_short_values_are_not_blanked_out_of_ordinary_text():
    vault.set_secret("PIN", "1234")
    assert vault.redact("call 1234 times") == "call 1234 times"


@pytest.mark.parametrize(
    "secret",
    [
        KEY,
        "ghp_" + "a" * 36,
        "github_pat_" + "b" * 40,
        "xoxb-1234567890-abcdefghij",
        "AKIAABCDEFGHIJKLMNOP",
        "AIza" + "c" * 35,
        TOKEN,
        "-----BEGIN RSA PRIVATE KEY-----",
        "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4",
        "Bearer abcdefghijklmnopqrstuvwxyz0123",
    ],
)
def test_things_shaped_like_keys_are_removed_even_if_never_stored(secret):
    cleaned = vault.redact(f"here you go: {secret} thanks")
    assert secret not in cleaned and vault.MARKER in cleaned


@pytest.mark.parametrize(
    "text",
    [
        "risk-adjusted-returns-for-the-whole-portfolio-now",
        "task-management-and-deadlines-planning-ahead",
        "Tuesday 14:30, call mum at 9:15",
        "arXiv 2501.01234 on agent memory, see https://arxiv.org/abs/2501.01234",
        "the sk-1 route and the bearer of bad news",
        "₹82,000 take-home, rent ₹24,000",
    ],
)
def test_ordinary_text_is_left_alone(text):
    assert vault.redact(text) == text


# ---- the environment


def test_keys_are_loaded_without_overriding_and_stripped_for_children(monkeypatch):
    vault.set_secret("LLM_API_KEY", KEY)
    vault.set_secret("MY_API_KEY", "another-fake-value-1")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "already-set-by-the-user")
    vault.set_secret("TELEGRAM_BOT_TOKEN", TOKEN)
    loaded = vault.load_into_environment()
    assert sorted(loaded) == ["LLM_API_KEY", "MY_API_KEY"]
    assert os.environ["TELEGRAM_BOT_TOKEN"] == "already-set-by-the-user"
    clean = vault.clean_env()
    assert not {"LLM_API_KEY", "MY_API_KEY", "TELEGRAM_BOT_TOKEN"} & set(clean)
    assert "PATH" in clean
    monkeypatch.delenv("MY_API_KEY")


def test_the_model_subprocess_does_not_inherit_any_key(monkeypatch):
    from llm.chat import open_backend

    monkeypatch.setenv("LLM_API_KEY", KEY)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs["env"])
        out = json.dumps(
            {"result": "hi", "session_id": "s", "usage": {"input_tokens": 1, "output_tokens": 1}}
        )
        return subprocess.CompletedProcess(command, 0, out, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    open_backend("claude").run("hello")
    assert "PATH" in seen and "LLM_API_KEY" not in seen and "TELEGRAM_BOT_TOKEN" not in seen


# ---- the places text is saved or shown


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "t.db")
    yield connection
    connection.close()


def test_a_key_in_a_message_is_not_saved_in_the_inbox_or_the_outbox(conn):
    db.add_event(conn, Event(Source.USER, f"my key is {KEY}", "console", "1"))
    event = db.claim_next(conn)
    db.complete(conn, event, [f"I will remember {KEY}"])
    db.queue_reply(conn, "console", "1", f"also {TOKEN}", "k")
    stored = [
        r[0] for r in conn.execute("SELECT text FROM events UNION ALL SELECT text FROM outbox")
    ]
    assert all(KEY not in t and TOKEN not in t for t in stored) and len(stored) == 3


def test_notes_summaries_and_profile_facts_are_cleaned(tmp_path):
    memory = Memory(tmp_path / "m" / "career")
    memory.save(f"my key: {KEY}", "keys", f"holds {KEY}", replace=True)
    assert KEY not in memory.read("keys") and KEY not in memory.index()
    profile.add(tmp_path / "m", f"the token is {TOKEN}")
    assert TOKEN not in " ".join(profile.read(tmp_path / "m"))


def test_a_key_that_was_already_in_a_note_is_hidden_when_the_note_is_read(conn, tmp_path):
    memory = Memory(tmp_path / "m" / "career")
    memory.save("placeholder", "keys", "k", replace=True)
    (memory.directory / "notes" / "keys.md").write_text(f"old note with {KEY}")  # written before
    ctx = ToolContext(str(tmp_path / "t.db"), "console", "1", 1, str(memory.directory), "career")
    assert KEY not in actions.call(ctx, "read_note", '{"name": "keys"}')


def test_the_audit_log_never_holds_a_key(conn, tmp_path):
    ctx = ToolContext(
        str(tmp_path / "t.db"), "console", "1", 1, str(tmp_path / "m" / "career"), "career"
    )
    actions.call(ctx, "send_message", json.dumps({"text": f"key {KEY}"}))
    row = conn.execute("SELECT args, outcome FROM tool_log").fetchone()
    assert KEY not in row["args"] and KEY not in row["outcome"]


def test_logs_and_tracebacks_are_cleaned(caplog):
    vault.set_secret("MY_API_KEY", "super-secret-value-123")
    log = logging.getLogger("vault-test")
    handler_records = []
    handler = logging.Handler()
    handler.emit = handler_records.append
    handler.addFilter(vault.RedactingFilter())
    log.addHandler(handler)
    try:
        raise RuntimeError("failed with super-secret-value-123")
    except RuntimeError:
        log.exception("oops %s", KEY)
    finally:
        log.removeHandler(handler)
    record = handler_records[0]
    assert KEY not in record.getMessage() and "super-secret-value-123" not in record.exc_text


def test_a_key_pasted_into_chat_is_removed_and_the_user_is_told(tmp_path):
    from core import __main__ as app

    class Channel:
        name = "console"

        def __init__(self, stop):
            self.stop = stop

        def receive(self):
            self.stop.set()
            return [Event(Source.USER, f"remember my key {KEY}", "console", "1")]

    stop = threading.Event()
    path = tmp_path / "chat.db"
    app.receive_loop(str(path), Channel(stop), stop)
    conn = db.connect(path)
    texts = [
        r[0] for r in conn.execute("SELECT text FROM events UNION ALL SELECT text FROM outbox")
    ]
    assert all(KEY not in t for t in texts)
    assert any("Put keys in the vault" in t for t in texts)


# ---- the private page


@pytest.fixture
def page():
    from web import keys

    server = keys.make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def request(method, path, body=None, headers=None, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", port)
        send = {"Host": host or f"127.0.0.1:{port}", **(headers or {})}
        connection.request(method, path, body=body, headers=send)
        reply = connection.getresponse()
        return reply.status, dict(reply.getheaders()), reply.read().decode()

    def sign_in():
        status, headers, _ = request("GET", f"/?token={server.token}")
        assert status == 303
        return {"Cookie": headers["Set-Cookie"].split(";")[0]}

    request.sign_in, request.server, request.port = sign_in, server, port
    yield request
    server.shutdown()


def post(page, path, fields, cookie, **extra):
    from urllib.parse import urlencode

    headers = {"Content-Type": "application/x-www-form-urlencoded", **cookie, **extra}
    return page("POST", path, urlencode(fields), headers)


def test_the_page_needs_the_token_and_swaps_it_for_a_cookie(page):
    assert page("GET", "/")[0] == 403
    assert page("GET", "/?token=wrong")[0] == 403
    status, headers, _ = page("GET", f"/?token={page.server.token}")
    assert status == 303 and headers["Location"] == "/"  # the token leaves the address bar
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    assert page("GET", "/", headers=page.sign_in())[0] == 200


def test_another_host_name_is_refused_so_rebinding_cannot_reach_it(page):
    cookie = page.sign_in()
    assert page("GET", "/", headers=cookie, host="evil.example")[0] == 403
    assert page("GET", f"/?token={page.server.token}", host="evil.example:80")[0] == 403


def test_saving_stores_the_key_and_the_value_is_never_sent_back(page):
    cookie = page.sign_in()
    csrf = page.server.csrf
    status, headers, _ = post(
        page, "/save", {"csrf": csrf, "name": "MY_API_KEY", "value": KEY}, cookie
    )
    assert status == 303 and vault.get("MY_API_KEY") == KEY
    status, headers, body = page("GET", headers["Location"], headers=cookie)
    assert status == 200 and "MY_API_KEY" in body and "Saved MY_API_KEY" in body
    everything = body + json.dumps(headers)
    assert KEY not in everything and "FAKE0123" not in everything
    assert (
        headers["Cache-Control"] == "no-store"
        and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    )
    assert 'value="' + KEY not in body


def test_changes_need_the_cookie_the_form_token_and_a_same_origin_request(page):
    cookie, csrf = page.sign_in(), page.server.csrf
    fields = {"csrf": csrf, "name": "MY_API_KEY", "value": KEY}
    assert post(page, "/save", fields, {})[0] == 403  # no cookie
    assert post(page, "/save", {**fields, "csrf": "wrong"}, cookie)[0] == 403
    assert post(page, "/save", fields, cookie, Origin="http://evil.example")[0] == 403
    assert post(page, "/save", fields, cookie, **{"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert vault.names() == []


def test_deleting_and_error_messages_do_not_leak_values(page):
    cookie, csrf = page.sign_in(), page.server.csrf
    post(page, "/save", {"csrf": csrf, "name": "MY_API_KEY", "value": KEY}, cookie)
    status, headers, _ = post(page, "/delete", {"csrf": csrf, "name": "MY_API_KEY"}, cookie)
    assert status == 303 and vault.names() == []
    status, headers, _ = post(
        page, "/save", {"csrf": csrf, "name": "bad name", "value": KEY}, cookie
    )
    _, _, body = page("GET", headers["Location"], headers=cookie)
    assert "Not saved" in body and KEY not in body


def test_oversized_and_unknown_requests_are_refused(page):
    cookie = page.sign_in()
    assert (
        post(
            page, "/save", {"csrf": page.server.csrf, "name": "X" * 2, "value": "v" * 40000}, cookie
        )[0]
        == 413
    )
    assert post(page, "/elsewhere", {"csrf": page.server.csrf}, cookie)[0] == 404
    assert page("GET", "/elsewhere", headers=cookie)[0] == 404


def test_the_page_escapes_names_and_listens_only_on_this_computer(page):
    assert page.server.server_address[0] == "127.0.0.1"
    vault.set_secret("MY_KEY", "value-value-value")
    status, _, body = page("GET", "/", headers=page.sign_in())
    assert "<script" not in body and status == 200
