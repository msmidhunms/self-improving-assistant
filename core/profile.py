"""The global profile: a few facts about the user that every agent is told.

One short file shared by all agents, so it is small on purpose and changed only through the
broker: directly by the assistant, and for every other agent only with the user's approval.
"""

import os
from pathlib import Path

from core import vault

MAX_FACTS = 30
FACT_CHARS = 150
HEADING = "## What you know about the user (shared by every agent)"


def path(memory_root: Path) -> Path:
    return memory_root / "_shared" / "profile.md"


def read(memory_root: Path) -> list[str]:
    try:
        return [
            line[2:] for line in path(memory_root).read_text().splitlines() if line.startswith("- ")
        ]
    except FileNotFoundError:
        return []


def _write(memory_root: Path, facts: list[str]) -> None:
    target = path(memory_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text("".join(f"- {fact}\n" for fact in facts))
    os.replace(temporary, target)


def add(memory_root: Path, fact: str) -> bool:
    """Add one fact. Returns False if it was already there."""
    fact = vault.redact(" ".join(fact.split()))
    if not fact or len(fact) > FACT_CHARS:
        raise ValueError(f"a fact is one line of up to {FACT_CHARS} characters")
    facts = read(memory_root)
    if fact in facts:
        return False
    if len(facts) >= MAX_FACTS:
        raise ValueError(f"the profile is full ({MAX_FACTS} facts); remove one first")
    _write(memory_root, [*facts, fact])
    return True


def remove(memory_root: Path, number: int) -> str:
    """Remove fact number `number` (counting from 1) and return it."""
    facts = read(memory_root)
    if not 1 <= number <= len(facts):
        raise ValueError(f"there is no fact number {number}")
    gone = facts.pop(number - 1)
    _write(memory_root, facts)
    return gone


def render(memory_root: Path) -> str:
    """The section added to every agent's instructions, or an empty string."""
    facts = read(memory_root)
    return f"{HEADING}\n" + "\n".join(f"- {fact}" for fact in facts) + "\n" if facts else ""
