"""A private page for entering keys: `uv run python -m web.keys`.

It listens on this computer only. You open the address it prints, which holds a one-time token;
the token is swapped for a cookie so it never stays in the address bar or the history. The page
lists the names of stored keys and lets you add, replace and delete them. A value is never sent
back to the browser. `--set NAME` does the same from the terminal without echoing what you type.
"""

import argparse
import getpass
import hmac
import html
import secrets as randomness
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from core import vault

PORT = 8766
MAX_BODY = 16 * 1024
COOKIE = "keys_session"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
STYLE = """
body { font: 16px/1.5 system-ui, sans-serif; max-width: 40rem; margin: 2rem auto; padding: 0 1rem;
       color: #1a1a1a; background: #fff; }
table { border-collapse: collapse; width: 100%; } td, th { text-align: left; padding: .4rem .3rem;
       border-bottom: 1px solid #ddd; vertical-align: middle; }
input { font: inherit; padding: .3rem; } .note { color: #555; font-size: .9rem; }
.flash { background: #e8f3e8; padding: .5rem .75rem; border-radius: .3rem; }
@media (prefers-color-scheme: dark) { body { color: #e8e8e8; background: #161616; }
  td, th { border-color: #444; } .note { color: #aaa; } .flash { background: #213321; } }
"""


def _form(action: str, csrf: str, name: str, body: str) -> str:
    return (
        f'<form method="post" action="{action}">'
        f'<input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="name" value="{name}">{body}</form>'
    )


def _row(name: str, is_set: bool, csrf: str) -> str:
    shown = html.escape(name)
    what = html.escape(vault.KNOWN.get(name, "your own key"))
    field = (
        f'<input type="password" name="value" autocomplete="off" '
        f'aria-label="Value for {shown}" placeholder="new value"> <button>Save</button>'
    )
    delete = _form("/delete", csrf, shown, "<button>Delete</button>") if is_set else ""
    return (
        f"<tr><td><b>{shown}</b><div class='note'>{what}</div></td>"
        f"<td>{'set' if is_set else 'not set'}</td>"
        f"<td>{_form('/save', csrf, shown, field)}{delete}</td></tr>"
    )


def page(csrf: str, flash: str = "") -> str:
    stored = set(vault.names())
    rows = "".join(_row(name, name in stored, csrf) for name in sorted(stored | set(vault.KNOWN)))
    notice = f'<p class="flash" role="status">{html.escape(flash)}</p>' if flash else ""
    extra = (
        '<input name="name" placeholder="MY_API_KEY" autocomplete="off" aria-label="Name"> '
        '<input type="password" name="value" autocomplete="off" placeholder="value" '
        'aria-label="Value"> <button>Save</button>'
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Keys</title><style>{STYLE}</style></head><body><main>
<h1>Keys</h1>{notice}
<p class="note">Values are stored in a file only you can read and are never shown again. They
are passed to the program as environment variables and kept away from the agents.</p>
<table><tr><th>Name</th><th>State</th><th>Change</th></tr>{rows}</table>
<h2>Another key</h2>
<form method="post" action="/save"><input type="hidden" name="csrf" value="{csrf}">{extra}</form>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass  # the first address holds a token, so nothing about requests is logged

    # ---- checks

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _signed_in(self) -> bool:
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return COOKIE in jar and hmac.compare_digest(jar[COOKIE].value, self.server.session)

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        fetch_site = self.headers.get("Sec-Fetch-Site")
        port = self.server.server_address[1]
        good = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
        return (origin is None or origin in good) and fetch_site in (None, "same-origin", "none")

    # ---- responses

    def _send(self, status: int, body: str = "", extra: dict | None = None) -> None:
        data = body.encode()
        self.send_response(status)
        for key, value in {**HEADERS, **(extra or {})}.items():
            self.send_header(key, value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, where: str, extra: dict | None = None) -> None:
        self._send(303, "", {"Location": where, **(extra or {})})

    # ---- routes

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._send(403, "Forbidden")
        url = urlparse(self.path)
        query = parse_qs(url.query)
        given = query.get("token", [""])[0]
        if given and hmac.compare_digest(given, self.server.token):
            cookie = f"{COOKIE}={self.server.session}; HttpOnly; SameSite=Strict; Path=/"
            return self._redirect("/", {"Set-Cookie": cookie})
        if url.path != "/" or not self._signed_in():
            return self._send(
                403 if url.path == "/" else 404, "Forbidden" if url.path == "/" else ""
            )
        self._send(200, page(self.server.csrf, query.get("note", [""])[0][:100]))

    def do_POST(self) -> None:
        if not (self._host_ok() and self._signed_in() and self._same_origin()):
            return self._send(403, "Forbidden")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._send(413, "Too large")
        form = parse_qs(self.rfile.read(length).decode(errors="replace"))
        field = lambda name: form.get(name, [""])[0]  # noqa: E731
        if not hmac.compare_digest(field("csrf"), self.server.csrf):
            return self._send(403, "Forbidden")
        name = field("name").strip()
        try:
            if self.path == "/save":
                vault.set_secret(name, field("value"))
                note = f"Saved {name}. The value is hidden."
            elif self.path == "/delete":
                note = f"Deleted {name}." if vault.delete_secret(name) else f"{name} was not set."
            else:
                return self._send(404)
        except ValueError as error:
            note = f"Not saved: {error}"
        self._redirect("/?note=" + html.escape(note, quote=True).replace(" ", "+"))


def make_server(port: int = PORT) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token = randomness.token_urlsafe(32)  # in the printed address, used once
    server.session = randomness.token_urlsafe(32)  # in the cookie
    server.csrf = randomness.token_urlsafe(32)  # in every form
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--set", metavar="NAME", help="store a key, typing it without echo")
    parser.add_argument("--delete", metavar="NAME", help="remove a key")
    parser.add_argument("--list", action="store_true", help="show the names of stored keys")
    args = parser.parse_args()
    if args.set:
        vault.set_secret(args.set, getpass.getpass(f"Value for {args.set} (hidden): "))
        print(f"Saved {args.set}.")
    elif args.delete:
        print("Deleted." if vault.delete_secret(args.delete) else "Not set.")
    elif args.list:
        print("\n".join(vault.names()) or "No keys stored.")
    else:
        server = make_server(args.port)
        print(f"Open http://127.0.0.1:{args.port}/?token={server.token}\nCtrl-C to stop.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
