"""The user's time zone, for reminders, schedules and the daily jobs.

Set once at startup from the config. It travels in the environment, so the tool server
(a separate process) sets reminders in the same zone as the assistant.
"""

import os
from datetime import datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV = "ASSISTANT_TIMEZONE"


def check(name: str) -> ZoneInfo:
    """The zone called `name`, or ValueError naming the problem."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"unknown time zone {name!r}; use a name like Asia/Kolkata") from error


def set_zone(name: str | None) -> None:
    """Use `name` from now on, in this process and the ones it starts. None: this computer's."""
    if name:
        check(name)
        os.environ[ENV] = name
    else:
        os.environ.pop(ENV, None)


def zone() -> tzinfo:
    name = os.environ.get(ENV, "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass  # checked at startup; never fail a reminder over it
    return datetime.now().astimezone().tzinfo


def system_name() -> str:
    """This computer's zone as an IANA name, or "" when it cannot be told."""
    name = os.environ.get("TZ", "").lstrip(":")
    if name and "/" in name:
        return name
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return ""
    marker = "zoneinfo/"
    return target.split(marker, 1)[1] if marker in target else ""


def now() -> datetime:
    """The current time in the user's zone, time-zone aware."""
    return datetime.now(zone())
