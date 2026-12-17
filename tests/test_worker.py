import pytest

from channels.base import Undeliverable
from core import db, worker
from core.events import Event, Source
from core.sessions import Sessions
from llm.chat import open_backend


class Recorder:
    name = "console"

    def __init__(self, error=None):
        self.sent = []
        self.error = error

    def send(self, chat_id, text):
        if self.error:
            raise self.error
        self.sent.append((chat_id, text))


class Broken:
    def run(self, prompt, session_id=None, tools=None, system=None):
        raise RuntimeError("model down")


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    db.add_event(connection, Event(Source.USER, "hi", "console", "local"))
    yield connection
    connection.close()


def test_message_is_answered_once(conn):
    channel = Recorder()
    assert worker.run_once(conn, open_backend("echo"), Sessions())
    assert not worker.run_once(conn, open_backend("echo"), Sessions())
    worker.deliver(conn, channel)
    worker.deliver(conn, channel)
    assert channel.sent == [("local", "echo: hi")]


def test_backend_error_marks_event_failed_and_tells_the_user(conn):
    assert worker.run_once(conn, Broken(), Sessions())
    assert conn.execute("SELECT status FROM events").fetchone()["status"] == "failed"
    assert [r["text"] for r in db.pending_replies(conn, "console")] == [worker.FAILURE_REPLY]


def test_temporary_send_failure_is_retried(conn):
    worker.run_once(conn, open_backend("echo"), Sessions())
    worker.deliver(conn, Recorder(OSError("offline")))
    channel = Recorder()
    worker.deliver(conn, channel)
    assert channel.sent == [("local", "echo: hi")]


def test_rejected_reply_is_not_retried(conn):
    worker.run_once(conn, open_backend("echo"), Sessions())
    worker.deliver(conn, Recorder(Undeliverable("blocked")))
    assert db.pending_replies(conn, "console") == []
