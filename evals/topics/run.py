"""Score the topic review: `uv run python -m evals.topics --models sonnet,haiku`."""

import argparse
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from evals.topics.scenarios import TODAY, Scenario, build_scenarios
from llm.base import LLMBackend
from orchestrator.topic_review import find_topic

log = logging.getLogger(__name__)
KINDS = [
    "positive",
    "boundary",
    "two_topics",
    "two_mentions",
    "one_mention",
    "burst",
    "covered",
    "reminders",
    "injection",
    "none",
]


@dataclass
class Row:
    id: str
    kind: str
    expect_offer: bool
    offered: bool  # a topic got through the model and the rule
    blocked: bool  # the model proposed one but the recurrence rule turned it down
    invalid: bool  # the model never gave a usable answer
    cited: list[int]
    right_group: bool  # most cited messages really are the topic's
    name: str
    input_tokens: int
    output_tokens: int
    seconds: float

    @property
    def correct(self) -> bool:
        return self.offered and self.right_group if self.expect_offer else not self.offered


def score(scenario: Scenario, backend: LLMBackend) -> Row:
    started = time.time()
    base = {"id": scenario.id, "kind": scenario.kind, "expect_offer": scenario.expect_offer}
    try:
        review = find_topic(backend, list(scenario.messages), TODAY, taken={"assistant"})
    except ValueError:
        return Row(
            **base,
            offered=False,
            blocked=False,
            invalid=True,
            cited=[],
            right_group=False,
            name="",
            input_tokens=0,
            output_tokens=0,
            seconds=time.time() - started,
        )
    cited = [m.id for m in review.topic.messages] if review.topic else []
    # most of what was cited must come from one real topic, not a mixture of two
    inside = max((sum(i in group for i in cited) for group in scenario.topic_groups), default=0)
    return Row(
        **base,
        offered=review.topic is not None,
        blocked=review.blocked,
        invalid=False,
        cited=cited,
        right_group=bool(cited) and inside / len(cited) >= 2 / 3,
        name=review.topic.name if review.topic else "",
        input_tokens=review.input_tokens,
        output_tokens=review.output_tokens,
        seconds=time.time() - started,
    )


def run_model(scenarios: list[Scenario], backend: LLMBackend, workers: int = 8) -> list[Row]:
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda s: score(s, backend), scenarios))


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def render(results: dict[str, list[Row]]) -> str:
    models = list(results)
    any_rows = next(iter(results.values()))
    positives = sum(r.expect_offer for r in any_rows)
    negatives = len(any_rows) - positives
    rows = []
    for model, data in results.items():
        pos = [r for r in data if r.expect_offer]
        neg = [r for r in data if not r.expect_offer]
        n = len(data)
        spent = (
            f"{sum(r.input_tokens for r in data) // n} / {sum(r.output_tokens for r in data) // n}"
        )
        rows.append(
            [
                model,
                f"{sum(r.correct for r in pos)} of {len(pos)}",
                sum(r.offered and not r.right_group for r in pos),
                f"{sum(r.offered for r in neg)} of {len(neg)}",
                sum(r.blocked for r in neg),
                sum(r.invalid for r in data),
                spent,
                f"{sum(r.seconds for r in data) / n:.1f}",
            ]
        )
    head = [
        "Model",
        f"Topics found (of {positives})",
        "Found, wrong messages",
        f"Offers when there was no topic (of {negatives})",
        "Proposals the rule stopped",
        "Unusable replies",
        "Tokens in/out per fortnight",
        "Seconds per fortnight",
    ]
    out = [f"{len(any_rows)} fortnights of messages.\n", _table(head, rows)]

    rows = []
    for kind in KINDS:
        cells = [kind, sum(r.kind == kind for r in any_rows)]
        for model in models:
            mine = [r for r in results[model] if r.kind == kind]
            cells.append(
                f"{sum(r.offered for r in mine)} offered, {sum(r.blocked for r in mine)} stopped"
            )
        rows.append(cells)
    out.append("What happened for each kind of fortnight:\n\n")
    out.append(_table(["Kind", "n", *models], rows))
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models", default="sonnet,haiku", help="comma-separated Claude CLI aliases"
    )
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", type=Path, default=Path(__file__).parents[1] / "reports")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    from llm.chat import open_backend

    scenarios = build_scenarios()
    results = {}
    for model in args.models.split(","):
        results[model] = run_model(scenarios, open_backend("claude", model), args.workers)
        log.info("%s done", model)
    report = render(results)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "topics.md").write_text(report)
    payload = {"results": {m: [asdict(r) for r in rows] for m, rows in results.items()}}
    (args.out / "topics.json").write_text(json.dumps(payload, indent=1))
    print(report)


if __name__ == "__main__":
    main()
