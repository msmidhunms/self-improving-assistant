import json
from datetime import UTC, date, datetime, timedelta

import pytest

from channels.telegram import Telegram
from core import db, registry, worker
from core.events import Event, Source
from core.memory_setup import Memory
from core.sessions import Sessions
from llm.base import Reply
from orchestrator import approvals, spawner
from orchestrator import router as router_module
from orchestrator.router import Router

TODAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Never touch the real spawned/ or memory/ folders."""
    monkeypatch.setattr(registry, "SPAWNED_DIR", tmp_path / "spawned")
    monkeypatch.setattr(spawner, "MEMORY_ROOT", tmp_path / "memory")
    return tmp_path


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "t.db")
    yield connection
    connection.close()


def make(name="gardening", role="Garden journal and watering plans"):
    return spawner.create(name, role, "I grow tomatoes\nand want a plan", TODAY)


# ---- the spawner


def test_a_spawned_agent_is_complete_and_visible_to_the_registry(sandbox):
    folder = make()
    info = registry.load()["gardening"]
    assert info.folder == folder and info.role == "Garden journal and watering plans"
    assert info.tools == tuple(spawner.DEFAULT_TOOLS)
    text = (folder / "instructions.md").read_text()
    assert "# Gardening" in text and "Garden journal" in text and "<" not in text
    origin = Memory(sandbox / "memory" / "gardening").read("origin")
    assert "> I grow tomatoes\n> and want a plan" in origin and "2026-12-02" in origin
    assert "gardening" in registry.active() and "gardening" not in registry.load(
        registry.AGENTS_DIR
    )


@pytest.mark.parametrize(
    "name", ["assistant", "research", "Bad Name", "x", "_hidden", "approve", "a" * 40, "9lives"]
)
def test_unusable_names_are_refused_and_leave_nothing_behind(sandbox, name):
    with pytest.raises(ValueError):
        spawner.create(name, "role", "seed", TODAY)
    assert not (sandbox / "spawned").exists() or list((sandbox / "spawned").iterdir()) == []


def test_a_name_cannot_be_used_twice_and_the_number_of_agents_is_capped(sandbox, monkeypatch):
    make()
    with pytest.raises(ValueError):
        make()
    monkeypatch.setattr(spawner, "MAX_SPAWNED", 1)
    with pytest.raises(ValueError, match="retire"):
        make("cooking", "Meal planning")


def test_a_failure_halfway_leaves_no_half_made_agent(sandbox, monkeypatch):
    monkeypatch.setattr(spawner.json, "dumps", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        make()
    assert list((sandbox / "spawned").iterdir()) == []
    assert "gardening" not in registry.load()


# ---- approvals


def asked(conn, name="gardening", chat="1", now=None):
    db.add_event(conn, Event(Source.USER, "I grow tomatoes", "console", chat))
    event = db.claim_next(conn)
    return event, approvals.propose_spawn(conn, event, {"name": name, "role": "Garden help"}, now)


def command(conn, text, chat="1"):
    event = Event(Source.USER, text, "console", chat)
    return approvals.handle_command(conn, event, TODAY)


def last_reply(conn):
    return [r["text"] for r in db.pending_replies(conn, "console")][-1]


def test_a_proposal_has_buttons_and_asks_for_a_decision(conn):
    _, (text, buttons) = asked(conn)
    assert "gardening" in text and "/approve 1" in text and "30 minutes" in text
    assert buttons == [["Create it", "approve:1"], ["No thanks", "deny:1"]]


def test_nothing_exists_until_the_user_approves(conn):
    asked(conn)
    assert "gardening" not in registry.load()
    assert command(conn, "/approve 1") is True
    assert "Done. gardening now exists" in last_reply(conn)
    assert "gardening" in registry.load()
    assert Memory(spawner.MEMORY_ROOT / "gardening").topics() == ["origin"]


def test_denying_creates_nothing_and_is_remembered(conn):
    asked(conn)
    command(conn, "/deny 1")
    assert "will not create" in last_reply(conn) and "gardening" not in registry.load()
    _, again = asked(conn)  # the same name, proposed again straight away
    assert again is None


def test_only_the_asked_chat_can_answer_and_only_once(conn):
    asked(conn, chat="1")
    command(conn, "/approve 1", chat="2")
    assert "no open request" in last_reply(conn) and "gardening" not in registry.load()
    command(conn, "/approve 1", chat="1")
    command(conn, "/approve 1", chat="1")
    assert "no open request" in last_reply(conn)
    assert len(list((spawner.registry.SPAWNED_DIR).iterdir())) == 1


def test_a_bare_approve_answers_the_one_open_request(conn):
    asked(conn)
    command(conn, "/approve")
    assert "now exists" in last_reply(conn)
    command(conn, "/approve")
    assert "no open request" in last_reply(conn)


def test_silence_means_no(conn):
    start = datetime.now(UTC)
    asked(conn, now=start)
    assert approvals.expire_due(conn, start + timedelta(minutes=29)) == 0
    assert approvals.expire_due(conn, start + timedelta(minutes=31)) == 1
    assert approvals.expire_due(conn, start + timedelta(minutes=32)) == 0
    assert "did not create gardening" in last_reply(conn)
    command(conn, "/approve 1")  # too late
    assert "gardening" not in registry.load() and "no open request" in last_reply(conn)


def test_a_late_tap_is_refused_even_before_the_expiry_job_runs(conn):
    start = datetime.now(UTC) - timedelta(hours=1)
    asked(conn, now=start)
    command(conn, "/approve 1")
    assert "gardening" not in registry.load()


def test_a_second_request_waits_while_one_is_open(conn):
    asked(conn, "gardening")
    _, second = asked(conn, "cooking")
    assert second is None


def test_the_same_message_gets_the_same_request_after_a_retry(conn):
    event, first = asked(conn)
    assert approvals.propose_spawn(conn, event, {"name": "gardening", "role": "x"}) == first
    assert conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 1


def test_a_name_that_already_exists_is_not_proposed(conn):
    _, proposal = asked(conn, "career")
    assert proposal is None


@pytest.mark.parametrize("text", ["approve 1", "/approved 1", "/approve one", "please /approve 1"])
def test_only_exact_commands_are_taken(conn, text):
    assert command(conn, text) is False


def test_a_scheduled_event_cannot_approve_anything(conn):
    asked(conn)
    event = Event(Source.SCHEDULER, "/approve 1", "console", "1")
    assert approvals.handle_command(conn, event, TODAY) is False


# ---- the worker


class Script:
    def __init__(self, plan):
        self.plan, self.runs = plan, []

    def run(self, prompt, session_id=None, tools=None, system=None):
        if system == router_module.SYSTEM:
            return Reply(json.dumps(self.plan), "r", 1, 1)
        self.runs.append(tools.agent)
        return Reply("here is my answer", "s", 1, 1)


def spawn_plan(confidence=0.8):
    return {
        "decision": "spawn",
        "agents": [],
        "confidence": confidence,
        "reason": "new lasting topic",
        "spawn": {"name": "gardening", "role": "Garden journal and watering plans"},
    }


def test_a_spawn_decision_gets_an_answer_and_a_proposal_with_buttons(conn, sandbox):
    backend = Script(spawn_plan())
    db.add_event(conn, Event(Source.USER, "I want to grow tomatoes", "console", "1"))
    worker.run_once(conn, backend, Sessions(memory_root=sandbox / "m"), Router(backend))
    rows = db.pending_replies(conn, "console")
    assert [r["text"][:20] for r in rows] == ["here is my answer", "I could create a new"]
    assert json.loads(rows[1]["buttons"]) == [["Create it", "approve:1"], ["No thanks", "deny:1"]]
    assert rows[0]["buttons"] is None and backend.runs == ["assistant"]


def test_a_low_confidence_spawn_makes_no_proposal(conn, sandbox):
    backend = Script(spawn_plan(0.3))
    db.add_event(conn, Event(Source.USER, "maybe plants?", "console", "1"))
    worker.run_once(conn, backend, Sessions(memory_root=sandbox / "m"), Router(backend))
    assert [r["text"] for r in db.pending_replies(conn, "console")] == ["here is my answer"]


def test_after_approval_the_new_agent_answers_with_its_own_instructions(conn, sandbox):
    backend = Script(spawn_plan())
    db.add_event(conn, Event(Source.USER, "I want to grow tomatoes", "console", "1"))
    sessions = Sessions(memory_root=sandbox / "memory")
    worker.run_once(conn, backend, sessions, Router(backend))
    command(conn, "/approve 1")

    seen = []

    class Spy:
        def run(self, prompt, session_id=None, tools=None, system=None):
            seen.append((tools.agent, system))
            return Reply("ok", "s", 0, 0)

    db.add_event(
        conn, Event(Source.USER, "how often do I water?", "console", "1", agent="gardening")
    )
    worker.run_once(conn, Spy(), sessions)
    agent, system = seen[0]
    assert agent == "gardening" and "# Gardening" in system and "[origin]" in system


# ---- buttons


def test_buttons_reach_the_channel_and_plain_replies_do_not_need_them(conn):
    sent = []

    class Chan:
        name = "console"

        def send(self, chat_id, text, buttons=None):
            sent.append((text, buttons))

    db.queue_reply(conn, "console", "1", "plain")
    db.queue_reply(conn, "console", "1", "ask", buttons=[["Yes", "approve:1"]])
    worker.deliver(conn, Chan())
    assert sent == [("plain", None), ("ask", [["Yes", "approve:1"]])]


def test_telegram_sends_an_inline_keyboard_and_turns_a_tap_into_a_command():
    calls = []

    def call(method, **params):
        calls.append((method, params))
        return [] if method == "getUpdates" else None

    bot = Telegram("token", {"7"})
    bot.call = call
    bot.send("7", "Create it?", buttons=[["Yes", "approve:3"], ["No", "deny:3"]])
    keyboard = calls[-1][1]["reply_markup"]["inline_keyboard"]
    assert keyboard == [
        [{"text": "Yes", "callback_data": "approve:3"}, {"text": "No", "callback_data": "deny:3"}]
    ]

    tap = {
        "update_id": 5,
        "callback_query": {"id": "q1", "data": "approve:3", "message": {"chat": {"id": 7}}},
    }
    bot.call = lambda method, **params: (
        [tap] if method == "getUpdates" else calls.append((method, params))
    )
    (event,) = bot.receive()
    assert (event.text, event.chat_id, event.external_id) == ("/approve 3", "7", "button-q1")
    assert ("answerCallbackQuery", {"callback_query_id": "q1"}) in calls


@pytest.mark.parametrize(
    "tap",
    [
        {"id": "q", "data": "approve:3", "message": {"chat": {"id": 999}}},  # someone else's chat
        {"id": "q", "data": "approve:3; rm -rf", "message": {"chat": {"id": 7}}},
        {"id": "q", "data": "launch:3", "message": {"chat": {"id": 7}}},
        {"id": "q", "data": "approve:3"},
    ],
)
def test_taps_from_strangers_or_with_odd_data_are_ignored(tap):
    bot = Telegram("token", {"7"})
    bot.call = lambda method, **params: [{"update_id": 1, "callback_query": tap}]
    assert bot.receive() == []


def test_a_database_from_before_buttons_is_upgraded(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    old = db.SCHEMA.read_text().replace("    buttons    TEXT,", "")
    raw = sqlite3.connect(path)
    raw.executescript(old)
    raw.close()
    conn = db.connect(path)
    db.queue_reply(conn, "console", "1", "hi", buttons=[["a", "b"]])
    assert json.loads(db.pending_replies(conn, "console")[0]["buttons"]) == [["a", "b"]]
