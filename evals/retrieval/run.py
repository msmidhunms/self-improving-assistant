"""Does memory search find the right line? `uv run python -m evals.retrieval`

Uses the memory benchmark's synthetic history: a scripted agent writes 60 days of facts,
updates, repeats and small talk into messy notes, with no dreaming. Each benchmark
question is then searched, and a question counts as found when a line holding the
current answer is among the top k. No model is called, so this runs free and in seconds.

It also reports how much of the memory the agent would have to read to see the same
answer without search, since that is what search saves.
"""

import argparse
import json
import tempfile
from pathlib import Path

from core import search
from core.memory import Memory
from evals.memory.history import NoteWriter, build_history

KS = (1, 3, 5)
REPORTS = Path(__file__).parents[1] / "reports"


def run(days: int = 60, seeds: tuple[int, ...] = (7, 11, 23)) -> dict:
    rows = []
    for seed in seeds:
        history = build_history(days, seed)
        with tempfile.TemporaryDirectory() as folder:
            memory = Memory(Path(folder) / "agent")
            writer = NoteWriter(memory, seed)
            for day in range(1, days + 1):
                for event in history.events[day]:
                    writer.save(event)
            total_chars = sum(len(n.content) for n in memory.notes())
            notes = len(memory.names())
            for probe in history.probes:
                hits = search.search(memory, probe.question, k=max(KS))
                rank = next(
                    (i + 1 for i, h in enumerate(hits) if probe.correct.lower() in h.text.lower()),
                    None,
                )
                top_is_stale = bool(hits) and any(
                    old.lower() in hits[0].text.lower() for old in probe.stale
                )
                rows.append(
                    {
                        "seed": seed,
                        "kind": probe.kind,
                        "question": probe.question,
                        "rank": rank,
                        "top_is_stale": top_is_stale,
                        "chars_shown": sum(len(h.text) for h in hits[:3]),
                        "memory_chars": total_chars,
                        "notes": notes,
                    }
                )
    return summarise(rows)


def summarise(rows: list[dict]) -> dict:
    def recall(subset: list[dict], k: int) -> float:
        return round(sum(r["rank"] is not None and r["rank"] <= k for r in subset) / len(subset), 3)

    kinds = sorted({r["kind"] for r in rows})
    return {
        "questions": len(rows),
        "recall": {f"@{k}": recall(rows, k) for k in KS},
        "by_kind": {
            kind: {f"@{k}": recall([r for r in rows if r["kind"] == kind], k) for k in KS}
            for kind in kinds
        },
        "stale_on_top": round(
            sum(r["top_is_stale"] for r in rows if r["kind"] == "updated")
            / max(1, sum(r["kind"] == "updated" for r in rows)),
            3,
        ),
        "mean_notes": round(sum(r["notes"] for r in rows) / len(rows), 1),
        "mean_memory_chars": round(sum(r["memory_chars"] for r in rows) / len(rows)),
        "mean_chars_shown_top3": round(sum(r["chars_shown"] for r in rows) / len(rows)),
        "misses": [r["question"] for r in rows if r["rank"] is None or r["rank"] > 3],
    }


def markdown(result: dict) -> str:
    lines = [
        "# Retrieval eval",
        "",
        f"{result['questions']} questions over three seeded 60-day histories "
        f"(about {result['mean_notes']} notes, {result['mean_memory_chars']:,} characters).",
        "",
        "| Questions | found in top 1 | top 3 | top 5 |",
        "|---|---|---|---|",
        "| all | " + " | ".join(f"{v:.0%}" for v in result["recall"].values()) + " |",
    ]
    for kind, values in result["by_kind"].items():
        lines.append(f"| {kind} | " + " | ".join(f"{v:.0%}" for v in values.values()) + " |")
    lines += [
        "",
        f"For updated facts, the top line held an outdated value in "
        f"{result['stale_on_top']:.0%} of questions.",
        f"The top three lines average {result['mean_chars_shown_top3']} characters, against "
        f"{result['mean_memory_chars']:,} for the whole memory.",
        "",
        "Questions missed in the top 3: "
        + (", ".join(sorted(set(result["misses"]))) or "none")
        + ".",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--no-save", action="store_true")
    args = parser.parse_args()
    result = run(args.days)
    text = markdown(result)
    print(text)
    if not args.no_save:
        REPORTS.mkdir(exist_ok=True)
        (REPORTS / "retrieval.json").write_text(json.dumps(result, indent=2) + "\n")
        (REPORTS / "retrieval.md").write_text(text)
