"""The nightly "dream": tidy every agent's notes.

swapkit's `consolidate` does the tidying: it drops lines past their `(expires: YYYY-MM-DD)`
date, then checks and applies the model's plan. This module decides when each agent dreams,
which model is asked, and counts the tokens.
"""

import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from swapkit.memory import Report as StoreReport

from core import vault
from core.memory_setup import ROOT, Memory
from llm.base import LLMBackend

log = logging.getLogger(__name__)

STATE_FILE = ".last-dream"


@dataclass
class Report(StoreReport):
    input_tokens: int = 0
    output_tokens: int = 0


class _Model:
    """One of this app's backends as the `complete` method swapkit asks for."""

    def __init__(self, backend: LLMBackend):
        self.backend = backend
        self.input_tokens = self.output_tokens = 0

    def complete(self, prompt: str, system: str | None = None) -> str:
        reply = self.backend.run(prompt, system=system)
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        return vault.redact(reply.text)  # the store saves this without going through Memory.save


def dream(memory: Memory, backend: LLMBackend, today: date, consolidate: bool = True) -> Report:
    """Tidy one agent's notes. Without `consolidate`, only expired lines go."""
    model = _Model(backend)
    done = memory.consolidate(today, model if consolidate else None)
    if done.problem:
        log.warning("dream: %s", done.problem)
    return Report(**vars(done), input_tokens=model.input_tokens, output_tokens=model.output_tokens)


def run_due(
    backend: LLMBackend,
    today: date,
    every_days: int = 1,
    memory_root: Path = ROOT / "memory",
) -> dict[str, Report]:
    """Dream for every agent whose last dream is `every_days` or more days old."""
    reports = {}
    for directory in sorted(memory_root.iterdir()) if memory_root.exists() else []:
        if not directory.is_dir() or directory.name.startswith("_"):
            continue  # _shared holds the profile and the pool, not an agent
        memory, state_path = Memory(directory), directory / STATE_FILE
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        if state and (today - date.fromisoformat(state["date"])).days < every_days:
            continue
        try:
            # the model is only asked when notes changed since the last dream
            changed = memory.fingerprint() != state.get("fingerprint")
            reports[directory.name] = dream(memory, backend, today, consolidate=changed)
        except Exception:
            log.exception("dream failed for %s", directory.name)
            continue
        state = {"date": today.isoformat(), "fingerprint": memory.fingerprint()}
        state_path.write_text(json.dumps(state))
    return reports
