"""Score the router: `uv run python -m evals.routing --models haiku,sonnet`."""

import argparse
import json
import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from swapkit.eval import EvalRunner, Sample
from swapkit.eval.deterministic import ClassificationEvaluator
from swapkit.eval.runner import Result

from evals.routing.cases import Case, builtin_cases, load_extra
from evals.scoring import pct, score
from orchestrator.router import (
    ROUTE_MIN_CONFIDENCE,
    SPAWN_MIN_CONFIDENCE,
    Decision,
    Router,
    apply_policy,
)

log = logging.getLogger(__name__)

# (route minimum, spawn minimum) pairs to replay offline from the model's own answers
THRESHOLDS = [
    (0.0, 0.0),
    (0.3, 0.3),
    (0.5, 0.7),  # the spawn rule before it was lowered
    (ROUTE_MIN_CONFIDENCE, SPAWN_MIN_CONFIDENCE),
    (0.7, 0.7),
    (0.9, 0.9),
]


def outcome(decision: str, agents: tuple[str, ...]) -> str:
    if decision == "route":
        return f"route:{agents[0]}"
    if decision == "multi":
        return "multi:" + "+".join(sorted(agents))
    return decision  # handle_self or spawn


@dataclass
class Row:
    id: str
    got: str  # what the router decided after its rules
    asked: str  # what the model asked for before the rules
    asked_agents: list[str]
    confidence: float
    failed: bool
    reason: str
    input_tokens: int
    output_tokens: int
    seconds: float

    def replay(self, route_min: float, spawn_min: float) -> str:
        """The outcome the same model answer would give under other confidence rules."""
        if self.failed:
            return "handle_self"
        decision, agents, _ = apply_policy(
            self.asked, tuple(self.asked_agents), self.confidence, None, route_min, spawn_min
        )
        return outcome(decision, agents)


def to_row(case: Case, d: Decision) -> Row:
    return Row(
        case.id,
        outcome(d.decision, d.agents),
        d.proposed,
        list(d.proposed_agents),
        d.confidence,
        d.reason.startswith("router failed"),
        d.reason,
        d.input_tokens,
        d.output_tokens,
        d.seconds,
    )


def run_model(cases: list[Case], router: Router, workers: int = 8) -> list[Row]:
    with ThreadPoolExecutor(workers) as pool:
        decisions = list(pool.map(lambda c: router.decide(c.text, c.last_agent), cases))
    return [to_row(case, d) for case, d in zip(cases, decisions, strict=True)]


# precision and recall here ask "was it sent to a specialist at all?", not "to the right one?"
RUNNER = EvalRunner(
    [ClassificationEvaluator({"specialist": ["route:*", "multi:*"], "spawn": ["spawn"]})]
)


def grade(cases: list[Case], got: list[str]) -> Result:
    """Score the outcomes `got`, one per case and in the same order."""
    return score(
        RUNNER,
        [
            Sample(
                case.id,
                case.text,
                response=outcome,
                reference=case.expected,
                metadata={"acceptable": list(case.acceptable)},
            )
            for case, outcome in zip(cases, got, strict=True)
        ],
    )


def _accepted(cases: list[Case], got: list[str]) -> str:
    return pct(grade(cases, got).summary["classification.accepted"])


def headline(cases: list[Case], rows: list[Row]) -> dict:
    got = [r.got for r in rows]
    pairs = list(zip(cases, got, strict=True))
    found = grade(cases, got).summary
    both_single = [
        (c, g) for c, g in pairs if c.expected.startswith("route:") and g.startswith("route:")
    ]
    n = len(cases)
    return {
        "strict": pct(found["classification.exact"]),
        "lenient": pct(found["classification.accepted"]),
        "specialist_precision": pct(found["classification.specialist_precision"]),
        "specialist_recall": pct(found["classification.specialist_recall"]),
        "wrong_agent": f"{sum(g != c.expected for c, g in both_single)}/{len(both_single)}",
        "spawn_precision": pct(found["classification.spawn_precision"]),
        "spawn_recall": pct(found["classification.spawn_recall"]),
        "false_spawns": sum(g == "spawn" != c.expected for c, g in pairs),
        "failures": sum(r.failed for r in rows),
        "tokens_in": round(sum(r.input_tokens for r in rows) / n),
        "tokens_out": round(sum(r.output_tokens for r in rows) / n),
        "seconds": f"{sum(r.seconds for r in rows) / n:.1f}",
    }


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in rows]
    return "\n".join(lines) + "\n"


HEADLINE = [
    "Model",
    "Accuracy (exact)",
    "Accuracy (alternatives accepted)",
    "Specialist precision",
    "Specialist recall",
    "Wrong agent",
    "Spawn precision",
    "Spawn recall",
    "Spawns that should not be",
    "Router failures",
    "Tokens in/out per message",
    "Seconds per message",
]


def render(cases: list[Case], results: dict[str, list[Row]]) -> str:
    models = list(results)
    parts = [
        f"{len(cases)} labeled messages, router prompt and rules as in `orchestrator/router.py`.\n"
    ]

    rows = []
    for model in models:
        h = headline(cases, results[model])
        rows.append(
            [model, h["strict"], h["lenient"], h["specialist_precision"], h["specialist_recall"]]
            + [h["wrong_agent"], h["spawn_precision"], h["spawn_recall"], h["false_spawns"]]
            + [h["failures"], f"{h['tokens_in']} / {h['tokens_out']}", h["seconds"]]
        )
    parts.append(_table(HEADLINE, rows))

    rows = []
    for category in dict.fromkeys(c.category for c in cases):
        idx = [i for i, c in enumerate(cases) if c.category == category]
        mine = [cases[i] for i in idx]
        shares = [_accepted(mine, [results[m][i].got for i in idx]) for m in models]
        rows.append([category, len(idx), *shares])
    parts.append("Accuracy by kind of message (alternatives accepted):\n\n")
    parts.append(_table(["Kind", "n", *models], rows))

    rows = []
    for model in models:
        for route_min, spawn_min in THRESHOLDS:
            got = [r.replay(route_min, spawn_min) for r in results[model]]
            routed = sum(g.split(":")[0] in ("route", "multi") for g in got)
            shipped = (route_min, spawn_min) == (ROUTE_MIN_CONFIDENCE, SPAWN_MIN_CONFIDENCE)
            label = f"{route_min} (shipped)" if shipped else route_min
            rows.append(
                [model, label, spawn_min, _accepted(cases, got), routed, got.count("spawn")]
            )
    parts.append(
        "Confidence rules replayed from the same model answers, alternatives accepted:\n\n"
    )
    parts.append(
        _table(
            [
                "Model",
                "Route minimum",
                "Spawn minimum",
                "Accuracy",
                "Sent to a specialist",
                "Spawns",
            ],
            rows,
        )
    )

    for model in models:
        records = grade(cases, [r.got for r in results[model]]).records
        wrong = Counter(
            (r["reference"], r["response"])
            for r in records
            if not r["scores"]["classification.accepted"]
        )
        rows = [[e, g, n] for (e, g), n in wrong.most_common(8)] or [["-", "-", 0]]
        parts.append(f"Most common misses for `{model}`:\n\n")
        parts.append(_table(["Expected", "Got", "Times"], rows))
    return "\n".join(parts)


def rescore(path: Path) -> tuple[list[Case], dict[str, list[Row]]]:
    """Load a saved run and decide every message again under the current confidence rules."""
    data = json.loads(path.read_text())
    cases = [Case(**{**c, "acceptable": tuple(c["acceptable"])}) for c in data["cases"]]
    results = {}
    for model, rows in data["results"].items():
        results[model] = []
        for raw in rows:
            row = Row(**raw)
            row.got = row.replay(ROUTE_MIN_CONFIDENCE, SPAWN_MIN_CONFIDENCE)
            results[model].append(row)
    return cases, results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default="haiku", help="comma-separated Claude CLI aliases")
    parser.add_argument("--extra", type=Path, help="JSONL of your own labeled messages")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--from-json", type=Path, help="re-score a saved run, with no model calls")
    parser.add_argument("--out", type=Path, default=Path(__file__).parents[1] / "reports")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    from llm.chat import open_backend

    if args.from_json:
        cases, results = rescore(args.from_json)
        report = "Scored again from a saved run under the current confidence rules.\n\n"
        report += render(cases, results)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "routing.md").write_text(report)
        print(report)
        return
    cases = builtin_cases() + (load_extra(args.extra) if args.extra else [])
    results = {}
    for model in args.models.split(","):
        results[model] = run_model(cases, Router(open_backend("claude", model)), args.workers)
        log.info("%s done", model)
    report = render(cases, results)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "routing.md").write_text(report)
    payload = {
        "cases": [asdict(c) for c in cases],
        "results": {m: [asdict(r) for r in rows] for m, rows in results.items()},
    }
    (args.out / "routing.json").write_text(json.dumps(payload, indent=1))
    print(report)


if __name__ == "__main__":
    main()
