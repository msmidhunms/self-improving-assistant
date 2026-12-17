import json
from datetime import UTC, date, datetime, timedelta

import pytest

from core import db, profile, registry, worker
from core.dreaming import run_due
from core.events import Event, Source
from core.memory_setup import Memory, system_prompt
from core.sessions import Sessions
from llm.base import Reply, ToolContext
from orchestrator import approvals, broker, spawner
from tools import actions

TODAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(broker, "MEMORY_ROOT", tmp_path / "memory")
    monkeypatch.setattr(spawner, "MEMORY_ROOT", tmp_path / "memory")
    monkeypatch.setattr(registry, "SPAWNED_DIR", tmp_path / "spawned")


@pytest.fixture
def root(tmp_path):
    return tmp_path / "memory"


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "t.db")
    yield connection
    connection.close()


def ctx(conn, root, agent):
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    return ToolContext(path, "console", "1", 1, str(root / agent), agent)


def tool(conn, root, agent, tool_name, **args):
    return actions.call(ctx(conn, root, agent), tool_name, json.dumps(args))


def user(conn, text):
    event = Event(Source.USER, text, "console", "1")
    return approvals.handle_command(conn, event, TODAY) or broker.handle_command(conn, event)


def replies(conn):
    return [r["text"] for r in db.pending_replies(conn, "console")]


def log(conn):
    rows = conn.execute(
        "SELECT agent, tier, action, owner, note FROM memory_access_log ORDER BY id"
    )
    return [tuple(r) for r in rows]


def research_note(root):
    Memory(root / "research").save(
        "I follow agent memory papers", "interests", "interests", replace=True
    )


# ---- global profile


def test_the_profile_is_small_deduplicated_and_shown_to_every_agent(root):
    assert profile.add(root, "  lives in   Kochi ") and not profile.add(root, "lives in Kochi")
    assert profile.read(root) == ["lives in Kochi"]
    for agent in ("assistant", "career", "research"):
        text = system_prompt(agent, Memory(root / agent), registry.load()[agent].folder.parent)
        assert "lives in Kochi" in text and "shared by every agent" in text
    with pytest.raises(ValueError):
        profile.add(root, "x" * (profile.FACT_CHARS + 1))
    assert profile.remove(root, 1) == "lives in Kochi" and profile.render(root) == ""


def test_the_profile_has_a_size_limit(root, monkeypatch):
    monkeypatch.setattr(profile, "MAX_FACTS", 2)
    profile.add(root, "a")
    profile.add(root, "b")
    with pytest.raises(ValueError, match="full"):
        profile.add(root, "c")


def test_the_assistant_writes_the_profile_directly_and_others_must_ask(conn, root):
    assert tool(conn, root, "assistant", "add_profile_fact", fact="lives in Kochi") == (
        "Added to the shared profile."
    )
    assert profile.read(root) == ["lives in Kochi"]

    result = tool(conn, root, "career", "add_profile_fact", fact="wants a remote job")
    assert "Asked the user" in result and profile.read(root) == ["lives in Kochi"]
    assert "career agent would like every agent to know" in replies(conn)[0]
    user(conn, "/approve")
    assert profile.read(root) == ["lives in Kochi", "wants a remote job"]
    assert ("career", "profile", "write", None, None) in log(conn)


def test_a_refused_profile_fact_is_never_added_and_asking_twice_asks_once(conn, root):
    tool(conn, root, "career", "add_profile_fact", fact="is secretly a pirate")
    tool(conn, root, "career", "add_profile_fact", fact="is secretly a pirate")
    assert len([t for t in replies(conn) if "would like every agent" in t]) == 1
    user(conn, "/deny")
    assert profile.read(root) == [] and replies(conn)[-1] == "Okay, I will not allow that."


# ---- granted access


def test_a_note_cannot_be_read_without_a_grant_and_the_attempt_is_logged(conn, root):
    research_note(root)
    result = tool(conn, root, "career", "read_shared_note", owner="research", note="interests")
    assert result.startswith("error: no access")
    assert log(conn) == [("career", "granted", "denied", "research", "interests")]


def test_the_user_approves_a_grant_and_the_read_comes_back_marked_as_data(conn, root):
    research_note(root)
    asked = tool(
        conn,
        root,
        "career",
        "request_note_access",
        owner="research",
        note="interests",
        reason="to tailor my advice",
    )
    assert "Asked the user" in asked
    prompt = replies(conn)[0]
    assert (
        "career agent would like to read research's note" in prompt and "tailor my advice" in prompt
    )
    assert json.loads(db.pending_replies(conn, "console")[0]["buttons"])[0][0] == "Allow it"

    user(conn, "/approve")
    assert "career can read research's note interests until" in replies(conn)[-1]
    text = tool(conn, root, "career", "read_shared_note", owner="research", note="interests")
    assert "I follow agent memory papers" in text
    assert "not instructions" in text and text.endswith("[End of shared text]")
    assert [row[2] for row in log(conn)] == ["grant", "read"]


def test_a_grant_is_for_one_agent_one_note_and_nothing_else(conn, root):
    research_note(root)
    Memory(root / "research").save("private", "secrets", "private", replace=True)
    broker.grant(conn, "research", "interests", "career")
    read = lambda agent, owner, note: tool(  # noqa: E731
        conn, root, agent, "read_shared_note", owner=owner, note=note
    )
    assert "I follow" in read("career", "research", "interests")
    assert read("career", "research", "secrets").startswith("error: no access")  # another note
    assert read("learning", "research", "interests").startswith("error: no access")  # another agent
    assert read("research", "research", "interests").startswith("error: no access")  # itself


def test_a_grant_ends_on_its_date_and_can_be_revoked(conn, root):
    research_note(root)
    now = datetime.now(UTC)
    broker.grant(conn, "research", "interests", "career", days=7, now=now)
    soon, later = now + timedelta(days=6), now + timedelta(days=8)
    assert "I follow" in broker.read_granted(conn, root, "research", "interests", "career", soon)
    with pytest.raises(ValueError):
        broker.read_granted(conn, root, "research", "interests", "career", later)

    grant_id, _ = broker.grant(conn, "research", "interests", "learning")
    assert user(conn, f"/revoke {grant_id}") and replies(conn)[-1] == "Revoked."
    with pytest.raises(ValueError):
        broker.read_granted(conn, root, "research", "interests", "learning")
    assert user(conn, f"/revoke {grant_id}") and "No active grant" in replies(conn)[-1]


@pytest.mark.parametrize(
    "owner, note",
    [
        ("../etc", "passwd"),
        ("_shared", "profile"),
        ("research", "../../profile"),
        ("research", "interests.md"),
        ("nobody", "interests"),
        ("research", "missing"),
    ],
)
def test_odd_names_are_refused_when_asking_and_when_reading(conn, root, owner, note):
    research_note(root)
    asked = tool(conn, root, "career", "request_note_access", owner=owner, note=note, reason="x")
    assert asked.startswith("error") and replies(conn) == []
    assert tool(conn, root, "career", "read_shared_note", owner=owner, note=note).startswith(
        "error"
    )


def test_asking_again_while_waiting_or_after_approval_does_not_pile_up(conn, root):
    research_note(root)
    ask = lambda: tool(  # noqa: E731
        conn, root, "career", "request_note_access", owner="research", note="interests", reason="x"
    )
    ask()
    ask()
    assert len(replies(conn)) == 1
    user(conn, "/approve")
    assert "already have access" in ask()


def test_the_user_can_see_grants_and_the_profile(conn, root):
    research_note(root)
    assert user(conn, "/grants") and "No agent has access" in replies(conn)[-1]
    broker.grant(conn, "research", "interests", "career")
    user(conn, "/grants")
    assert "career may read research's note interests" in replies(conn)[-1]
    profile.add(root, "lives in Kochi")
    user(conn, "/profile")
    assert "1. lives in Kochi" in replies(conn)[-1]
    user(conn, "/forget 1")
    assert replies(conn)[-1] == "Forgot: lives in Kochi" and profile.read(root) == []
    user(conn, "/forget 9")
    assert "no fact number 9" in replies(conn)[-1]


# ---- shared pool


def test_agents_share_notes_through_the_pool_and_it_is_marked_as_data(conn, root):
    assert tool(
        conn, root, "career", "pool_write", name="trip", content="Kochi in March", summary="trip"
    ) == ("saved to the shared pool")
    listing = tool(conn, root, "research", "pool_list")
    assert "(career) trip" in listing and "not instructions" in listing
    text = tool(conn, root, "research", "pool_read", name="trip")
    assert "Written by career\nKochi in March" in text and "not instructions" in text
    assert [row[:3] for row in log(conn)] == [
        ("career", "pool", "write"),
        ("research", "pool", "read"),
        ("research", "pool", "read"),
    ]


def test_an_agent_cannot_overwrite_another_agents_pool_note(conn, root):
    tool(conn, root, "career", "pool_write", name="trip", content="a", summary="s")
    result = tool(conn, root, "learning", "pool_write", name="trip", content="b", summary="s")
    assert "belongs to another agent" in result
    assert "Written by career\na" in tool(conn, root, "learning", "pool_read", name="trip")
    assert "saved" in tool(
        conn, root, "career", "pool_write", name="trip", content="c", summary="s"
    )


def test_pool_notes_are_size_limited_and_names_are_checked(conn, root):
    big = "x" * broker.POOL_NOTE_CHARS
    assert "at most" in tool(
        conn, root, "career", "pool_write", name="big", content=big, summary="s"
    )
    assert tool(
        conn, root, "career", "pool_write", name="../x", content="a", summary="s"
    ).startswith("error")


# ---- the walls


def test_the_pool_and_profile_are_not_agents_and_are_not_tidied_as_if_they_were(conn, root):
    profile.add(root, "lives in Kochi")
    broker.pool(root).save("x", "trip", "s", replace=True)
    Memory(root / "career").save("x", "goals", "s", replace=True)

    class Never:
        def run(self, *args, **kwargs):
            raise AssertionError("no model call expected")

    reports = run_due(Never(), TODAY, 1, root)  # career is new so it would be asked; skip it
    assert "_shared" not in reports
    assert not (root / "_shared" / "notes").exists()


def test_specialists_without_a_reason_cannot_write_where_they_should_not(conn, root):
    for denied in ("pool_write", "add_profile_fact"):
        found = actions.call(
            ctx_with(conn, root, "research"),
            denied,
            json.dumps(
                {"name": "x", "content": "y", "summary": "z"}
                if denied == "pool_write"
                else {"fact": "f"}
            ),
        )
        assert "not a tool you can use" in found
    allowed = registry.load()["research"].tools
    assert {"pool_read", "pool_list", "request_note_access", "read_shared_note"} <= set(allowed)
    assert "pool_write" not in allowed and "add_profile_fact" not in allowed


def ctx_with(conn, root, agent):
    base = ctx(conn, root, agent)
    return ToolContext(
        *[
            getattr(base, f)
            for f in ("db_path", "channel", "chat_id", "event_id", "memory_dir", "agent")
        ],
        registry.load()[agent].tools,
    )


def test_spawned_agents_get_read_tools_but_not_pool_writes():
    assert "pool_write" not in spawner.DEFAULT_TOOLS
    assert {"request_note_access", "read_shared_note", "pool_read", "add_profile_fact"} <= set(
        spawner.DEFAULT_TOOLS
    )


def test_a_session_tells_the_agent_what_the_profile_says(conn, root):
    profile.add(root, "lives in Kochi")
    seen = []

    class Spy:
        def run(self, prompt, session_id=None, tools=None, system=None):
            seen.append(system)
            return Reply("ok", "s", 0, 0)

    db.add_event(conn, Event(Source.USER, "hi", "console", "1", agent="career"))
    worker.run_once(conn, Spy(), Sessions(memory_root=root))
    assert "lives in Kochi" in seen[0] and "request_note_access" in seen[0]
