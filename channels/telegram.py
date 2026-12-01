"""Telegram Bot API channel: long polling in, sendMessage out."""

import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.request

from channels.base import Undeliverable
from core.events import Event, Source

log = logging.getLogger(__name__)

BUTTON = re.compile(r"(approve|deny):(\d+)")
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
            if "callback_query" in update:
                event = self._button_press(update["callback_query"])
            else:
                event = self._message(update.get("message", {}))
            if event:
                events.append(event)
        return events

    def _message(self, message: dict) -> Event | None:
        text = message.get("text")
        if not text:
            return None
        chat_id = str(message["chat"]["id"])
        if chat_id not in self.allowed:
            log.warning("ignored a message from chat id %s (not allowed)", chat_id)
            return None
        return Event(Source.USER, text, self.name, chat_id, external_id=str(message["message_id"]))

    def _button_press(self, query: dict) -> Event | None:
        """A tap on an Approve or Deny button becomes the matching typed command."""
        chat_id = str(query.get("message", {}).get("chat", {}).get("id"))
        match = BUTTON.fullmatch(query.get("data", ""))
        if chat_id not in self.allowed or not match:
            log.warning("ignored a button press from chat id %s", chat_id)
            return None
        try:
            self.call("answerCallbackQuery", callback_query_id=query["id"])  # stops the spinner
        except (OSError, http.client.HTTPException, ValueError):
            pass
        text = f"/{match[1]} {match[2]}"
        return Event(Source.USER, text, self.name, chat_id, external_id=f"button-{query['id']}")

    def send(self, chat_id: str, text: str, buttons: list[list[str]] | None = None) -> None:
        chunks = [
            text[start : start + MESSAGE_LIMIT] for start in range(0, len(text), MESSAGE_LIMIT)
        ]
        try:
            for number, chunk in enumerate(chunks):
                extra = {}
                if buttons and number == len(chunks) - 1:  # buttons go under the last part
                    keyboard = [[{"text": label, "callback_data": data} for label, data in buttons]]
                    extra = {"reply_markup": {"inline_keyboard": keyboard}}
                self.call("sendMessage", chat_id=chat_id, text=chunk, **extra)
        except urllib.error.HTTPError as error:
            if error.code in (400, 403):  # bad request, or the user blocked the bot
                raise Undeliverable(f"telegram returned {error.code}") from None
            raise
        except http.client.HTTPException as error:
            raise OSError(f"telegram connection broke: {error!r}") from None
