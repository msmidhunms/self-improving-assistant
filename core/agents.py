"""Which agent a message is for. A stand-in for the orchestrator's router."""

import re
from dataclasses import replace
from pathlib import Path

from core import registry
from core.events import Event


def available(where: Path | None = None) -> set[str]:
    return set(registry.active(where))


def route(event: Event, known: set[str]) -> Event:
    """`/research what is new?` goes to the research agent; anything else to the default."""
    match = re.fullmatch(r"/([a-z0-9-]+)\s+(.+)", event.text, re.DOTALL)
    if match and match[1] in known:
        return replace(event, agent=match[1], text=match[2].strip())
    return event
