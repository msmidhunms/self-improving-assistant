import subprocess
import sys
from pathlib import Path

import pytest

from core import db
from core.events import Event, Source, Status

ROOT = Path(__file__).parents[1]


def message(text="hi", source=Source.USER, external_id=None):
    return Event(source, text, "console", "1", external_id=external_id)


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def rows(conn, table):
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY id")]


def test_user_messages_are_claimed_before_scheduled_ones(conn):
    db.add_event(conn, message("timer", Source.SCHEDULER))
    db.add_event(conn, message("first"))
    db.add_event(conn, message("second"))
    claimed = [db.claim_next(conn).text for _ in range(3)]
    assert claimed == ["first", "second", "timer"]
    assert db.claim_next(conn) is None


def test_redelivered_message_is_queued_once(conn):
    assert db.add_event(conn, message(external_id="42")) is not None
    assert db.add_event(conn, message(external_id="42")) is None
    assert len(rows(conn, "events")) == 1


def test_completing_twice_writes_one_reply(conn):
    db.add_event(conn, message())
    event = db.claim_next(conn)
    assert event.status is Status.PROCESSING
    assert db.complete(conn, event, ["hello"])
    assert not db.complete(conn, event, ["hello"])
    assert [r["text"] for r in rows(conn, "outbox")] == ["hello"]


def test_killed_worker_loses_no_events(tmp_path):
    path = tmp_path / "test.db"
    conn = db.connect(path)
    db.add_event(conn, message())
    crash = (
        "import os, signal, sys; from core import db;"
        "db.claim_next(db.connect(sys.argv[1])); os.kill(os.getpid(), signal.SIGKILL)"
    )
    result = subprocess.run([sys.executable, "-c", crash, str(path)], cwd=ROOT)
    assert result.returncode < 0
    assert rows(conn, "events")[0]["status"] == "processing"

    db.recover(conn)
    assert db.claim_next(conn).text == "hi"
    assert len(rows(conn, "events")) == 1


def test_event_that_keeps_crashing_is_marked_failed(conn):
    db.add_event(conn, message())
    for _ in range(db.MAX_ATTEMPTS):
        assert db.claim_next(conn) is not None
        db.recover(conn)
    assert db.claim_next(conn) is None
    assert rows(conn, "events")[0]["status"] == "failed"
