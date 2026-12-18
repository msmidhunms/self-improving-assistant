"""The dashboard: chat, approvals, memory and jobs, on this computer only.

Started by `python -m core` (see `web:` in assistant.yaml), in the same process as the
assistant, at http://127.0.0.1:8765/. It is a thin layer over the same code the chat
channels use: a message goes through the inbox, an Allow goes through the approval flow,
and a note edit goes through the agent's memory, so every rule there applies here too.

It is for the person whose computer it runs on. It answers only requests addressed to
this computer by name, a change must come from the page itself (a JSON request with the
page's own header, which another site cannot send without the browser asking first), and
the page cannot be shown inside another site's frame.
"""

import json
import logging
import re
import sqlite3
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import clock, db, inbox, profile, registry, timers
from core.events import Event, Source
from core.memory_setup import Memory
from orchestrator import approvals, broker

log = logging.getLogger(__name__)

CHANNEL = "web"
CHAT = "dashboard"  # the first chat, from before there were several
CHAT_ID = re.compile(r"dashboard|web-[1-9][0-9]{0,8}")
TITLE_CHARS = 60
PAGE = Path(__file__).parent / "dashboard.html"
PAGES = Path(__file__).parent / "pages"  # the research digest pages
STATIC = Path(__file__).parent / "static"  # the page's own scripts, styles and three.js
STATIC_KINDS = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
HEADER = "X-Assistant"  # the page sends it on every change
MAX_BODY = 64 * 1024
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none';"
        " object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
# the digest pages carry their own styles and scripts
DIGEST_POLICY = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline';"
    " frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
VENDOR_CACHE = "max-age=604800"  # three.js changes only when it is replaced by hand
NOTE_ROUTE = re.compile(r"/api/memory/([a-z0-9][a-z0-9-]{0,63})/notes/([a-z0-9][a-z0-9-]{0,63})")
AGENT_ROUTE = re.compile(r"/api/memory/([a-z0-9][a-z0-9-]{0,63})")


class Refused(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


def _time(value: str | None) -> str | None:
    """A stored UTC time shown in the user's zone."""
    if not value:
        return None
    moment = datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return moment.astimezone(clock.zone()).strftime("%Y-%m-%d %H:%M")


def _title(first: str | None) -> str:
    """A chat's name: its first message on one line, cut short."""
    text = " ".join((first or "").split())
    if not text:
        return "New chat"
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1].rstrip() + "…"


def _chat_id(value: object) -> str:
    """The chat a request names, or the first one when it names none."""
    chat = str(value or CHAT)
    if not CHAT_ID.fullmatch(chat):
        raise Refused(HTTPStatus.BAD_REQUEST, "an unknown chat")
    return chat


class Dashboard:
    """What the pages show and change. Each call opens its own connection."""

    def __init__(self, db_path: str, memory_root: Path):
        self.db_path = db_path
        self.memory_root = Path(memory_root)

    def conn(self) -> sqlite3.Connection:
        return db.connect(self.db_path)

    # ---- chat

    # ---- chats

    def chats(self) -> list[dict]:
        """Every conversation on the page, most recent first, titled by its first message."""
        rows = (
            self.conn()
            .execute(
                "SELECT chat_id, MIN(at) AS started, MAX(at) AS last,"
                " (SELECT text FROM events f WHERE f.channel = ? AND f.chat_id = c.chat_id"
                "  AND f.source = 'user' ORDER BY f.id LIMIT 1) AS first"
                " FROM (SELECT chat_id, created_at AS at FROM events"
                "  WHERE channel = ? AND source = 'user'"
                "  UNION ALL SELECT chat_id, created_at FROM outbox WHERE channel = ?) c"
                " GROUP BY chat_id ORDER BY last DESC, chat_id DESC",
                (CHANNEL, CHANNEL, CHANNEL),
            )
            .fetchall()
        )
        return [
            {
                "chat": r["chat_id"],
                "title": _title(r["first"]),
                "started": _time(r["started"]),
                "last": _time(r["last"]),
            }
            for r in rows
            if CHAT_ID.fullmatch(r["chat_id"])
        ]

    def new_chat(self) -> str:
        """A chat id not used yet. It appears in the list once something is said in it."""
        used = (
            self.conn()
            .execute(
                "SELECT chat_id FROM events WHERE channel = ? UNION SELECT chat_id FROM outbox"
                " WHERE channel = ?",
                (CHANNEL, CHANNEL),
            )
            .fetchall()
        )
        numbers = [int(r[0][4:]) for r in used if re.fullmatch(r"web-[1-9][0-9]{0,8}", r[0])]
        return f"web-{max(numbers, default=0) + 1}"

    def state(self, chat: str = CHAT) -> dict:
        """What the assistant is doing about this chat: idle, waiting or working, and the tool."""
        conn = self.conn()
        statuses = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT status FROM events WHERE channel = ? AND chat_id = ?"
                " AND status IN ('pending', 'processing')",
                (CHANNEL, chat),
            )
        }
        tool = conn.execute(
            "SELECT t.tool FROM tool_log t JOIN events e ON e.id = t.event_id"
            " WHERE e.channel = ? AND e.chat_id = ? AND e.status = 'processing'"
            " ORDER BY t.id DESC LIMIT 1",
            (CHANNEL, chat),
        ).fetchone()
        state = "working" if "processing" in statuses else "waiting" if statuses else "idle"
        return {"state": state, "tool": tool[0] if tool and state == "working" else None}

    def chat(self, after: int = 0, chat: str = CHAT) -> list[dict]:
        """One conversation: what was said and what came back, oldest first."""
        conn = self.conn()
        said = conn.execute(
            "SELECT id, text, created_at, status FROM events"
            " WHERE channel = ? AND chat_id = ? AND source = 'user'",
            (CHANNEL, chat),
        ).fetchall()
        answered = conn.execute(
            "SELECT o.id, o.text, o.created_at, o.buttons, e.agent FROM outbox o"
            " LEFT JOIN events e ON e.id = o.event_id WHERE o.channel = ? AND o.chat_id = ?",
            (CHANNEL, chat),
        ).fetchall()
        with conn:  # shown here, so delivered
            conn.execute(
                "UPDATE outbox SET status = 'done'"
                " WHERE channel = ? AND chat_id = ? AND status = 'pending'",
                (CHANNEL, chat),
            )
        rows = [
            {
                "key": f"u{r['id']}",
                "from": "you",
                "text": r["text"],
                "at": r["created_at"],
                "status": r["status"],
                "order": (r["created_at"], 0, r["id"]),
            }
            for r in said
        ] + [
            {
                "key": f"a{r['id']}",
                "from": r["agent"] or "assistant",
                "text": r["text"],
                "at": r["created_at"],
                "buttons": json.loads(r["buttons"] or "null"),
                "order": (r["created_at"], 1, r["id"]),
            }
            for r in answered
        ]
        rows.sort(key=lambda r: r.pop("order"))
        for index, row in enumerate(rows, 1):
            row["seq"] = index
            row["at"] = _time(row["at"])
        return [row for row in rows if row["seq"] > after]

    def send(self, text: str, chat: str = CHAT) -> None:
        text = text.strip()
        if not text:
            raise Refused(HTTPStatus.BAD_REQUEST, "an empty message")
        if len(text) > 8000:
            raise Refused(HTTPStatus.BAD_REQUEST, "a message is at most 8,000 characters")
        inbox.accept(self.conn(), Event(Source.USER, text, CHANNEL, chat))

    # ---- approvals

    def approvals(self) -> list[dict]:
        return [
            {
                "id": row["id"],
                "kind": row["kind"],
                "what": approvals.describe(row),
                "asked_in": row["channel"],
                "asked_at": _time(row["created_at"]),
                "expires_at": _time(row["expires_at"]),
            }
            for row in approvals.pending(self.conn())
        ]

    def answer(self, approval_id: int, allow: bool) -> str:
        """Answer as the user, wherever the request was asked; the reply goes there too."""
        conn = self.conn()
        row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise Refused(HTTPStatus.NOT_FOUND, "no such request")
        reply = approvals.resolve(conn, approval_id, allow, row["channel"], row["chat_id"])
        if row["channel"] != CHANNEL:
            db.queue_reply(
                conn, row["channel"], row["chat_id"], f"(answered on the dashboard) {reply}"
            )
        return reply

    # ---- memory

    def _agent(self, name: str) -> Memory:
        known = (
            set(registry.load()) | {p.name for p in self.memory_root.iterdir() if p.is_dir()}
            if self.memory_root.exists()
            else set(registry.load())
        )
        if name not in known or name.startswith("_"):
            raise Refused(HTTPStatus.NOT_FOUND, f"no agent named {name}")
        return Memory(self.memory_root / name)

    def memory_overview(self) -> dict:
        agents = []
        for name, info in sorted(registry.load().items()):
            folder = self.memory_root / name
            count = len(Memory(folder).topics()) if folder.exists() else 0
            agents.append({"name": name, "role": info.role, "notes": count, "status": info.status})
        return {
            "agents": agents,
            "profile": profile.read(self.memory_root),
            "pool": broker.pool(self.memory_root).topics(),
            "grants": [
                {
                    "id": g["id"],
                    "owner": g["owner"],
                    "note": g["note"],
                    "grantee": g["grantee"],
                    "expires_at": _time(g["expires_at"]),
                }
                for g in broker.active_grants(self.conn())
            ],
        }

    def notes(self, agent: str) -> list[dict]:
        return [
            {
                "name": n.topic,
                "summary": n.summary,
                "modified": str(n.modified),
                "content": n.content,
            }
            for n in self._agent(agent).notes()
        ]

    def search(self, agent: str, query: str) -> list[dict]:
        hits = self._agent(agent).search(query, k=10)
        return [{"note": h.topic, "text": h.text, "score": h.score} for h in hits]

    def origin(self, agent: str, note: str) -> list[dict]:
        """Where a note came from: the agent's writes to it, and the message each answered."""
        self._agent(agent).read(note)  # raises if there is no such note
        rows = (
            self.conn()
            .execute(
                "SELECT t.at, t.tool, t.outcome, e.text AS message, e.source FROM tool_log t"
                " LEFT JOIN events e ON e.id = t.event_id"
                " WHERE t.agent = ? AND t.tool IN ('write_note', 'delete_note')"
                " AND json_valid(t.args) AND json_extract(t.args, '$.name') = ?"
                " ORDER BY t.id DESC LIMIT 20",
                (agent, note),
            )
            .fetchall()
        )
        return [
            {
                "at": _time(r["at"]),
                "tool": r["tool"],
                "outcome": r["outcome"],
                "message": r["message"],
                "source": r["source"],
            }
            for r in rows
        ]

    def save_note(self, agent: str, note: str, content: str, summary: str) -> None:
        try:
            self._agent(agent).save(content, note, summary or content.strip()[:100], replace=True)
        except ValueError as error:
            raise Refused(HTTPStatus.BAD_REQUEST, str(error)) from error
        db.log_tool(
            self.conn(),
            "user",
            None,
            "write_note",
            {"name": note, "agent": agent},
            "ok: edited on the dashboard",
        )

    def delete_note(self, agent: str, note: str) -> None:
        try:
            self._agent(agent).delete(note)
        except ValueError as error:
            raise Refused(HTTPStatus.NOT_FOUND, str(error)) from error
        db.log_tool(
            self.conn(),
            "user",
            None,
            "delete_note",
            {"name": note, "agent": agent},
            "ok: deleted on the dashboard",
        )

    # ---- jobs

    def jobs(self) -> list[dict]:
        rows = (
            self.conn()
            .execute(
                "SELECT id, due_at, cron, text, channel, chat_id, agent FROM timers"
                " WHERE status = 'pending' ORDER BY due_at"
            )
            .fetchall()
        )
        return [
            {
                "id": r["id"],
                "next": _time(r["due_at"]),
                "repeats": r["cron"],
                "text": r["text"],
                "agent": r["agent"],
                "chat": r["channel"],
            }
            for r in rows
        ]

    def cancel_job(self, job_id: int) -> None:
        conn = self.conn()
        row = conn.execute(
            "SELECT channel, chat_id FROM timers WHERE id = ? AND status = 'pending'", (job_id,)
        ).fetchone()
        if row is None or not timers.cancel(conn, row["channel"], row["chat_id"], job_id):
            raise Refused(HTTPStatus.NOT_FOUND, "no such active job")

    # ---- activity

    def activity(self) -> dict:
        conn = self.conn()
        routes = conn.execute(
            "SELECT r.created_at, r.decision, r.agents, r.confidence, r.reason, e.text"
            " FROM routing_log r JOIN events e ON e.id = r.event_id ORDER BY r.id DESC LIMIT 30"
        ).fetchall()
        tools = conn.execute(
            "SELECT at, agent, tool, outcome FROM tool_log ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return {
            "routes": [
                {
                    "at": _time(r["created_at"]),
                    "decision": r["decision"],
                    "agents": json.loads(r["agents"]),
                    "confidence": r["confidence"],
                    "reason": r["reason"],
                    "message": r["text"][:200],
                }
                for r in routes
            ],
            "tools": [
                {
                    "at": _time(r["at"]),
                    "agent": r["agent"],
                    "tool": r["tool"],
                    "outcome": r["outcome"],
                }
                for r in tools
            ],
        }


def make_handler(dashboard: Dashboard, host: str, port: int):
    allowed_hosts = {f"{name}:{port}" for name in LOCAL_HOSTS | {host}}
    allowed_origins = {f"http://{value}" for value in allowed_hosts}

    class Handler(BaseHTTPRequestHandler):
        server_version = "assistant"
        sys_version = ""

        def log_message(self, format, *args):  # noqa: A002 - the base class's name
            log.debug("dashboard: " + format, *args)

        def _send(self, status: HTTPStatus, body: bytes, kind: str, **replace: str) -> None:
            """Send a response; `replace` swaps a security header, such as the page policy."""
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            replace = {name.replace("_", "-"): value for name, value in replace.items()}
            for name, value in (SECURITY_HEADERS | replace).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, value, status: HTTPStatus = HTTPStatus.OK) -> None:
            self._send(status, json.dumps(value).encode(), "application/json")

        def _guard(self, changing: bool) -> None:
            if self.headers.get("Host", "") not in allowed_hosts:
                raise Refused(HTTPStatus.FORBIDDEN, "the dashboard answers this computer only")
            if not changing:
                return
            origin = self.headers.get("Origin")
            if origin is not None and origin not in allowed_origins:
                raise Refused(HTTPStatus.FORBIDDEN, "changes must come from the dashboard")
            if self.headers.get(HEADER) != "1":
                raise Refused(HTTPStatus.FORBIDDEN, "changes must come from the dashboard")
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                raise Refused(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "send JSON")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise Refused(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too large")
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError as error:
                raise Refused(HTTPStatus.BAD_REQUEST, "not valid JSON") from error
            if not isinstance(data, dict):
                raise Refused(HTTPStatus.BAD_REQUEST, "send a JSON object")
            return data

        def _handle(self, method: str) -> None:
            try:
                self._guard(method != "GET")
                url = urlparse(self.path)
                result = self._route(method, url.path, parse_qs(url.query))
                if result is not None:
                    self._json(result)
            except Refused as error:
                self._json({"error": str(error)}, error.status)
            except Exception:
                log.exception("dashboard request failed")
                self._json(
                    {"error": "something went wrong; see the log"}, HTTPStatus.INTERNAL_SERVER_ERROR
                )

        def _route(self, method: str, path: str, query: dict):
            d = dashboard
            if method == "GET" and path == "/":
                self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
                return None
            if method == "GET" and path.startswith("/static/"):
                return self._static(path.removeprefix("/static/"))
            if method == "GET" and path.startswith("/pages/"):
                return self._page(path.removeprefix("/pages/"))
            if method == "GET" and re.fullmatch(r"/digest-[0-9-]+\.html", path):
                return self._page(path.lstrip("/"))  # the links the digest message carries
            if path == "/api/chats":
                if method == "GET":
                    return d.chats()
                if method == "POST":
                    return {"chat": d.new_chat()}
            if path == "/api/chat":
                if method == "GET":
                    chat = _chat_id(query.get("chat", [""])[0])
                    return d.chat(int(query.get("after", ["0"])[0] or 0), chat)
                if method == "POST":
                    body = self._body()
                    d.send(str(body.get("text", "")), _chat_id(body.get("chat")))
                    return {"ok": True}
            if path == "/api/state" and method == "GET":
                return d.state(_chat_id(query.get("chat", [""])[0]))
            if path == "/api/approvals" and method == "GET":
                return d.approvals()
            if (match := re.fullmatch(r"/api/approvals/(\d+)", path)) and method == "POST":
                allow = self._body().get("allow")
                if not isinstance(allow, bool):
                    raise Refused(HTTPStatus.BAD_REQUEST, "allow should be true or false")
                return {"reply": d.answer(int(match[1]), allow)}
            if path == "/api/memory" and method == "GET":
                return d.memory_overview()
            if match := NOTE_ROUTE.fullmatch(path):
                agent, note = match[1], match[2]
                if method == "GET":
                    return d.origin(agent, note)
                if method == "PUT":
                    body = self._body()
                    d.save_note(
                        agent, note, str(body.get("content", "")), str(body.get("summary", ""))
                    )
                    return {"ok": True}
                if method == "DELETE":
                    d.delete_note(agent, note)
                    return {"ok": True}
            if (match := AGENT_ROUTE.fullmatch(path)) and method == "GET":
                if "q" in query:
                    return d.search(match[1], query["q"][0])
                return d.notes(match[1])
            if path == "/api/jobs" and method == "GET":
                return d.jobs()
            if (match := re.fullmatch(r"/api/jobs/(\d+)", path)) and method == "DELETE":
                d.cancel_job(int(match[1]))
                return {"ok": True}
            if path == "/api/activity" and method == "GET":
                return d.activity()
            raise Refused(HTTPStatus.NOT_FOUND, "not found")

        def _page(self, name: str):
            target = (PAGES / name).resolve()
            if PAGES.resolve() not in target.parents or not target.is_file():
                raise Refused(HTTPStatus.NOT_FOUND, "not found")
            kind = "text/html; charset=utf-8" if target.suffix == ".html" else "text/plain"
            self._send(
                HTTPStatus.OK, target.read_bytes(), kind, Content_Security_Policy=DIGEST_POLICY
            )
            return None

        def _static(self, name: str):
            target = (STATIC / name).resolve()
            kind = STATIC_KINDS.get(target.suffix)
            if not kind or STATIC.resolve() not in target.parents or not target.is_file():
                raise Refused(HTTPStatus.NOT_FOUND, "not found")
            cache = {"Cache_Control": VENDOR_CACHE} if name.startswith("vendor/") else {}
            self._send(HTTPStatus.OK, target.read_bytes(), kind, **cache)
            return None

        def do_GET(self):  # noqa: N802 - the base class's name
            self._handle("GET")

        def do_POST(self):  # noqa: N802
            self._handle("POST")

        def do_PUT(self):  # noqa: N802
            self._handle("PUT")

        def do_DELETE(self):  # noqa: N802
            self._handle("DELETE")

    return Handler


def make_server(
    db_path: str, memory_root: Path, host: str = "127.0.0.1", port: int = 8765
) -> ThreadingHTTPServer:
    if host not in LOCAL_HOSTS:
        log.warning("the dashboard is listening on %s; anyone who can reach it can use it", host)
    server = ThreadingHTTPServer((host, port), None)
    server.RequestHandlerClass = make_handler(
        Dashboard(db_path, memory_root), host, server.server_address[1]
    )
    return server
