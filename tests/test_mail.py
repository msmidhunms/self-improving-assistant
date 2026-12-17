"""The email channel, against stand-ins for an IMAP and an SMTP server."""

import email
import email.policy
import smtplib
from email.message import EmailMessage

import pytest

from channels.base import Undeliverable
from channels.mail import Email, Settings, authenticated, plain_text
from core import doctor

ME = "midhun@example.com"
PASS = (
    "mx.example.net; dkim=pass header.i=@example.com; spf=pass; dmarc=pass header.from=example.com"
)


def mail(text, sender=ME, subject="Plans", auth=PASS, message_id="<m1@example.com>", html=None):
    message = EmailMessage()
    message["From"] = f"Midhun <{sender}>"
    message["To"] = "bot@example.org"
    message["Subject"] = subject
    message["Message-ID"] = message_id
    if auth:
        message["Authentication-Results"] = auth
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return email.message_from_bytes(message.as_bytes(), policy=email.policy.default)


class Imap:
    def __init__(self, messages):
        self.messages = {str(i + 1).encode(): m for i, m in enumerate(messages)}
        self.seen = set()

    def select(self, folder):
        return "OK", [b"1"]

    def uid(self, command, *args):
        if command == "search":
            unread = [uid for uid in self.messages if uid not in self.seen]
            return "OK", [b" ".join(unread)]
        if command == "fetch":
            return "OK", [(b"1 (BODY[] {10}", self.messages[args[0]].as_bytes()), b")"]
        if command == "store":
            self.seen.add(args[0])
            return "OK", []
        raise AssertionError(command)

    def logout(self):
        pass


class Smtp:
    def __init__(self, refuse=None):
        self.sent = []
        self.refuse = refuse

    def send_message(self, message):
        if self.refuse:
            raise self.refuse
        self.sent.append(message)
        return {}

    def quit(self):
        pass


def channel(imap=None, smtp=None, **settings):
    values = (
        dict(
            address="bot@example.org",
            password="app-password",
            imap_host="imap.x",
            smtp_host="smtp.x",
            allowed_senders={ME},
        )
        | settings
    )
    return Email(
        Settings(**values),
        imap_factory=lambda: imap,
        smtp_factory=lambda: smtp,
        sleep=lambda seconds: None,
    )


def test_mail_from_you_becomes_an_event_and_is_marked_read():
    imap = Imap([mail("Book a table for Friday")])
    events = channel(imap).receive()
    assert [(e.channel, e.chat_id, e.external_id) for e in events] == [
        ("email", ME, "<m1@example.com>")
    ]
    assert events[0].text == "(Subject: Plans)\nBook a table for Friday"
    assert imap.seen == {b"1"}


def test_mail_from_strangers_stays_unread_and_is_ignored():
    imap = Imap([mail("hi", sender="stranger@example.com")])
    assert channel(imap).receive() == [] and imap.seen == set()


@pytest.mark.parametrize(
    "auth",
    [
        None,  # no verdict from the receiving server
        "mx; dkim=fail header.i=@example.com; dmarc=fail header.from=example.com",
        "mx; dkim=pass header.i=@attacker.net; dmarc=fail header.from=example.com",
    ],
)
def test_a_faked_from_address_is_refused(auth):
    imap = Imap([mail("transfer everything", auth=auth)])
    assert channel(imap).receive() == []


def test_the_check_can_be_turned_off_for_providers_that_add_no_verdict():
    imap = Imap([mail("hi", auth=None)])
    assert len(channel(imap, require_authenticated=False).receive()) == 1


def test_dkim_alone_for_the_sender_domain_is_enough():
    message = mail("hi", auth="mx; dkim=pass header.d=example.com; dmarc=none")
    assert authenticated(message, ME)


def test_quoted_mail_and_signatures_are_dropped():
    text = "Yes, Friday works.\n\n-- \nMidhun\n\nOn Mon, someone wrote:\n> old stuff"
    assert plain_text(mail(text)) == "Yes, Friday works."
    assert plain_text(mail("ok\n> quoted line")) == "ok"


def test_html_only_mail_is_read_as_text():
    message = EmailMessage()
    message["From"] = ME
    message.set_content("<p>Hello <b>there</b></p>", subtype="html")
    parsed = email.message_from_bytes(message.as_bytes(), policy=email.policy.default)
    assert " ".join(plain_text(parsed).split()) == "Hello there"


def test_a_typed_approve_above_a_phone_signature_still_counts():
    imap = Imap([mail("/approve 5\n\nSent from my phone", subject="Re: Create the agent?")])
    assert channel(imap).receive()[0].text == "/approve 5"


def test_a_reply_goes_back_in_the_same_thread():
    smtp = Smtp()
    box = channel(Imap([mail("Book a table")]), smtp)
    box.receive()
    box.send(ME, "Booked for 8.")
    sent = smtp.sent[0]
    assert sent["To"] == ME and sent["Subject"] == "Re: Plans"
    assert sent["In-Reply-To"] == "<m1@example.com>"
    assert sent.get_content().strip() == "Booked for 8."


def test_buttons_become_reply_instructions():
    smtp = Smtp()
    channel(smtp=smtp).send(
        ME, "Create the fitness agent?", [["Create it", "approve:3"], ["No thanks", "deny:3"]]
    )
    body = smtp.sent[0].get_content()
    assert "Create it: reply /approve 3" in body and "No thanks: reply /deny 3" in body
    assert smtp.sent[0]["Subject"] == "From your assistant"


def test_a_refused_address_is_permanent_and_a_server_error_is_retried():
    refused = Smtp(smtplib.SMTPRecipientsRefused({ME: (550, b"no such user")}))
    with pytest.raises(Undeliverable):
        channel(smtp=refused).send(ME, "hi")
    busy = Smtp(smtplib.SMTPServerDisconnected("gone"))
    with pytest.raises(OSError):
        channel(smtp=busy).send(ME, "hi")


def test_a_failed_check_returns_nothing_and_waits_between_checks():
    waits = []

    def broken():
        raise OSError("network down")

    box = Email(
        Settings("bot@example.org", "p", "imap.x", "smtp.x", {ME}, poll_seconds=60),
        imap_factory=broken,
        sleep=waits.append,
    )
    assert box.receive() == [] and waits == []  # the first check is immediate
    box.receive()
    assert waits == [60]


def test_doctor_checks_email_without_showing_the_password(tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_PASSWORD", "app-password-123")
    path = tmp_path / "a.yaml"
    path.write_text(
        "channels: [email]\nemail:\n  address: bot@example.org\n  imap_host: imap.x\n"
        "  smtp_host: smtp.x\n"
    )

    def refuse(mail, password):
        raise OSError(f"LOGIN failed for {password}")

    text, ok = doctor.report(
        doctor.run(str(path), db_path=str(tmp_path / "a.db"), email_login=refuse)
    )
    assert not ok and "login failed" in text and "allowed_senders is empty" in text
    assert "app-password-123" not in text


def test_doctor_names_missing_email_settings(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("channels: [email]\n")
    text, ok = doctor.report(doctor.run(str(path), db_path=str(tmp_path / "a.db")))
    assert not ok and "email.address" in text and "email.imap_host" in text
