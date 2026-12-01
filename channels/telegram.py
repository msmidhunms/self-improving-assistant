"""Telegram Bot API channel: long polling in, sendMessage out."""

import http.client
import json
import logging
import time
import urllib.error
import urllib.request

from channels.base import Undeliverable
from core.events import Event, Source

log = logging.getLogger(__name__)

MESSAGE_LIMIT = 4000  # Telegram allows 4096; the margin covers wide characters
POLL_SECONDS = 30


class Telegram:
    name = "telegram"

    def __init__(self, token: str, allowed_chat_ids: set[str]):
        self._base = f"https://api.telegram.org/bot{token}/"
        self.allowed = allowed_chat_ids
        self.home_chats = sorted(allowed_chat_ids)
        self.offset = 0

    def call(self, method: str, **params) -> object:
        request = urllib.request.Request(
            self._base + method,
            data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=POLL_SECONDS + 10) as response:
            return json.load(response)["result"]

    def receive(self) -> list[Event]:
        try:
            # asking for `offset` confirms older updates, so the caller must have
            # stored the previous batch before calling again
            updates = self.call("getUpdates", offset=self.offset, timeout=POLL_SECONDS)
        except (OSError, http.client.HTTPException, ValueError) as error:
            log.warning("telegram poll failed: %s", error)
            time.sleep(5)
            return []
        events = []
        for update in updates:
            self.offset = update["update_id"] + 1
            message = update.get("message", {})
            text = message.get("text")
            if not text:
                continue
            chat_id = str(message["chat"]["id"])
            if chat_id not in self.allowed:
                log.warning("ignored a message from chat id %s (not allowed)", chat_id)
                continue
            events.append(
                Event(
                    Source.USER,
                    text,
                    self.name,
                    chat_id,
                    external_id=str(message["message_id"]),
                )
            )
        return events

    def send(self, chat_id: str, text: str) -> None:
        try:
            for start in range(0, len(text), MESSAGE_LIMIT):
                self.call("sendMessage", chat_id=chat_id, text=text[start : start + MESSAGE_LIMIT])
        except urllib.error.HTTPError as error:
            if error.code in (400, 403):  # bad request, or the user blocked the bot
                raise Undeliverable(f"telegram returned {error.code}") from None
            raise
        except http.client.HTTPException as error:
            raise OSError(f"telegram connection broke: {error!r}") from None
