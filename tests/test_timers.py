import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from core import db, timers
from core.events import Event, Source


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def later(**delta):
    return datetime.now(UTC) + timedelta(**delta)


def events(conn):
    return [(r["source"], r["text"]) for r in conn.execute("SELECT * FROM events ORDER BY id")]


def test_followup_fires_once_when_due(conn):
    timers.add_followup(conn, "console", "1", 5, "tea")
    assert timers.fire_due(conn, "console", later(minutes=4)) == 0
    assert timers.fire_due(conn, "telegram", later(minutes=6)) == 0
    assert timers.fire_due(conn, "console", later(minutes=6)) == 1
    assert timers.fire_due(conn, "console", later(minutes=7)) == 0
    assert events(conn) == [("scheduler", "tea")]


def test_schedule_fires_once_after_downtime_and_moves_to_the_next_slot(conn):
    timers.add_schedule(conn, "console", "1", "0 8 * * *", "weather")
    after_three_days = later(days=3)
    assert timers.fire_due(conn, "console", after_three_days) == 1
    (row,) = timers.list_timers(conn, "console", "1")
    due = datetime.strptime(row["due_at"], timers.FORMAT).replace(tzinfo=UTC)
    assert due > after_three_days
    assert due.astimezone().hour == 8


@pytest.mark.parametrize("cron", ["nonsense", "* * * * * *", "99 * * * *"])
def test_bad_cron_is_rejected(conn, cron):
    with pytest.raises(ValueError):
        timers.add_schedule(conn, "console", "1", cron, "x")


def test_retry_does_not_duplicate_and_active_timers_are_capped(conn):
    first = timers.add_followup(conn, "console", "1", 5, "tea", "key")
    assert timers.add_followup(conn, "console", "1", 5, "tea", "key") == first
    for number in range(timers.MAX_ACTIVE - 1):
        timers.add_followup(conn, "console", "1", 5, str(number))
    with pytest.raises(ValueError):
        timers.add_followup(conn, "console", "1", 5, "one too many")


def test_another_chat_cannot_cancel_a_timer(conn):
    timer_id = timers.add_followup(conn, "console", "1", 5, "tea")
    assert not timers.cancel(conn, "console", "2", timer_id)
    assert timers.cancel(conn, "console", "1", timer_id)
    assert timers.list_timers(conn, "console", "1") == []


def test_pending_messages_of_one_chat_are_merged(conn):
    for text, chat in [("a", "1"), ("other", "2"), ("b", "1")]:
        db.add_event(conn, Event(Source.USER, text, "console", chat))
    event = db.claim_next(conn)
    assert event.text == "a\nb"
    assert db.complete(conn, event, ["ok"])
    assert db.recent_turns(conn, "console", "1", 5) == [("a\nb", "ok")]
    assert db.claim_next(conn).text == "other"


def test_database_from_the_previous_version_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = db.SCHEMA.read_text()
    for column in ("batch_id", "dedupe_key"):
        old = "\n".join(line for line in old.splitlines() if not line.strip().startswith(column))
    raw = sqlite3.connect(path)
    raw.executescript(old)
    raw.execute(
        "INSERT INTO events (source, text, channel, chat_id, priority, status)"
        " VALUES ('user', 'before', 'console', '1', 0, 'done')"
    )
    raw.execute(
        "INSERT INTO outbox (event_id, channel, chat_id, text) VALUES (1, 'console', '1', 'yes')"
    )
    raw.commit()
    raw.close()

    conn = db.connect(path)
    assert db.recent_turns(conn, "console", "1", 5) == [("before", "yes")]
    db.queue_reply(conn, "console", "1", "hi", "k")
    db.queue_reply(conn, "console", "1", "hi", "k")
    assert [r["text"] for r in db.pending_replies(conn, "console")] == ["yes", "hi"]
    conn.close()
