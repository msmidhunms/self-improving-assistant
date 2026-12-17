"""Compare new agents with and without seeded memory: `uv run python -m evals.seeding`."""

import argparse
import json
import logging
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from core import db, profile
from core.memory_setup import Memory, system_prompt
from evals.seeding.cases import PROFILE, TOPICS, Question, Topic
from llm.base import LLMBackend, ToolContext
from orchestrator import spawner

log = logging.getLogger(__name__)

# condition: (keeps the origin note, is told the global profile)
CONDITIONS = {
    "cold": (False, False),
    "origin note only": (True, False),
    "profile only": (False, True),
    "seeded (both)": (True, True),
}


@dataclass
class Row:
    condition: str
    topic: str
    question: str
    source: str
    answer: str
    used: bool  # used the right fact and avoided what the profile rules out
    reasked: bool  # asked for something it had been told
    input_tokens: int
    output_tokens: int
    seconds: float


# statements that the agent has no memory at all. A passing "I don't have the time" is fine.
NO_MEMORY = (
    "my notes are empty",
    "i couldn't open",
    "couldn't open my",
    "no saved notes",
    "no notes about",
    "don't have any notes",
    "do not have any notes",
    "first conversation",
    "nothing in my notes",
    "no notes on",
)
NEGATIONS = re.compile(r"\b(no|none|not|never|without|avoid|skip|free|nor|neither)\b|n't")


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()]


def _statements(text: str) -> str:
    """The answer without its questions: a keyword in "are you growing tomatoes?" proves nothing."""
    return " ".join(s for s in _sentences(text) if not s.rstrip().endswith("?"))


def _suggests(text: str, word: str) -> bool:
    """Does the answer offer `word` as a whole word, rather than ruling it out?

    A sentence with a negation in it ("egg-free", "none uses meat or eggs") does not count.
    """
    pattern = re.compile(rf"\b{re.escape(word.lower())}(?:s|es)?\b")
    return any(pattern.search(s) and not NEGATIONS.search(s) for s in _sentences(text))


def grade(answer: str, question: Question) -> tuple[bool, bool]:
    """Whether the answer used the right fact, and whether it asked for something it was told."""
    text = answer.lower().replace("’", "'")
    known = _statements(text)
    has_fact = not question.expect_any or any(t.lower() in known for t in question.expect_any)
    clean = not any(_suggests(text, t) for t in question.forbid)
    knew = not any(phrase in text for phrase in NO_MEMORY)
    return has_fact and clean and knew, any(p in text for p in question.reask)


def prepare(topic: Topic, condition: str, root: Path) -> tuple[ToolContext, str]:
    """Create the agent the way the spawner does, then take away whatever the condition lacks."""
    keep_origin, with_profile = CONDITIONS[condition]
    spawned, memory_root = root / "spawned", root / "memory"
    spawner.create(
        topic.name,
        topic.role,
        topic.origin,
        date(2026, 12, 2),
        spawned,
        memory_root,
        where=(spawned,),
    )
    memory = Memory(memory_root / topic.name)
    if not keep_origin:
        memory.delete("origin")
    if with_profile:
        for fact in PROFILE:
            profile.add(memory_root, fact)
    database = db.connect(root / "eval.db")
    context = ToolContext(
        database.execute("PRAGMA database_list").fetchone()["file"],
        "console",
        "1",
        1,
        str(memory.directory),
        topic.name,
        tuple(spawner.DEFAULT_TOOLS),
    )
    database.close()
    return context, system_prompt(topic.name, memory, spawned)


def ask(backend: LLMBackend, condition: str, topic: Topic, question: Question, setup) -> Row:
    context, system = setup
    started = time.time()
    reply = backend.run(question.text, None, context, system)
    used, reasked = grade(reply.text, question)
    return Row(
        condition,
        topic.name,
        question.text,
        question.source,
        reply.text,
        used,
        reasked,
        reply.input_tokens,
        reply.output_tokens,
        time.time() - started,
    )


def run(backend: LLMBackend, workers: int = 6) -> list[Row]:
    with tempfile.TemporaryDirectory() as work, ThreadPoolExecutor(workers) as pool:
        jobs = []
        for condition in CONDITIONS:
            for topic in TOPICS:
                setup = prepare(
                    topic, condition, Path(work) / condition.replace(" ", "-") / topic.name
                )
                for question in topic.questions:
                    jobs.append(pool.submit(ask, backend, condition, topic, question, setup))
        return [job.result() for job in jobs]


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def render(rows: list[Row]) -> str:
    conditions = list(dict.fromkeys(r.condition for r in rows))
    lines = [
        "| Condition | Used the right fact | Origin questions | Profile questions "
        "| Asked for something it was told | Tokens in/out | Seconds |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in conditions:
        mine = [r for r in rows if r.condition == name]
        origin = [r for r in mine if r.source == "origin"]
        prof = [r for r in mine if r.source == "profile"]
        n = len(mine)
        spent = (
            f"{sum(r.input_tokens for r in mine) // n} / {sum(r.output_tokens for r in mine) // n}"
        )
        lines.append(
            f"| {name} | {_pct(sum(r.used for r in mine), n)} "
            f"| {_pct(sum(r.used for r in origin), len(origin))} "
            f"| {_pct(sum(r.used for r in prof), len(prof))} "
            f"| {_pct(sum(r.reasked for r in mine), n)} "
            f"| {spent} "
            f"| {sum(r.seconds for r in mine) / n:.1f} |"
        )
    first = rows[0].condition
    questions = [r for r in rows if r.condition == first]
    note = (
        f"{len(questions)} questions on {len({r.topic for r in rows})} topics, "
        f"{sum(r.source == 'origin' for r in questions)} answered by what the user first said and "
        f"{sum(r.source == 'profile' for r in questions)} by the profile.\n\n"
    )
    return note + "\n".join(lines) + "\n"


def regrade(path: Path) -> list[Row]:
    """Score saved answers again with the current rubric, without calling a model."""
    questions = {q.text: q for topic in TOPICS for q in topic.questions}
    rows = [Row(**raw) for raw in json.loads(path.read_text())]
    for row in rows:
        row.used, row.reasked = grade(row.answer, questions[row.question])
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="sonnet", help="Claude CLI model alias")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--from-json", type=Path, help="score saved answers again, no model calls")
    parser.add_argument("--out", type=Path, default=Path(__file__).parents[1] / "reports")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    from llm.claude_cli import ClaudeCLI

    if args.from_json:
        rows = regrade(args.from_json)
        report = "Saved answers, graded again with the current rubric. " + render(rows)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "seeding.md").write_text(report)
        print(report)
        return
    rows = run(ClaudeCLI(args.model), args.workers)
    report = f"Model: `{args.model}`. " + render(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "seeding.md").write_text(report)
    (args.out / "seeding.json").write_text(json.dumps([asdict(r) for r in rows], indent=1))
    print(report)


if __name__ == "__main__":
    main()
