"""Slack channel: Socket Mode in, chat.postMessage out.

Socket Mode keeps an outgoing WebSocket open to Slack, so, as with Telegram's long polling,
nothing on this computer has to be reachable from the internet. The bot answers direct
messages, and mentions in a channel it was added to, from the people listed by their Slack
user id; everyone else is ignored. Approve and Deny appear as buttons, which become the
same `/approve N` and `/deny N` commands as a typed reply.

Create the app from docs/slack-manifest.yaml, then put both tokens in the vault.
"""

import logging
import queue
import re

from channels.base import Undeliverable
from core.events import Event, Source

log = logging.getLogger(__name__)

BUTTON = re.compile(r"(approve|deny):(\d+)")
MENTION = re.compile(r"<@[A-Z0-9]+>\s*")
MESSAGE_LIMIT = 3900  # Slack truncates long messages; keep each part readable
WAIT_SECONDS = 1.0
# errors that will not go away by trying again
PERMANENT = {
    "channel_not_found",
    "not_in_channel",
    "is_archived",
    "msg_too_long",
    "no_text",
    "invalid_blocks",
    "user_not_found",
    "account_inactive",
    "invalid_auth",
    "not_authed",
}


class Slack:
    name = "slack"

    def __init__(self, web, socket, allowed_users: set[str]):
        """`web` is a slack_sdk WebClient and `socket` a SocketModeClient (or stand-ins)."""
        self.web = web
        self.socket = socket
        self.allowed = allowed_users
        self.home_chats: list[str] = []
        self._inbox: queue.Queue[Event] = queue.Queue()
        self.bot_user = None

    @classmethod
    def connect(cls, bot_token: str, app_token: str, allowed_users: set[str]) -> "Slack":
        from slack_sdk import WebClient
        from slack_sdk.socket_mode.builtin import SocketModeClient

        web = WebClient(token=bot_token)
        channel = cls(web, SocketModeClient(app_token=app_token, web_client=web), allowed_users)
        channel.start()
        return channel

    def start(self) -> None:
        """Check the token, find each allowed user's direct-message chat, and start listening."""
        self.bot_user = self.web.auth_test()["user_id"]
        for user in sorted(self.allowed):
            try:
                opened = self.web.conversations_open(users=user)
                self.home_chats.append(opened["channel"]["id"])
            except Exception as error:  # a wrong id should not stop the others
                log.warning("cannot open a direct message with %s: %s", user, error)
        self.socket.socket_mode_request_listeners.append(self._on_request)
        self.socket.connect()

    # ---- in

    def _on_request(self, client, request) -> None:
        from slack_sdk.socket_mode.response import SocketModeResponse

        # acknowledge first: Slack resends anything not acknowledged within 3 seconds
        client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id))
        event = self.parse(request.type, request.payload or {})
        if event:
            self._inbox.put(event)

    def parse(self, kind: str, payload: dict) -> Event | None:
        if kind == "events_api":
            return self._message(payload.get("event") or {})
        if kind == "interactive":
            return self._button_press(payload)
        return None

    def _message(self, event: dict) -> Event | None:
        kind = event.get("type")
        if kind not in ("message", "app_mention"):
            return None
        # the bot's own posts, edits, joins and the like carry a subtype or a bot id
        if event.get("subtype") or event.get("bot_id") or event.get("user") == self.bot_user:
            return None
        if kind == "message" and event.get("channel_type") != "im":
            return None  # in channels the bot answers only when mentioned
        user, chat = event.get("user"), event.get("channel")
        if user not in self.allowed:
            log.warning("ignored a Slack message from user %s (not allowed)", user)
            return None
        text = MENTION.sub("", event.get("text") or "").strip()
        if not text or not chat:
            return None
        return Event(Source.USER, text, self.name, chat, external_id=event.get("ts"))

    def _button_press(self, payload: dict) -> Event | None:
        """A click on Approve or Deny becomes the matching typed command."""
        user = (payload.get("user") or {}).get("id")
        chat = (payload.get("channel") or {}).get("id") or (payload.get("container") or {}).get(
            "channel_id"
        )
        actions = payload.get("actions") or []
        match = BUTTON.fullmatch(actions[0].get("value", "")) if actions else None
        if user not in self.allowed or not match or not chat:
            log.warning("ignored a Slack button press from user %s", user)
            return None
        text = f"/{match[1]} {match[2]}"
        return Event(
            Source.USER, text, self.name, chat, external_id=f"button-{actions[0].get('action_ts')}"
        )

    def receive(self) -> list[Event]:
        events = []
        try:
            events.append(self._inbox.get(timeout=WAIT_SECONDS))
            while True:
                events.append(self._inbox.get_nowait())
        except queue.Empty:
            pass
        return events

    # ---- out

    def send(self, chat_id: str, text: str, buttons: list[list[str]] | None = None) -> None:
        from slack_sdk.errors import SlackApiError

        chunks = [text[i : i + MESSAGE_LIMIT] for i in range(0, len(text), MESSAGE_LIMIT)] or [""]
        try:
            for number, chunk in enumerate(chunks):
                extra = {}
                if buttons and number == len(chunks) - 1:  # buttons go under the last part
                    extra["blocks"] = _blocks(chunk, buttons)
                self.web.chat_postMessage(channel=chat_id, text=chunk, **extra)
        except SlackApiError as error:
            code = error.response.get("error", "") if error.response is not None else ""
            if code in PERMANENT:
                raise Undeliverable(f"slack refused the message: {code}") from None
            raise OSError(f"slack failed: {code or error}") from None


def _blocks(text: str, buttons: list[list[str]]) -> list[dict]:
    elements = []
    for index, (label, data) in enumerate(buttons):
        button = {
            "type": "button",
            "text": {"type": "plain_text", "text": label[:75]},
            "value": data,
            "action_id": f"answer-{index}",
        }
        if data.startswith("approve:"):
            button["style"] = "primary"
        elements.append(button)
    return [
        {"type": "section", "text": {"type": "plain_text", "text": text[:3000] or " "}},
        {"type": "actions", "elements": elements},
    ]
