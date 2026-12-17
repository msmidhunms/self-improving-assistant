"""The Slack channel, against stand-ins for Slack's Web API and Socket Mode."""

import pytest
from slack_sdk.errors import SlackApiError
from slack_sdk.socket_mode.request import SocketModeRequest
from slack_sdk.web.slack_response import SlackResponse

from channels.base import Undeliverable
from channels.slack import Slack
from core import config, doctor

ME = "U0ME"
BOT = "U0BOT"


def response(data):
    return SlackResponse(
        client=None,
        http_verb="POST",
        api_url="u",
        req_args={},
        data=data,
        headers={},
        status_code=200,
    )


class Web:
    def __init__(self, fail_with=None):
        self.posts = []
        self.fail_with = fail_with

    def auth_test(self):
        return {"user_id": BOT, "user": "assistant", "team": "Home"}

    def conversations_open(self, users):
        return {"channel": {"id": f"D-{users}"}}

    def chat_postMessage(self, **kwargs):  # noqa: N802 - Slack's own name
        if self.fail_with:
            raise SlackApiError("failed", response({"ok": False, "error": self.fail_with}))
        self.posts.append(kwargs)


class Socket:
    def __init__(self):
        self.socket_mode_request_listeners = []
        self.acks = []
        self.connected = False

    def connect(self):
        self.connected = True

    def send_socket_mode_response(self, response):
        self.acks.append(response.envelope_id)

    def deliver(self, kind, payload, envelope="e1"):
        request = SocketModeRequest(type=kind, envelope_id=envelope, payload=payload)
        for listener in self.socket_mode_request_listeners:
            listener(self, request)


@pytest.fixture
def slack():
    channel = Slack(Web(), Socket(), {ME})
    channel.start()
    return channel


def dm(text, user=ME, **extra):
    event = {
        "type": "message",
        "channel_type": "im",
        "channel": "D-1",
        "user": user,
        "text": text,
        "ts": "1700000000.000100",
    } | extra
    return {"event": event}


def test_start_checks_the_token_and_finds_the_home_chat(slack):
    assert slack.socket.connected and slack.bot_user == BOT
    assert slack.home_chats == [f"D-{ME}"]


def test_a_direct_message_from_an_allowed_user_becomes_an_event(slack):
    slack.socket.deliver("events_api", dm("remind me at 6"))
    events = slack.receive()
    assert [(e.text, e.channel, e.chat_id, e.external_id) for e in events] == [
        ("remind me at 6", "slack", "D-1", "1700000000.000100")
    ]
    assert slack.socket.acks == ["e1"]


def test_strangers_bots_and_edits_are_ignored_but_still_acknowledged(slack):
    slack.socket.deliver("events_api", dm("hi", user="U0STRANGER"), "e1")
    slack.socket.deliver("events_api", dm("hi", bot_id="B1"), "e2")
    slack.socket.deliver("events_api", dm("hi", user=BOT), "e3")
    slack.socket.deliver("events_api", dm("hi", subtype="message_changed"), "e4")
    assert slack.receive() == []
    assert slack.socket.acks == ["e1", "e2", "e3", "e4"]  # or Slack would resend them


def test_in_a_channel_only_a_mention_is_answered(slack):
    plain = dm("talking to people")
    plain["event"]["channel_type"] = "channel"
    slack.socket.deliver("events_api", plain)
    mention = {
        "event": {
            "type": "app_mention",
            "channel": "C-1",
            "user": ME,
            "text": f"<@{BOT}> what's on today?",
            "ts": "2.0",
        }
    }
    slack.socket.deliver("events_api", mention, "e2")
    events = slack.receive()
    assert [(e.text, e.chat_id) for e in events] == [("what's on today?", "C-1")]


def test_a_button_click_becomes_an_approve_command(slack):
    click = {
        "type": "block_actions",
        "user": {"id": ME},
        "channel": {"id": "D-1"},
        "actions": [{"value": "approve:7", "action_ts": "3.0"}],
    }
    slack.socket.deliver("interactive", click)
    stranger = click | {"user": {"id": "U0STRANGER"}}
    slack.socket.deliver("interactive", stranger, "e2")
    forged = click | {"actions": [{"value": "approve:7; rm -rf", "action_ts": "4.0"}]}
    slack.socket.deliver("interactive", forged, "e3")
    events = slack.receive()
    assert [e.text for e in events] == ["/approve 7"]


def test_a_reply_with_buttons_shows_them_under_the_text(slack):
    slack.send("D-1", "Create the fitness agent?", [["Create it", "approve:3"], ["No", "deny:3"]])
    post = slack.web.posts[0]
    assert post["channel"] == "D-1" and post["text"] == "Create the fitness agent?"
    buttons = post["blocks"][1]["elements"]
    assert [b["value"] for b in buttons] == ["approve:3", "deny:3"]
    assert buttons[0]["style"] == "primary"


def test_a_long_reply_is_split_with_buttons_on_the_last_part(slack):
    slack.send("D-1", "x" * 8000, [["Allow", "approve:1"]])
    assert len(slack.web.posts) == 3
    assert "blocks" not in slack.web.posts[0] and "blocks" in slack.web.posts[-1]


@pytest.mark.parametrize(
    "code, error", [("channel_not_found", Undeliverable), ("ratelimited", OSError)]
)
def test_failures_are_permanent_or_retried(code, error):
    channel = Slack(Web(fail_with=code), Socket(), {ME})
    with pytest.raises(error):
        channel.send("D-1", "hi")


def test_doctor_checks_slack_without_showing_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1234567890-secret")
    monkeypatch.setenv("SLACK_APP_TOKEN", "not-an-app-token")
    path = tmp_path / "a.yaml"
    path.write_text("channels: [slack]\n")
    checks = doctor.run(str(path), db_path=str(tmp_path / "a.db"), slack_call=lambda t: {})
    text, ok = doctor.report(checks)
    assert not ok and "should start with xapp-" in text and "allowed_users is empty" in text
    assert "xoxb-1234567890-secret" not in text


def test_doctor_passes_a_working_slack_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-1234567890-abc")
    monkeypatch.setenv("SLACK_APP_TOKEN", "xapp-1-abc")
    path = tmp_path / "a.yaml"
    path.write_text('channels: [slack]\nslack:\n  allowed_users: ["U0ME"]\n')
    checks = doctor.run(
        str(path),
        db_path=str(tmp_path / "a.db"),
        slack_call=lambda t: {"user": "assistant", "team": "Home"},
    )
    text, ok = doctor.report(checks)
    assert ok, text
    assert "assistant in Home" in text


def test_several_channels_can_be_configured_at_once(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("channel: telegram\nchannels: [telegram, slack, email, slack]\n")
    assert config.active_channels(config.load(path)) == ["telegram", "slack", "email"]
    path.write_text("channels: [telegram, fax]\n")
    with pytest.raises(config.ConfigError, match="'fax'"):
        config.load(path)


def test_the_channel_flag_takes_several(tmp_path):
    from core import __main__ as app

    args = app.parse_args(["--channel", "telegram,slack"])
    cfg = app.with_flags(config.Config(), args)
    assert config.active_channels(cfg) == ["telegram", "slack"]


def test_the_real_socket_mode_client_has_the_listener_hook():
    from slack_sdk.socket_mode.builtin import SocketModeClient

    client = SocketModeClient(app_token="xapp-1-test")  # does not connect until asked
    assert isinstance(client.socket_mode_request_listeners, list)
    assert callable(client.send_socket_mode_response)


def test_two_channels_each_get_their_own_replies(tmp_path):
    import threading

    from core import __main__ as app
    from core import db, worker
    from core.events import Event, Source
    from core.sessions import Sessions
    from llm.chat import open_backend

    class Fake:
        def __init__(self, name, stop):
            self.name, self.stop, self.sent, self.home_chats = name, stop, [], []
            self.pending = [Event(Source.USER, f"hello from {name}", name, f"{name}-chat")]

        def receive(self):
            events, self.pending = self.pending, []
            if not events:
                self.stop.set()
            return events

        def send(self, chat_id, text, buttons=None):
            self.sent.append((chat_id, text))

    path = str(tmp_path / "a.db")
    stop = threading.Event()
    channels = [Fake("slack", stop), Fake("email", threading.Event())]
    app.receive_loop(path, channels[0], stop)
    channels[1].stop = stop
    stop.clear()
    app.receive_loop(path, channels[1], stop)
    conn = db.connect(path)
    while worker.run_once(conn, open_backend("echo"), Sessions(), None):
        pass
    for channel in channels:
        worker.deliver(conn, channel)
    assert [c for c, _ in channels[0].sent] == ["slack-chat"]
    assert [c for c, _ in channels[1].sent] == ["email-chat"]
    assert "hello from email" in channels[1].sent[0][1]
