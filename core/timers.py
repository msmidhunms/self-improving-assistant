"""One-off follow-ups and cron schedules. Cron is in the user's time zone, storage in UTC."""

import sqlite3
from datetime import UTC, datetime, timedelta

from croniter import croniter

from core import clock, vault
from core.events import Source

FORMAT = "%Y-%m-%d %H:%M:%S"
MAX_ACTIVE = 20  # per chat, so a confused model cannot burn the quota with timers
MIN_FOLLOWUP_MINUTES = 1
MIN_SCHEDULE_GAP_MINUTES = 15  # every firing is a model call


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _next_run(cron: str, after: datetime) -> datetime:
    """The next firing after `after`, read as wall-clock time in the user's zone.

    Stepping in wall-clock time keeps "every day at 09:00" at 09:00 across a clock change.
    A time the clocks skip (02:30 on the spring change) fires an hour later, and a time
    that happens twice (02:30 on the autumn change) fires only the first time.
    """
    zone = clock.zone()
    wall = after.astimezone(zone).replace(tzinfo=None)
    firings = croniter(cron, wall)
    while True:
        # fold=0: a repeated time is its first occurrence, a skipped one maps past the jump
        utc = firings.get_next(datetime).replace(tzinfo=zone, fold=0).astimezone(UTC)
        if utc > after.astimezone(UTC):
            return utc


def add_followup(
    conn, channel, chat_id, minutes: float, note: str, dedupe_key=None, agent="assistant"
) -> int:
    if not MIN_FOLLOWUP_MINUTES <= minutes <= 60 * 24 * 366:
        raise ValueError(f"a follow-up is between {MIN_FOLLOWUP_MINUTES} minute and a year away")
    due = _utc_now() + timedelta(minutes=minutes)
    return _add(conn, channel, chat_id, due, None, note, dedupe_key, agent)


def _check_gap(cron: str) -> None:
    """Refuse a schedule that fires too often. Looks at the next 24 firings."""
    firings = croniter(cron, datetime(2026, 1, 1))
    times = [firings.get_next(datetime) for _ in range(24)]
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:], strict=False)]
    if gaps and min(gaps) < MIN_SCHEDULE_GAP_MINUTES:
        raise ValueError(f"a schedule may fire at most every {MIN_SCHEDULE_GAP_MINUTES} minutes")


def add_schedule(
    conn, channel, chat_id, cron: str, instruction: str, dedupe_key=None, agent="assistant"
) -> int:
    if len(cron.split()) != 5 or not croniter.is_valid(cron):
        raise ValueError("cron needs five fields: minute hour day month weekday")
    _check_gap(cron)
    due = _next_run(cron, _utc_now())
    return _add(conn, channel, chat_id, due, cron, instruction, dedupe_key, agent)


def _add(conn, channel, chat_id, due, cron, text, dedupe_key, agent) -> int:
    with conn:
        existing = conn.execute(
            "SELECT id FROM timers WHERE dedupe_key = ?", (dedupe_key,)
        ).fetchone()
        if existing:
            return existing["id"]
        if len(list_timers(conn, channel, chat_id)) >= MAX_ACTIVE:
            raise ValueError(f"limit of {MAX_ACTIVE} active timers reached; cancel one first")
        return conn.execute(
            "INSERT INTO timers (due_at, cron, text, channel, chat_id, dedupe_key, agent)"
            " VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
            (due.strftime(FORMAT), cron, vault.redact(text), channel, chat_id, dedupe_key, agent),
        ).fetchone()["id"]


def list_timers(conn, channel, chat_id) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, due_at, cron, text FROM timers"
        " WHERE status = 'pending' AND channel = ? AND chat_id = ? ORDER BY due_at",
        (channel, chat_id),
    ).fetchall()


def cancel(conn, channel, chat_id, timer_id: int) -> bool:
    with conn:
        return bool(
            conn.execute(
                "DELETE FROM timers WHERE id = ? AND channel = ? AND chat_id = ?"
                " AND status = 'pending'",
                (timer_id, channel, chat_id),
            ).rowcount
        )


def fire_due(conn: sqlite3.Connection, channel: str, now: datetime | None = None) -> int:
    """Turn due timers into inbox events. A schedule missed while down fires once."""
    now = now or _utc_now()
    due = conn.execute(
        "SELECT * FROM timers WHERE status = 'pending' AND channel = ? AND due_at <= ?",
        (channel, now.strftime(FORMAT)),
    ).fetchall()
    fired = 0
    for timer in due:
        if timer["cron"]:
            status, next_due = "pending", _next_run(timer["cron"], now).strftime(FORMAT)
        else:
            status, next_due = "done", timer["due_at"]
        with conn:  # advance the timer and queue its event together
            claimed = conn.execute(
                "UPDATE timers SET status = ?, due_at = ?"
                " WHERE id = ? AND status = 'pending' AND due_at = ?",
                (status, next_due, timer["id"], timer["due_at"]),
            ).rowcount
            if claimed:
                conn.execute(
                    "INSERT INTO events (source, text, channel, chat_id, priority, agent)"
                    " VALUES (?, ?, ?, ?, 1, ?)",
                    (
                        Source.SCHEDULER,
                        vault.redact(timer["text"]),  # a key stored since it was set
                        timer["channel"],
                        timer["chat_id"],
                        timer["agent"],
                    ),
                )
                fired += 1
    return fired
