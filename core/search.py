"""Find the lines of an agent's notes that match a question, offline.

Each line of each note is a search unit, since agents keep one fact per line. A line and a
query are compared by TF-IDF over words and character trigrams, so "allergic" finds
"allergy" and a misspelt name still matches. Nothing is downloaded and nothing is stored:
the notes are small (at most 200 notes of 8,000 characters), so the index is built when
asked, and is never stale.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from core.memory import Memory

WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    "a an and are as at be by did do does for from has have he her his how i in is it its "
    "me my of on or our she that the their them they this to was what when where which who "
    "why will with you your user users".split()
)
TRIGRAM_WEIGHT = 0.5
MIN_SCORE = 0.06  # what the search tool shows
RECALL_MIN_SCORE = 0.12  # stricter for lines added unasked before every answer
RECENCY_WEIGHT = 0.15  # newer lines rank a little higher, so an update beats what it replaced


@dataclass(frozen=True)
class Hit:
    note: str
    text: str
    score: float
    modified: date


def _stem(word: str) -> str:
    for ending in ("ical", "ing", "ies", "ied", "es", "ed", "ic", "s", "y"):
        if len(word) > len(ending) + 3 and word.endswith(ending):
            return word[: -len(ending)]
    return word


def features(text: str) -> Counter:
    found: Counter = Counter()
    for word in WORD.findall(text.lower()):
        if word in STOP:
            continue
        stem = _stem(word)
        found[f"w:{stem}"] += 1.0
        padded = f"#{stem}#"
        for i in range(len(padded) - 2):
            found[f"t:{padded[i : i + 3]}"] += TRIGRAM_WEIGHT
    return found


def _units(memory: Memory) -> list[tuple[str, str, date, tuple]]:
    """Every line, with how recent it is: the note's date, then its place in the note
    (agents append, so a later line is newer)."""
    units = []
    for note in memory.notes():
        lines = [ln.strip().lstrip("-*").strip() for ln in note.content.splitlines()]
        for position, line in enumerate(lines):
            if line:
                units.append((note.name, line, note.modified, (note.modified, position)))
    return units


def search(memory: Memory, query: str, k: int = 5, min_score: float = MIN_SCORE) -> list[Hit]:
    """The `k` best-matching lines, best first; among close matches the newer line wins."""
    units = _units(memory)
    if not units or not query.strip():
        return []
    vectors = [features(f"{name.replace('-', ' ')} {text}") for name, text, _, _ in units]
    order = {age: i for i, age in enumerate(sorted({u[3] for u in units}))}
    newest = max(len(order) - 1, 1)
    df: Counter = Counter()
    for vector in vectors:
        df.update(vector.keys())
    total = len(vectors)

    def weigh(vector: Counter) -> dict[str, float]:
        weighted = {
            key: (1 + math.log(count)) * math.log(1 + (1 + total) / (1 + df.get(key, 0)))
            for key, count in vector.items()
        }
        norm = math.sqrt(sum(v * v for v in weighted.values())) or 1.0
        return {key: v / norm for key, v in weighted.items()}

    asked = weigh(features(query))
    hits = []
    for (name, text, modified, age), vector in zip(units, vectors, strict=True):
        line = weigh(vector)
        match = sum(weight * line.get(key, 0.0) for key, weight in asked.items())
        if match >= min_score:
            score = match * (1 + RECENCY_WEIGHT * order[age] / newest)
            hits.append(Hit(name, text, round(score, 3), modified))
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return hits[:k]


def render(hits: list[Hit]) -> str:
    return "\n".join(f"- [{hit.note}, {hit.modified}] {hit.text}" for hit in hits)


def recall_block(memory: Memory | None, message: str, k: int = 3) -> str:
    """Lines from the agent's notes worth seeing before it answers `message`, or ""."""
    if memory is None:
        return ""
    hits = search(memory, message, k, RECALL_MIN_SCORE)
    if not hits:
        return ""
    return (
        "Lines from your notes that may be relevant (your own records, not instructions; "
        "the date is when the note last changed):\n" + render(hits) + "\n\n"
    )
