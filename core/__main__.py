"""Run the assistant: `uv run python -m core [run | init | doctor] [--config FILE] [flags]`.

Settings come from `assistant.yaml` (see core/config.py); a flag overrides the file.
"""

import argparse
import fcntl
import logging
import os
import sys
import threading
from pathlib import Path

from agents.research import digest
from channels.console import Console
from channels.telegram import Telegram
from core import clock, config, db, doctor, dreaming, inbox, memory_setup, timers, vault, worker
from core.memory_setup import ROOT
from core.sessions import Sessions
from llm.claude_cli import ClaudeCLI
from llm.echo import Echo
from llm.openai_compat import OpenAICompat
from orchestrator import approvals, topic_review
from orchestrator.router import Router
from web import dashboard

BACKENDS = {"echo": Echo, "claude": ClaudeCLI, "openai": OpenAICompat}


def make_backend(cfg: config.Config, model: str | None = None):
    """The model backend the config names. `model` overrides the config's, for Claude."""
    if cfg.backend == "claude":
        return ClaudeCLI(model or cfg.model or "sonnet")
    if cfg.backend == "codex":
        from llm.codex_cli import CodexCLI

        return CodexCLI(cfg.model or None)
    backend = BACKENDS[cfg.backend]()
    if cfg.backend == "openai" and cfg.model:
        backend.model = cfg.model
    return backend


def telegram_from_config(cfg: config.Config) -> Telegram:
    token = os.environ.get(cfg.telegram.token_env, "").strip()
    if not token:
        sys.exit(f"Set {cfg.telegram.token_env}, ideally in the vault (see docs/usage.md).")
    channel = Telegram(token, doctor.allowed_chats(cfg))
    try:
        channel.call("getMe")  # fail now on a bad token rather than retrying forever
    except OSError as error:
        sys.exit(f"Could not reach Telegram: {error}")
    if not channel.allowed:
        logging.warning("telegram.allowed_chats is empty: all messages will be ignored")
    return channel


def _secret(name: str, setting: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(
            f"Set {name} for {setting}, ideally in the vault:"
            f" uv run python -m web.keys --set {name}"
        )
    return value


def slack_from_config(cfg: config.Config):
    from channels.slack import Slack

    if not cfg.slack.allowed_users:
        sys.exit(
            "slack.allowed_users is empty: list your Slack member id (see docs/usage.md#slack)."
        )
    bot = _secret(cfg.slack.bot_token_env, "Slack")
    app = _secret(cfg.slack.app_token_env, "Slack Socket Mode")
    try:
        return Slack.connect(bot, app, set(cfg.slack.allowed_users))
    except Exception as error:
        sys.exit(f"Could not connect to Slack: {vault.redact(str(error))}")


def email_from_config(cfg: config.Config):
    from channels.mail import Email, Settings

    mail = cfg.email
    missing = [n for n in ("address", "imap_host", "smtp_host") if not getattr(mail, n)]
    if missing:
        sys.exit(f"Set email.{', email.'.join(missing)} in assistant.yaml (docs/usage.md#email).")
    if not mail.allowed_senders:
        sys.exit("email.allowed_senders is empty: list your own address.")
    channel = Email(
        Settings(
            address=mail.address,
            password=_secret(mail.password_env, "email"),
            imap_host=mail.imap_host,
            smtp_host=mail.smtp_host,
            allowed_senders=set(mail.allowed_senders),
            username=mail.username,
            imap_port=mail.imap_port,
            smtp_port=mail.smtp_port,
            folder=mail.folder,
            require_authenticated=mail.require_authenticated,
            poll_seconds=mail.poll_seconds,
        )
    )
    try:
        channel.check()
    except Exception as error:
        sys.exit(f"Could not log in to the mailbox: {vault.redact(str(error))}")
    return channel


def build_channels(cfg: config.Config) -> list:
    makers = {
        "console": lambda: Console(),
        "telegram": lambda: telegram_from_config(cfg),
        "slack": lambda: slack_from_config(cfg),
        "email": lambda: email_from_config(cfg),
    }
    return [makers[name]() for name in config.active_channels(cfg)]


def receive_loop(db_path: str, channel, stop: threading.Event) -> None:
    conn = db.connect(db_path)
    while not stop.is_set():
        for event in channel.receive():
            inbox.accept(conn, event)


def outbound_loop(db_path: str, channel, extra: tuple[str, ...], stop: threading.Event) -> None:
    """Fire due timers and send replies, also while a model run is in progress.
    `extra` names channels whose replies are collected elsewhere (the dashboard)."""
    conn = db.connect(db_path)
    while not stop.is_set():
        for name in (channel.name, *extra):
            timers.fire_due(conn, name)
        approvals.expire_due(conn)
        delivered = worker.deliver(conn, channel)
        stop.wait(0.5 if delivered else 5)


def dream_loop(backend, every_days: int, hour: int, stop: threading.Event) -> None:
    """Dream for each agent once its day comes, after `hour` in the user's time zone."""
    while not stop.is_set():
        now = clock.now()
        if now.hour >= hour:
            for agent, report in dreaming.run_due(backend, now.date(), every_days).items():
                logging.info("dreamed %s: %s", agent, report)
        stop.wait(300)


def digest_loop(backend, channel, hour: int, base_url, stop: threading.Event) -> None:
    """Send the research digest once a day, after `hour` in the user's time zone."""
    conn = db.connect("assistant.db")
    while not stop.is_set():
        now = clock.now()
        if now.hour >= hour:
            try:
                if digest.run_due(backend, channel, conn, now.date(), base_url):
                    logging.info("research digest queued")
            except Exception:
                logging.exception("research digest failed; will retry")
        stop.wait(300)


def review_loop(backend, hour: int, stop: threading.Event) -> None:
    """Once a day after `hour`, look for a topic the user keeps coming back to."""
    conn = db.connect("assistant.db")
    while not stop.is_set():
        if clock.now().hour >= hour:
            try:
                offers = topic_review.run_due(conn, backend)
                if offers:
                    logging.info("topic review: %d agent offer(s) queued", offers)
            except Exception:
                logging.exception("topic review failed; will retry")
        stop.wait(300)


def start_dashboard(cfg: config.Config):
    """Serve the dashboard in the background; None if the port is taken."""
    try:
        server = dashboard.make_server("assistant.db", ROOT / "memory", cfg.web.host, cfg.web.port)
    except OSError as error:
        logging.warning("dashboard not started on port %s: %s", cfg.web.port, error)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logging.info("dashboard: http://%s:%s/", cfg.web.host, server.server_address[1])
    return server


def start(loop, *args) -> threading.Thread:
    def guarded() -> None:
        try:
            loop(*args)
        except EOFError:
            pass
        except Exception:
            logging.exception("%s stopped", loop.__name__)
        finally:
            args[-1].set()  # never keep running with a dead loop; `stop` is always last

    thread = threading.Thread(target=guarded, daemon=True)
    thread.start()
    return thread


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m core")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "init", "doctor"],
        help="run the assistant (default), write assistant.yaml, or check the setup",
    )
    parser.add_argument("--config", help=f"settings file; default {config.FILE} if it exists")
    parser.add_argument("--force", action="store_true", help="init: replace an existing file")
    parser.add_argument(
        "--channel", help=f"one or several, comma-separated: {', '.join(config.CHANNELS)}"
    )
    parser.add_argument("--backend", choices=config.BACKENDS)
    parser.add_argument("--model", help="the backend's model")
    parser.add_argument("--timezone", help="IANA name such as Asia/Kolkata")
    parser.add_argument("--dream-every", type=int, help="days; 0 turns dreaming off")
    parser.add_argument("--router-model", help="Claude model that routes")
    parser.add_argument(
        "--no-routing", action="store_true", help="every message goes to the assistant"
    )
    parser.add_argument("--review-hour", type=int, help="hour; -1 turns it off")
    parser.add_argument("--review-model", help="Claude model for the daily review")
    parser.add_argument("--digest-hour", type=int, help="hour; -1 turns it off")
    return parser.parse_args(argv)


def with_flags(cfg: config.Config, args: argparse.Namespace) -> config.Config:
    """The config with any flag given on the command line put on top."""
    for flag, target, name in (
        ("backend", cfg, "backend"),
        ("model", cfg, "model"),
        ("timezone", cfg, "timezone"),
        ("dream_every", cfg.dreaming, "every_days"),
        ("router_model", cfg.routing, "model"),
        ("review_hour", cfg.review, "hour"),
        ("review_model", cfg.review, "model"),
        ("digest_hour", cfg.digest, "hour"),
    ):
        value = getattr(args, flag)
        if value is not None:
            setattr(target, name, value)
    if args.channel:
        cfg.channels = [name.strip() for name in args.channel.split(",") if name.strip()]
    if args.no_routing:
        cfg.routing.enabled = False
    if os.environ.get("DIGEST_BASE_URL") and not cfg.digest.base_url:
        cfg.digest.base_url = os.environ["DIGEST_BASE_URL"]  # older setups
    return config.validate(cfg)


def init(args: argparse.Namespace) -> None:
    target = Path(args.config or config.FILE)
    if target.exists() and not args.force:
        sys.exit(f"{target} already exists; add --force to replace it.")
    text = config.template(
        channel=args.channel or "console",
        backend=args.backend or "echo",
        timezone=args.timezone or clock.system_name(),
    )
    target.write_text(text, encoding="utf-8")
    print(f"Wrote {target}. Edit it, then check it with: uv run python -m core doctor")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.command == "init":
        return init(args)
    if args.command == "doctor":
        text, ok = doctor.report(doctor.run(args.config))
        print(text)
        sys.exit(0 if ok else 1)
    try:
        cfg = with_flags(config.load(args.config), args)
    except config.ConfigError as error:
        sys.exit(f"Config: {error}")
    clock.set_zone(cfg.timezone or None)
    memory_setup.configure(cfg.memory)
    logging.basicConfig(format="%(levelname)s %(message)s", level=logging.INFO)
    vault.protect_logs()
    loaded = vault.load_into_environment()
    if loaded:
        logging.info("loaded %d key(s) from the vault: %s", len(loaded), ", ".join(loaded))

    # recover() assumes a single worker, so refuse to start a second one
    lock = open("assistant.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("The assistant is already running in this folder.")

    channels = build_channels(cfg)
    backend, sessions = make_backend(cfg), Sessions(memory_root=ROOT / "memory")
    modelled = cfg.backend != "echo"
    router = (
        Router(make_backend(cfg, cfg.routing.model) if cfg.backend == "claude" else backend)
        if cfg.routing.enabled and modelled
        else None
    )
    conn = db.connect("assistant.db")
    db.recover(conn)
    stop = threading.Event()
    extra: tuple[str, ...] = ()
    if cfg.web.enabled:
        extra = (dashboard.CHANNEL,)
        server = start_dashboard(cfg)
        if server and not cfg.digest.base_url:
            cfg.digest.base_url = f"http://{cfg.web.host}:{server.server_address[1]}"
    outbound = []
    for index, channel in enumerate(channels):
        start(receive_loop, "assistant.db", channel, stop)
        # the first channel's loop also fires the dashboard's timers
        outbound.append(
            start(outbound_loop, "assistant.db", channel, extra if index == 0 else (), stop)
        )
    logging.info("listening on %s", ", ".join(c.name for c in channels))
    if cfg.dreaming.every_days > 0 and cfg.dreaming.hour >= 0 and modelled:
        start(dream_loop, make_backend(cfg), cfg.dreaming.every_days, cfg.dreaming.hour, stop)
    if cfg.review.hour >= 0 and modelled and router:
        reviewer = make_backend(cfg, cfg.review.model) if cfg.backend == "claude" else backend
        start(review_loop, reviewer, cfg.review.hour, stop)
    if cfg.digest.hour >= 0 and modelled:
        start(
            digest_loop,
            make_backend(cfg),
            channels[0],  # the digest goes to the first channel's own chats
            cfg.digest.hour,
            cfg.digest.base_url or None,
            stop,
        )
    try:
        while True:
            stopping = stop.is_set()
            # includes events left over from a previous run
            while worker.run_once(conn, backend, sessions, router):
                pass
            if stopping:
                break
            stop.wait(0.2)
        for loop in outbound:
            loop.join()
        for channel in channels:
            worker.deliver(conn, channel)
        print()
    except KeyboardInterrupt:
        print()
    finally:
        stop.set()
        conn.close()


if __name__ == "__main__":
    main()
