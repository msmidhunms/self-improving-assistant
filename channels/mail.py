"""Email channel: IMAP in, SMTP out, for a mailbox that belongs to the assistant.

Give the assistant its own address (a new Gmail or Fastmail account with an app password)
and write to it, or forward mail to it, from your own address. It checks for unread mail
every minute, answers in the same thread, and marks what it read as read.

The sender's address is easy to fake, so by default a message is only accepted when the
receiving server says the sender's domain checked out: DMARC passed, or DKIM passed for
that domain. Mail from anyone not listed is left unread and ignored.
"""

import email
import email.policy
import imaplib
import logging
import re
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

from channels.base import Undeliverable
from core.events import Event, Source

log = logging.getLogger(__name__)

MAX_TEXT = 8000
QUOTE_START = re.compile(r"^(On .+wrote:|-----Original Message-----|From: .+)$", re.MULTILINE)
COMMAND = re.compile(r"(approve|deny):(\d+)")
TYPED_ANSWER = re.compile(r"/(approve|deny)(\s+\d+)?", re.IGNORECASE)
SIGNATURE = re.compile(r"^-- ?$", re.MULTILINE)


@dataclass
class Settings:
    address: str
    password: str
    imap_host: str
    smtp_host: str
    allowed_senders: set[str]
    username: str = ""
    imap_port: int = 993
    smtp_port: int = 465
    folder: str = "INBOX"
    require_authenticated: bool = True
    poll_seconds: int = 60


def authenticated(message, sender: str) -> bool:
    """Did the receiving server verify the sender's domain? Reads its Authentication-Results."""
    domain = sender.rsplit("@", 1)[-1].lower()
    for header in message.get_all("Authentication-Results") or []:
        text = " ".join(str(header).lower().split())
        if re.search(rf"dmarc=pass\b[^;]*header\.from={re.escape(domain)}\b", text):
            return True
        if re.search(rf"dkim=pass\b[^;]*header\.(?:d|i)=@?{re.escape(domain)}\b", text):
            return True
    return False


def plain_text(message) -> str:
    """The message's own words: the plain-text part, without the quoted earlier mail."""
    part = message.get_body(preferencelist=("plain",))
    if part is None:
        html = message.get_body(preferencelist=("html",))
        if html is None:
            return ""
        text = re.sub(r"<[^>]+>", " ", html.get_content())
    else:
        text = part.get_content()
    for marker in (QUOTE_START, SIGNATURE):
        cut = marker.search(text)
        if cut:
            text = text[: cut.start()]
    lines = [line for line in text.splitlines() if not line.lstrip().startswith(">")]
    return "\n".join(lines).strip()[:MAX_TEXT]


class Email:
    name = "email"

    def __init__(self, settings: Settings, imap_factory=None, smtp_factory=None, sleep=time.sleep):
        self.s = settings
        self.allowed = {address.lower() for address in settings.allowed_senders}
        self.home_chats = sorted(self.allowed)
        self._imap_factory = imap_factory or self._imap
        self._smtp_factory = smtp_factory or self._smtp
        self._sleep = sleep
        self._first = True
        self._threads: dict[str, tuple[str, str]] = {}  # sender -> (subject, message id)

    # ---- connections

    def _imap(self):
        connection = imaplib.IMAP4_SSL(
            self.s.imap_host, self.s.imap_port, ssl_context=ssl.create_default_context()
        )
        connection.login(self.s.username or self.s.address, self.s.password)
        return connection

    def _smtp(self):
        context = ssl.create_default_context()
        if self.s.smtp_port == 465:
            connection = smtplib.SMTP_SSL(self.s.smtp_host, 465, context=context, timeout=30)
        else:
            connection = smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=30)
            connection.starttls(context=context)
        connection.login(self.s.username or self.s.address, self.s.password)
        return connection

    def check(self) -> None:
        """Log in to both servers once, so a wrong setting shows at startup."""
        self._imap_factory().logout()
        self._smtp_factory().quit()

    # ---- in

    def receive(self) -> list[Event]:
        if not self._first:
            self._sleep(self.s.poll_seconds)
        self._first = False
        try:
            return self._fetch()
        except (OSError, imaplib.IMAP4.error) as error:
            log.warning("email check failed: %s", error)
            return []

    def _fetch(self) -> list[Event]:
        imap = self._imap_factory()
        events = []
        try:
            imap.select(self.s.folder)
            status, data = imap.uid("search", None, "UNSEEN")
            if status != "OK":
                return []
            for uid in (data[0] or b"").split():
                # BODY.PEEK leaves it unread, so mail that is not for us stays unread
                status, parts = imap.uid("fetch", uid, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if status != "OK" or raw is None:
                    continue
                event = self.parse(email.message_from_bytes(raw, policy=email.policy.default))
                if event:
                    events.append(event)
                    imap.uid("store", uid, "+FLAGS", "(\\Seen)")
        finally:
            try:
                imap.logout()
            except (OSError, imaplib.IMAP4.error):
                pass
        return events

    def parse(self, message) -> Event | None:
        sender = parseaddr(str(message.get("From", "")))[1].lower()
        if sender not in self.allowed:
            log.warning("ignored email from %s (not allowed)", sender or "unknown")
            return None
        if self.s.require_authenticated and not authenticated(message, sender):
            log.warning("ignored email from %s: the sender's domain was not verified", sender)
            return None
        text = plain_text(message)
        first = text.strip().splitlines()[0].strip() if text.strip() else ""
        if TYPED_ANSWER.fullmatch(first):
            text = first  # "/approve 5" above a phone's signature still counts
        subject = " ".join(str(message.get("Subject", "")).split())
        if not text and subject:
            text = subject
        if not text:
            return None
        message_id = str(message.get("Message-ID", "")).strip()
        self._threads[sender] = (subject, message_id)
        if subject and not text.startswith("/") and subject.lower() not in text.lower()[:200]:
            text = f"(Subject: {subject})\n{text}"
        return Event(Source.USER, text, self.name, sender, external_id=message_id or None)

    # ---- out

    def send(self, chat_id: str, text: str, buttons: list[list[str]] | None = None) -> None:
        subject, replying_to = self._threads.get(chat_id, ("", ""))
        message = EmailMessage()
        message["From"] = formataddr(("Assistant", self.s.address))
        message["To"] = chat_id
        if subject:
            message["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        else:
            message["Subject"] = "From your assistant"
        if replying_to:
            message["In-Reply-To"] = replying_to
            message["References"] = replying_to
        message["Message-ID"] = make_msgid(domain=self.s.address.rsplit("@", 1)[-1])
        body = text
        if buttons:
            answers = []
            for label, data in buttons:
                match = COMMAND.fullmatch(data)
                if match:
                    answers.append(f"  {label}: reply /{match[1]} {match[2]}")
            if answers:
                body += "\n\n" + "\n".join(answers)
        message.set_content(body)
        try:
            smtp = self._smtp_factory()
            try:
                refused = smtp.send_message(message)
            finally:
                smtp.quit()
        except smtplib.SMTPRecipientsRefused as error:
            raise Undeliverable(f"the mail server refused {chat_id}") from error
        except smtplib.SMTPAuthenticationError as error:
            raise OSError(f"email login failed: {error.smtp_code}") from None
        except smtplib.SMTPException as error:
            raise OSError(f"email failed: {error}") from None
        if refused:
            raise Undeliverable(f"the mail server refused {', '.join(refused)}")
