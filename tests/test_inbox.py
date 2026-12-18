import pytest

from core import db, inbox
from core.events import Event, Source

KEY = "sk-fake-0123456789abcdefABCD"


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def message(text, source=Source.USER):
    return Event(source, text, "console", "1")


def queued(conn):
    return [(r["agent"], r["text"]) for r in conn.execute("SELECT agent, text FROM events")]


def replies(conn):
    return [r["text"] for r in db.pending_replies(conn, "console")]


def test_a_message_is_queued_for_the_assistant(conn):
    inbox.accept(conn, message("hello"))
    assert queued(conn) == [("assistant", "hello")] and replies(conn) == []


def test_a_slash_name_sends_it_to_that_agent_and_an_unknown_one_does_not(conn):
    inbox.accept(conn, message("/research what is new?"))
    inbox.accept(conn, message("/nobody hi"))
    assert queued(conn) == [("research", "what is new?"), ("assistant", "/nobody hi")]


def test_a_pasted_key_is_never_saved_and_the_user_is_told(conn):
    inbox.accept(conn, message(f"my key is {KEY}"))
    [(agent, text)] = queued(conn)
    assert KEY not in text and "my key is" in text
    assert replies(conn) == [inbox.KEY_NOTICE]
    assert KEY not in str([tuple(r) for r in conn.execute("SELECT * FROM events")])


@pytest.mark.parametrize("command", ["/approve", "/deny 3", "/grants", "/revoke 2"])
def test_commands_are_answered_and_never_reach_a_model(conn, command):
    inbox.accept(conn, message(command))
    assert queued(conn) == [] and len(replies(conn)) == 1


def test_only_the_user_can_give_commands(conn):
    inbox.accept(conn, message("/approve", Source.SCHEDULER))
    assert queued(conn) == [("assistant", "/approve")] and replies(conn) == []
