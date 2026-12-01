from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Agent:
    name: str
    role: str
    workspace: Path
    model: str
    tools: tuple[str, ...] = ()  # no tools unless granted
