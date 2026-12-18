"""The dashboard: its API, and that only this computer's own page can use it."""

import http.client
import json
import re
import shutil
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import db, timers, worker
from core.events import Event, Source
from core.memory_setup import Memory
from core.sessions import Sessions
from llm.chat import open_backend
from web import dashboard


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "PAGES", tmp_path / "pages")
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "digest-2026-12-17.html").write_text("<p>digest</p>")
    (tmp_path / "secret.txt").write_text("not for the web")
    db_path = str(tmp_path / "assistant.db")
    db.connect(db_path).close()
    server = dashboard.make_server(db_path, tmp_path / "memory", "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def call(method, path, body=None, headers=None, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        sent = {"Host": host or f"127.0.0.1:{port}"}
        if method != "GET":
            sent |= {"Content-Type": "application/json", dashboard.HEADER: "1"}
        sent |= headers or {}
        connection.request(method, path, json.dumps(body) if body is not None else None, sent)
        response = connection.getresponse()
        raw = response.read()
        kind = response.getheader("Content-Type", "")
        data = json.loads(raw) if kind.startswith("application/json") else raw.decode()
        return response.status, data, dict(response.getheaders())

    call.db_path = db_path
    call.memory_root = tmp_path / "memory"
    call.port = port
    yield call
    server.shutdown()
    server.server_close()


# ---- who may use it


def test_the_page_loads_and_cannot_be_framed(site):
    status, page, headers = site("GET", "/")
    assert status == 200 and "<title>Assistant</title>" in page
    assert headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_a_request_for_another_host_name_is_refused(site):
    # what a DNS-rebinding page would send: the right address, someone else's name
    status, data, _ = site("GET", "/api/memory", host="evil.example:8765")
    assert status == 403 and "this computer only" in data["error"]


def test_a_change_from_another_site_is_refused(site):
    status, _, _ = site(
        "POST", "/api/chat", {"text": "hi"}, headers={"Origin": "https://evil.example"}
    )
    assert status == 403


def test_a_change_without_the_page_header_is_refused(site):
    status, _, _ = site("POST", "/api/chat", {"text": "hi"}, headers={dashboard.HEADER: ""})
    assert status == 403


def test_a_form_post_is_refused(site):
    status, _, _ = site("POST", "/api/chat", {"text": "hi"}, headers={"Content-Type": "text/plain"})
    assert status == 415


def test_pages_outside_the_digest_folder_are_not_served(site):
    assert site("GET", "/pages/digest-2026-12-17.html")[0] == 200
    assert site("GET", "/digest-2026-12-17.html")[0] == 200
    assert site("GET", "/pages/../secret.txt")[0] == 404
    assert site("GET", "/pages/%2e%2e/secret.txt")[0] == 404


# ---- chat


def test_a_message_goes_through_the_inbox_and_the_reply_comes_back(site):
    assert site("POST", "/api/chat", {"text": "hello from the page"})[0] == 200
    conn = db.connect(site.db_path)
    while worker.run_once(conn, open_backend("echo"), Sessions(), None):
        pass
    _, rows, _ = site("GET", "/api/chat")
    assert [r["from"] for r in rows] == ["you", "assistant"]
    assert "hello from the page" in rows[1]["text"]
    _, newer, _ = site("GET", f"/api/chat?after={rows[-1]['seq']}")
    assert newer == []


def _answer_all(site):
    conn = db.connect(site.db_path)
    while worker.run_once(conn, open_backend("echo"), Sessions(), None):
        pass


def test_a_new_chat_keeps_its_own_history_and_the_first_chat_still_works(site):
    assert site("GET", "/api/chats")[1] == []
    site("POST", "/api/chat", {"text": "an old question"})  # no chat named: the first one
    _, new, _ = site("POST", "/api/chats")
    assert new == {"chat": "web-1"}
    assert site("POST", "/api/chats")[1] == {"chat": "web-1"}  # still unused, so offered again
    site("POST", "/api/chat", {"text": "a fresh start " + "x" * 80, "chat": "web-1"})
    _answer_all(site)
    _, old, _ = site("GET", "/api/chat")
    _, fresh, _ = site("GET", "/api/chat?chat=web-1")
    assert [r["text"] for r in old if r["from"] == "you"] == ["an old question"]
    assert [r["text"] for r in fresh if r["from"] == "you"][0].startswith("a fresh start")
    assert len(fresh) == 2 and "a fresh start" in fresh[1]["text"]
    _, chats, _ = site("GET", "/api/chats")
    assert [c["chat"] for c in chats] == ["web-1", "dashboard"]
    assert chats[1]["title"] == "an old question"
    assert chats[0]["title"].startswith("a fresh start x") and len(chats[0]["title"]) == 60
    assert site("POST", "/api/chats")[1] == {"chat": "web-2"}


def test_reading_one_chat_leaves_the_others_unread(site):
    conn = db.connect(site.db_path)
    for chat in ("dashboard", "web-1"):
        conn.execute(
            "INSERT INTO outbox (channel, chat_id, text) VALUES ('web', ?, 'reminder')", (chat,)
        )
    conn.commit()
    site("GET", "/api/chat?chat=web-1")
    status = dict(conn.execute("SELECT chat_id, status FROM outbox").fetchall())
    assert status == {"dashboard": "pending", "web-1": "done"}


@pytest.mark.parametrize("chat", ["telegram", "web-0", "web-1/../x", "WEB-1", "web-" + "1" * 10])
def test_an_unknown_chat_is_refused(site, chat):
    assert site("GET", f"/api/chat?chat={chat}")[0] == 400
    assert site("GET", f"/api/state?chat={chat}")[0] == 400
    assert site("POST", "/api/chat", {"text": "hi", "chat": chat})[0] == 400
    assert db.connect(site.db_path).execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0


def test_the_state_says_whether_the_assistant_is_on_it(site):
    assert site("GET", "/api/state?chat=web-1")[1] == {"state": "idle", "tool": None}
    site("POST", "/api/chat", {"text": "remind me", "chat": "web-1"})
    assert site("GET", "/api/state?chat=web-1")[1] == {"state": "waiting", "tool": None}
    assert site("GET", "/api/state")[1]["state"] == "idle"  # another chat
    conn = db.connect(site.db_path)
    event = db.claim_next(conn)
    db.log_tool(conn, "assistant", event.id, "set_followup", {}, "ok")
    assert site("GET", "/api/state?chat=web-1")[1] == {"state": "working", "tool": "set_followup"}
    _answer_all(site)
    conn.execute("UPDATE events SET status = 'done'")
    conn.commit()
    assert site("GET", "/api/state?chat=web-1")[1] == {"state": "idle", "tool": None}


def test_a_key_typed_into_the_page_is_never_stored(site):
    key = "sk-ant-api03-" + "x" * 40
    site("POST", "/api/chat", {"text": f"my key is {key}"})
    conn = db.connect(site.db_path)
    stored = [
        r[0] for r in conn.execute("SELECT text FROM events UNION ALL SELECT text FROM outbox")
    ]
    assert stored and all(key not in text for text in stored)


def test_an_empty_or_huge_message_is_refused(site):
    assert site("POST", "/api/chat", {"text": "   "})[0] == 400
    assert site("POST", "/api/chat", {"text": "x" * 9000})[0] == 400


# ---- approvals


def open_request(db_path, channel="telegram", chat_id="42"):
    conn = db.connect(db_path)
    expires = (datetime.now(UTC) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    with conn:
        return conn.execute(
            "INSERT INTO approvals (kind, payload, channel, chat_id, expires_at)"
            " VALUES ('profile', ?, ?, ?, ?) RETURNING id",
            (
                json.dumps({"fact": "Prefers short answers", "from": "assistant"}),
                channel,
                chat_id,
                expires,
            ),
        ).fetchone()["id"]


def test_a_request_from_telegram_can_be_answered_on_the_page(site, monkeypatch):
    from orchestrator import broker

    monkeypatch.setattr(broker, "MEMORY_ROOT", site.memory_root)
    request = open_request(site.db_path)
    _, waiting, _ = site("GET", "/api/approvals")
    assert [w["id"] for w in waiting] == [request] and "short answers" in waiting[0]["what"]
    status, result, _ = site("POST", f"/api/approvals/{request}", {"allow": False})
    assert status == 200 and "will not" in result["reply"]
    assert site("GET", "/api/approvals")[1] == []
    told = (
        db.connect(site.db_path)
        .execute("SELECT text FROM outbox WHERE channel = 'telegram' AND chat_id = '42'")
        .fetchall()
    )
    assert told and "answered on the dashboard" in told[0]["text"]


def test_an_answered_request_cannot_be_answered_again(site):
    request = open_request(site.db_path)
    site("POST", f"/api/approvals/{request}", {"allow": False})
    _, again, _ = site("POST", f"/api/approvals/{request}", {"allow": True})
    assert "no open request" in again["reply"]
    assert site("POST", "/api/approvals/999", {"allow": True})[0] == 404
    assert site("POST", f"/api/approvals/{request}", {"allow": "yes"})[0] == 400


# ---- memory


def test_notes_can_be_listed_searched_edited_and_forgotten(site):
    Memory(site.memory_root / "assistant").save(
        "The dog is called Biscuit.", "pets", "dog", replace=True
    )
    _, overview, _ = site("GET", "/api/memory")
    assert {"name": "assistant", "notes": 1}.items() <= next(
        a for a in overview["agents"] if a["name"] == "assistant"
    ).items()
    _, notes, _ = site("GET", "/api/memory/assistant")
    assert notes[0]["name"] == "pets"
    _, hits, _ = site("GET", "/api/memory/assistant?q=dog%20name")
    assert "Biscuit" in hits[0]["text"]
    assert (
        site(
            "PUT",
            "/api/memory/assistant/notes/pets",
            {"content": "The dog is called Pepper.", "summary": "dog"},
        )[0]
        == 200
    )
    assert "Pepper" in Memory(site.memory_root / "assistant").read("pets")
    _, origin, _ = site("GET", "/api/memory/assistant/notes/pets")
    assert origin == []  # the page's own edits are logged under "user", not the agent
    assert site("DELETE", "/api/memory/assistant/notes/pets")[0] == 200
    assert site("DELETE", "/api/memory/assistant/notes/pets")[0] == 404


def test_a_note_edit_follows_the_memory_rules(site):
    key = "sk-ant-api03-" + "y" * 40
    site("PUT", "/api/memory/assistant/notes/keys", {"content": f"key {key}", "summary": "k"})
    assert key not in Memory(site.memory_root / "assistant").read("keys")
    status, data, _ = site("PUT", "/api/memory/assistant/notes/big", {"content": "x" * 9000})
    assert status == 400 and "limit" in data["error"]


def test_unknown_agents_and_bad_names_are_refused(site):
    assert site("GET", "/api/memory/nobody")[0] == 404
    assert site("GET", "/api/memory/../etc")[0] == 404
    assert site("PUT", "/api/memory/assistant/notes/Bad_Name", {"content": "x"})[0] == 404


def test_where_a_note_came_from_shows_the_message_that_led_to_it(site):
    Memory(site.memory_root / "assistant").save("Dog: Biscuit.", "pets", "dog", replace=True)
    conn = db.connect(site.db_path)
    event = db.add_event(conn, Event(Source.USER, "my dog is Biscuit", "telegram", "42"))
    db.log_tool(conn, "assistant", event, "write_note", {"name": "pets", "content": "..."}, "ok")
    _, origin, _ = site("GET", "/api/memory/assistant/notes/pets")
    assert origin[0]["message"] == "my dog is Biscuit" and origin[0]["tool"] == "write_note"


# ---- jobs and activity


def test_jobs_from_every_chat_are_listed_and_can_be_cancelled(site):
    conn = db.connect(site.db_path)
    first = timers.add_followup(conn, "telegram", "42", 30, "stretch")
    timers.add_schedule(conn, "web", "dashboard", "0 9 * * 1-5", "arXiv check", agent="research")
    _, jobs, _ = site("GET", "/api/jobs")
    assert {j["text"] for j in jobs} == {"stretch", "arXiv check"}
    assert site("DELETE", f"/api/jobs/{first}")[0] == 200
    assert site("DELETE", f"/api/jobs/{first}")[0] == 404
    assert [j["text"] for j in site("GET", "/api/jobs")[1]] == ["arXiv check"]


def test_activity_lists_routing_and_tool_calls(site):
    conn = db.connect(site.db_path)
    event = db.add_event(conn, Event(Source.USER, "new diffusion papers?", "web", "dashboard"))
    db.log_route(
        conn,
        event,
        {
            "decision": "route",
            "proposed": "route",
            "agents": json.dumps(["research"]),
            "confidence": 0.9,
            "reason": "papers",
            "input_tokens": 1,
            "output_tokens": 1,
            "seconds": 1,
        },
    )
    db.log_tool(conn, "research", event, "send_message", {}, "ok")
    _, activity, _ = site("GET", "/api/activity")
    assert activity["routes"][0]["agents"] == ["research"]
    assert activity["tools"][0]["tool"] == "send_message"


# ---- the page's own files

STATIC = Path(dashboard.__file__).parent / "static"


def test_the_page_runs_no_inline_code(site):
    _, page, headers = site("GET", "/")
    policy = headers["Content-Security-Policy"]
    assert "unsafe-inline" not in policy and "unsafe-eval" not in policy
    assert '<script type="module" src="/static/app.js">' in page
    assert "<style" not in page and " style=" not in page and " on" + "click=" not in page


def test_the_page_scripts_and_styles_are_served(site):
    status, body, headers = site("GET", "/static/app.js")
    assert status == 200 and headers["Content-Type"].startswith("text/javascript")
    assert "unsafe-inline" not in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"
    assert site("GET", "/static/app.css")[2]["Content-Type"].startswith("text/css")
    _, _, vendor = site("GET", "/static/vendor/three/three.module.js")
    assert vendor["Cache-Control"] == dashboard.VENDOR_CACHE


@pytest.mark.parametrize(
    "path",
    [
        "/static/../dashboard.py",
        "/static/%2e%2e/dashboard.py",
        "/static/vendor/three/README.md",  # only scripts and styles
        "/static/vendor/three/LICENSE",
        "/static/missing.js",
        "/static/",
    ],
)
def test_nothing_else_is_served_from_the_static_folder(site, path):
    assert site("GET", path)[0] == 404


def test_digest_pages_keep_their_own_styles(site):
    _, _, headers = site("GET", "/pages/digest-2026-12-17.html")
    assert headers["Content-Security-Policy"] == dashboard.DIGEST_POLICY
    assert list(headers).count("Content-Security-Policy") == 1


def test_every_module_the_page_imports_exists():
    for script in STATIC.glob("*.js"):
        for name in re.findall(r'(?:from |import\()"\./([^"]+)"', script.read_text()):
            assert (STATIC / name).is_file(), f"{script.name} imports {name}"


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js to run the page's logic")
def test_the_page_logic_checks_pass():
    check = Path(__file__).parent / "js" / "check_static.mjs"
    result = subprocess.run(["node", str(check)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
