import urllib.error

import pytest

from channels.base import Undeliverable
from channels.telegram import MESSAGE_LIMIT, Telegram


def update(update_id, chat_id, text="hi"):
    message = {"message_id": update_id, "chat": {"id": chat_id}, "text": text}
    return {"update_id": update_id, "message": message}


def bot(call):
    channel = Telegram("token", {"7"})
    channel.call = call
    return channel


def test_only_allowed_chats_become_events_and_offset_advances():
    channel = bot(lambda method, **params: [update(1, 7), update(2, 999), {"update_id": 3}])
    events = channel.receive()
    assert [(e.chat_id, e.external_id, e.text) for e in events] == [("7", "1", "hi")]
    assert channel.offset == 4


def test_long_replies_are_split():
    sent = []
    bot(lambda method, **params: sent.append(params["text"])).send("7", "x" * (MESSAGE_LIMIT + 1))
    assert [len(text) for text in sent] == [MESSAGE_LIMIT, 1]


@pytest.mark.parametrize("code, expected", [(403, Undeliverable), (500, OSError)])
def test_send_errors_are_classified(code, expected):
    def call(method, **params):
        raise urllib.error.HTTPError("url", code, "error", None, None)

    with pytest.raises(expected):
        bot(call).send("7", "hi")
