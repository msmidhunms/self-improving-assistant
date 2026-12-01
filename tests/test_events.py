from core.events import Event, Source, Status


def test_new_event_is_pending_and_user_outranks_scheduler():
    user = Event(Source.USER, "hi", "console", "1")
    timer = Event(Source.SCHEDULER, "digest", "console", "1")
    assert user.status is Status.PENDING
    assert user.priority < timer.priority
