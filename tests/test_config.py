"""The settings file, `init`, `doctor` and the user's time zone."""

from datetime import UTC, datetime

import pytest

from core import __main__ as app
from core import clock, config, doctor, timers


@pytest.fixture(autouse=True)
def zone_reset():
    yield
    clock.set_zone(None)


# ---- the settings file


def test_no_file_gives_the_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = config.load()
    assert cfg.backend == "echo" and cfg.channel == "console" and cfg.routing.enabled


def test_the_template_loads_back_to_what_init_asked_for(tmp_path):
    path = tmp_path / "assistant.yaml"
    path.write_text(config.template("telegram", "claude", "Asia/Kolkata"))
    cfg = config.load(path)
    assert (cfg.channel, cfg.backend, cfg.timezone) == ("telegram", "claude", "Asia/Kolkata")
    assert cfg.web.host == "127.0.0.1"


def test_a_partial_file_keeps_the_other_defaults(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("backend: claude\ndigest:\n  hour: -1\n")
    cfg = config.load(path)
    assert cfg.digest.hour == -1 and cfg.review.hour == 4 and cfg.backend == "claude"


@pytest.mark.parametrize(
    "text, problem",
    [
        ("backnd: claude\n", "unknown setting backnd"),
        ("routing:\n  modle: haiku\n", "unknown setting routing.modle"),
        ("backend: gpt\n", "backend should be one of"),
        ("timezone: Mars/Olympus\n", "unknown time zone"),
        ("review:\n  hour: 25\n", "review.hour"),
        ("routing:\n  enabled: maybe\n", "true or false"),
        ("web:\n  port: eighty\n", "whole number"),
        ("- just\n- a list\n", "mapping"),
        ("backend: [unclosed\n", "not valid YAML"),
    ],
)
def test_mistakes_are_named(tmp_path, text, problem):
    path = tmp_path / "a.yaml"
    path.write_text(text)
    with pytest.raises(config.ConfigError, match=problem):
        config.load(path)


def test_a_named_file_that_is_missing_is_an_error(tmp_path):
    with pytest.raises(config.ConfigError, match="does not exist"):
        config.load(tmp_path / "nope.yaml")


def test_flags_go_on_top_of_the_file(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("backend: claude\nreview:\n  hour: 6\n")
    args = app.parse_args(["--config", str(path), "--review-hour", "-1", "--no-routing"])
    cfg = app.with_flags(config.load(args.config), args)
    assert cfg.backend == "claude" and cfg.review.hour == -1 and not cfg.routing.enabled


def test_a_bad_flag_value_is_caught_too():
    args = app.parse_args(["--digest-hour", "30"])
    with pytest.raises(config.ConfigError):
        app.with_flags(config.Config(), args)


def test_older_flag_only_commands_still_parse():
    args = app.parse_args(["--channel", "telegram", "--backend", "claude"])
    assert args.command == "run" and args.channel == "telegram"


# ---- init


def test_init_writes_a_file_and_will_not_overwrite_it(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    app.main(["init", "--timezone", "Europe/Berlin", "--backend", "claude"])
    cfg = config.load("assistant.yaml")
    assert cfg.timezone == "Europe/Berlin" and cfg.backend == "claude"
    with pytest.raises(SystemExit, match="already exists"):
        app.main(["init"])
    app.main(["init", "--force"])
    assert config.load("assistant.yaml").backend == "echo"


def test_the_template_holds_no_token():
    assert "token_env: TELEGRAM_BOT_TOKEN" in config.template()
    assert "token:" not in config.template()


# ---- doctor


def checks_by_name(checks):
    return {c.name: c for c in checks}


def test_doctor_passes_a_default_setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    checks = doctor.run(db_path=str(tmp_path / "a.db"))
    text, ok = doctor.report(checks)
    assert ok, text
    assert "Ready" in text


def test_doctor_reports_a_broken_file(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("backend: gpt\n")
    text, ok = doctor.report(doctor.run(str(path)))
    assert not ok and "backend should be one of" in text


def test_doctor_reports_a_missing_cli(tmp_path, monkeypatch):
    path = tmp_path / "a.yaml"
    path.write_text("backend: codex\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    found = checks_by_name(doctor.run(str(path), db_path=str(tmp_path / "a.db")))
    assert not found["codex"].ok and "not on PATH" in found["codex"].detail


def test_doctor_finds_a_signed_in_cli(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\necho '2.1.0 (Claude Code)'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    path = tmp_path / "a.yaml"
    path.write_text("backend: claude\n")
    found = checks_by_name(doctor.run(str(path), db_path=str(tmp_path / "a.db")))
    assert found["claude"].ok and "2.1.0" in found["claude"].detail


def test_doctor_checks_telegram_without_showing_the_token(tmp_path, monkeypatch):
    token = "123456:secret-bot-token-value"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)
    monkeypatch.delenv("TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    path = tmp_path / "a.yaml"
    path.write_text("channel: telegram\n")

    def refuse(given):
        raise OSError(f"HTTP 401 for https://api.telegram.org/bot{given}/getMe")

    checks = doctor.run(str(path), db_path=str(tmp_path / "a.db"), telegram_call=refuse)
    text, ok = doctor.report(checks)
    assert not ok and token not in text
    assert "allowed_chats is empty" in text


def test_doctor_is_happy_with_a_working_bot(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    path = tmp_path / "a.yaml"
    path.write_text('channel: telegram\ntelegram:\n  allowed_chats: ["42"]\n')
    checks = doctor.run(
        str(path), db_path=str(tmp_path / "a.db"), telegram_call=lambda t: {"username": "me_bot"}
    )
    found = checks_by_name(checks)
    assert found["telegram"].ok and "@me_bot" in found["telegram"].detail
    assert found["telegram chats"].ok


def test_doctor_exits_non_zero_on_a_problem(tmp_path, monkeypatch, capsys):
    path = tmp_path / "a.yaml"
    path.write_text("backend: gpt\n")
    with pytest.raises(SystemExit) as stopped:
        app.main(["doctor", "--config", str(path)])
    assert stopped.value.code == 1 and "FAIL" in capsys.readouterr().out


# ---- the user's time zone


def test_an_unknown_zone_is_refused():
    with pytest.raises(ValueError, match="unknown time zone"):
        clock.set_zone("Nowhere/Town")


def test_the_zone_reaches_child_processes_through_the_environment(monkeypatch):
    clock.set_zone("Asia/Kolkata")
    import os

    assert os.environ[clock.ENV] == "Asia/Kolkata"
    assert clock.now().utcoffset().total_seconds() == 5.5 * 3600


def test_a_daily_schedule_fires_at_the_user_hour_not_the_server_hour():
    clock.set_zone("Asia/Kolkata")
    after = datetime(2026, 12, 17, 0, 0, tzinfo=UTC)  # 05:30 in India
    due = timers._next_run("0 9 * * *", after)
    assert due == datetime(2026, 12, 17, 3, 30, tzinfo=UTC)  # 09:00 in India


def test_a_daily_schedule_keeps_its_hour_across_the_spring_change():
    clock.set_zone("Europe/Berlin")  # clocks go forward on 2026-03-29
    before = timers._next_run("0 9 * * *", datetime(2026, 3, 28, 12, 0, tzinfo=UTC))
    after = timers._next_run("0 9 * * *", before)
    assert before == datetime(2026, 3, 29, 7, 0, tzinfo=UTC)  # 09:00 summer time
    assert after == datetime(2026, 3, 30, 7, 0, tzinfo=UTC)
    winter = timers._next_run("0 9 * * *", datetime(2026, 3, 27, 12, 0, tzinfo=UTC))
    assert winter == datetime(2026, 3, 28, 8, 0, tzinfo=UTC)  # 09:00 winter time


def test_a_time_the_clocks_skip_fires_once_just_after():
    clock.set_zone("Europe/Berlin")  # 02:00 to 03:00 does not exist on 2026-03-29
    due = timers._next_run("30 2 * * *", datetime(2026, 3, 28, 12, 0, tzinfo=UTC))
    assert due == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)  # 03:30 summer time
    following = timers._next_run("30 2 * * *", due)
    assert following == datetime(2026, 3, 30, 0, 30, tzinfo=UTC)


def test_a_time_that_happens_twice_fires_once():
    clock.set_zone("Europe/Berlin")  # 02:00 to 03:00 happens twice on 2026-10-25
    first = timers._next_run("30 2 * * *", datetime(2026, 10, 24, 12, 0, tzinfo=UTC))
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # the first 02:30
    again = timers._next_run("30 2 * * *", first)
    assert again == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)  # next day, winter time
