import pytest

from core import db, worker
from core.events import Event, Source
from llm.echo import Echo


class Recorder:
    name = "console"

    def __init__(self):
        self.sent = []

    def send(self, chat_id, text):
        self.sent.append((chat_id, text))


class Broken:
    def run(self, prompt, session_id=None):
        raise RuntimeError("model down")


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    db.add_event(connection, Event(Source.USER, "hi", "console", "local"))
    yield connection
    connection.close()


def test_message_is_answered_once(conn):
    channel = Recorder()
    assert worker.run_once(conn, Echo())
    assert not worker.run_once(conn, Echo())
    worker.deliver(conn, channel)
    worker.deliver(conn, channel)
    assert channel.sent == [("local", "echo: hi")]


def test_backend_error_marks_event_failed(conn):
    assert worker.run_once(conn, Broken())
    assert conn.execute("SELECT status FROM events").fetchone()["status"] == "failed"
    assert db.pending_replies(conn, "console") == []
