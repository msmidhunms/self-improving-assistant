"""Does memory search find the right line? `uv run python -m evals.retrieval`

Uses the memory benchmark's synthetic history: a scripted agent writes 60 days of facts,
updates, repeats and small talk into messy notes, with no dreaming. Each benchmark
question is then searched, and a question counts as found when a line holding the
current answer is among the top k. No model is called, so this runs free and in seconds.

It also reports how much of the memory the agent would have to read to see the same
answer without search, since that is what search saves.

Every memory backend gets the same notes and questions, so the report compares them.
"""

import argparse
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

from swapkit.eval import EvalRunner, Sample
from swapkit.eval.deterministic import KeyFactsEvaluator, RetrievalEvaluator

from core import memory_setup
from core.memory_setup import Memory
from evals.memory.history import NoteWriter, build_history
from evals.scoring import score

KS = (1, 3, 5)
REPORTS = Path(__file__).parents[1] / "reports"


def _top(k: int) -> RetrievalEvaluator:
    evaluator = RetrievalEvaluator(k)
    evaluator.name = f"@{k}"  # the runner keeps scores by name, and there is one per k
    return evaluator


RUNNER = EvalRunner([_top(k) for k in KS])


def run(days: int = 60, seeds: tuple[int, ...] = (7, 8, 9), backend: str = "files") -> dict:
    # given directly, not through `configure`: no variable in your shell may change what is measured
    chosen = json.dumps(memory_setup.DEFAULTS | {"backend": backend})
    with mock.patch.dict(os.environ, {memory_setup.ENV: chosen}):
        return summarise([sample for seed in seeds for sample in _search(days, seed)])


def _search(days: int, seed: int) -> list[Sample]:
    """Every benchmark question, with the lines the memory found for it."""
    history = build_history(days, seed)
    with tempfile.TemporaryDirectory() as folder:
        memory = Memory(Path(folder) / "agent")
        writer = NoteWriter(memory, seed)
        for day in range(1, days + 1):
            for event in history.events[day]:
                writer.save(event)
        notes = memory.notes()
        size = {"notes": len(notes), "memory_chars": sum(len(n.content) for n in notes)}
        return [
            Sample(
                id=f"{seed}-{number}",
                question=probe.question,
                contexts=[hit.text for hit in memory.search(probe.question, k=max(KS))],
                reference_items=[probe.correct],
                metadata={"kind": probe.kind, "forbidden": probe.stale, **size},
            )
            for number, probe in enumerate(history.probes)
        ]


def _found(samples: list[Sample]) -> dict[str, float]:
    """The share of questions whose current answer is in the top k lines."""
    summary = score(RUNNER, samples).summary
    return {f"@{k}": round(summary[f"@{k}.hit_at_k"], 3) for k in KS}


def _stale_on_top(samples: list[Sample]) -> float:
    """The share of questions whose first line holds an outdated value."""
    tops = [replace(s, response=s.contexts[0] if s.contexts else "") for s in samples]
    clean = score(EvalRunner([KeyFactsEvaluator()]), tops).summary.get("key_facts.clean")
    return 0.0 if clean is None else round(1 - clean, 3)


def summarise(samples: list[Sample]) -> dict:
    def mean(values: list[float]) -> float:
        return sum(values) / max(1, len(values))

    by_kind: dict[str, list[Sample]] = {}
    for sample in samples:
        by_kind.setdefault(sample.metadata["kind"], []).append(sample)
    return {
        "questions": len(samples),
        "recall": _found(samples),
        "by_kind": {kind: _found(by_kind[kind]) for kind in sorted(by_kind)},
        "stale_on_top": _stale_on_top(by_kind.get("updated", [])),
        "mean_notes": round(mean([s.metadata["notes"] for s in samples]), 1),
        "mean_memory_chars": round(mean([s.metadata["memory_chars"] for s in samples])),
        "mean_chars_shown_top3": round(
            mean([sum(len(line) for line in s.contexts[:3]) for s in samples])
        ),
        "misses": [s.question for s in samples if not _found([s])["@3"]],
    }


def markdown(results: dict[str, dict]) -> str:
    """The report for `results`, which are by backend."""
    first = next(iter(results.values()))
    lines = [
        "# Retrieval eval",
        "",
        f"{first['questions']} questions over three seeded 60-day histories "
        f"(about {first['mean_notes']} notes, {first['mean_memory_chars']:,} characters), "
        "the same for every memory backend.",
        "",
        "| Backend | Questions | found in top 1 | top 3 | top 5 |",
        "|---|---|---|---|---|",
    ]
    for backend, result in results.items():
        for kind, values in {"all": result["recall"], **result["by_kind"]}.items():
            shares = " | ".join(f"{v:.0%}" for v in values.values())
            lines.append(f"| `{backend}` | {kind} | {shares} |")
    for backend, result in results.items():
        lines += [
            "",
            f"## `{backend}`",
            "",
            f"For updated facts, the top line held an outdated value in "
            f"{result['stale_on_top']:.0%} of questions.",
            f"The top three lines average {result['mean_chars_shown_top3']} characters, against "
            f"{result['mean_memory_chars']:,} for the whole memory.",
            "",
            "Questions missed in the top 3: "
            + (", ".join(sorted(set(result["misses"]))) or "none")
            + ".",
        ]
    return "\n".join([*lines, ""])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()
    results = {backend: run(args.days, backend=backend) for backend in memory_setup.LOCATION}
    text = markdown(results)
    print(text)
    if not args.no_save:
        REPORTS.mkdir(exist_ok=True)
        (REPORTS / "retrieval.json").write_text(json.dumps(results, indent=2) + "\n")
        (REPORTS / "retrieval.md").write_text(text)
