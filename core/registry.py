"""The agents that exist: one folder under agents/ with an agent.json and instructions.md.

The folders are the single source of truth, so the registry cannot drift from the agents.
Usage comes from the routing log in the database.
"""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from core.memory_setup import ROOT

DEFAULT = "assistant"


AGENTS_DIR = ROOT / "agents"  # built in, tracked in git
SPAWNED_DIR = ROOT / "spawned"  # created on demand, personal, git-ignored


@dataclass(frozen=True)
class AgentInfo:
    name: str
    role: str  # one line, shown to the router and in the README
    when: str  # when to use it, for the router
    tools: tuple[str, ...] | None  # None means every tool
    status: str = "active"
    folder: Path | None = None


def _dirs(where: Path | tuple[Path, ...] | None) -> tuple[Path, ...]:
    if where is None:
        return (AGENTS_DIR, SPAWNED_DIR)
    return where if isinstance(where, tuple) else (where,)


def load(where: Path | tuple[Path, ...] | None = None) -> dict[str, AgentInfo]:
    """Every agent folder that has both files. `_template` and broken folders are skipped.

    With no argument it reads the built-in agents and the spawned ones; a built-in agent
    wins if a name appears twice.
    """
    found = {}
    for directory in _dirs(where):
        for config in sorted(directory.glob("*/agent.json")):
            name = config.parent.name
            if name.startswith("_") or name in found:
                continue
            if not (config.parent / "instructions.md").exists():
                continue
            data = json.loads(config.read_text())
            tools = data.get("tools")
            found[name] = AgentInfo(
                name=name,
                role=data["role"],
                when=data.get("when", data["role"]),
                tools=tuple(tools) if tools is not None else None,
                status=data.get("status", "active"),
                folder=config.parent,
            )
    return found


def active(where: Path | tuple[Path, ...] | None = None) -> dict[str, AgentInfo]:
    return {name: info for name, info in load(where).items() if info.status == "active"}


def usage(conn: sqlite3.Connection) -> dict[str, int]:
    """How many routed messages each agent handled, from the routing log."""
    counts: dict[str, int] = {}
    for row in conn.execute("SELECT agents FROM routing_log"):
        for name in json.loads(row["agents"]):
            counts[name] = counts.get(name, 0) + 1
    return counts
