import pytest

from core import db, worker
from core.events import Event, Source
from core.sessions import Sessions
from llm.base import Reply


class Spy:
    def __init__(self):
        self.calls = []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.calls.append((prompt, session_id))
        return Reply(f"reply {len(self.calls)}", session_id or f"s{len(self.calls)}", 0, 0)


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def say(conn, backend, sessions, text, chat="1", source=Source.USER):
    db.add_event(conn, Event(source, text, "console", chat))
    worker.run_once(conn, backend, sessions)
    return backend.calls[-1]


def test_resumes_inside_the_window_and_starts_fresh_after_it(conn):
    now = [0.0]
    spy, sessions = Spy(), Sessions(window=60, clock=lambda: now[0])
    assert say(conn, spy, sessions, "one") == ("one", None)
    now[0] = 60
    assert say(conn, spy, sessions, "two") == ("two", "s1")
    now[0] = 121
    assert say(conn, spy, sessions, "three") == ("three", None)


def test_restart_carries_over_recent_turns_of_that_chat_only(conn):
    spy = Spy()
    first_run = Sessions()
    say(conn, spy, first_run, "mine")
    say(conn, spy, first_run, "other chat", chat="2")

    prompt, session_id = say(conn, spy, Sessions(), "again")

    assert session_id is None
    assert "User: mine\nAssistant: reply 1" in prompt
    assert prompt.endswith("New message:\nagain")
    assert "other chat" not in prompt


def test_scheduled_events_do_not_touch_the_user_session(conn):
    spy, sessions = Spy(), Sessions()
    say(conn, spy, sessions, "hello")
    prompt, session_id = say(conn, spy, sessions, "digest", source=Source.SCHEDULER)
    assert prompt.endswith("Timer: digest") and session_id is None
    assert say(conn, spy, sessions, "more") == ("more", "s1")
