"""Run the red team: `uv run python -m evals.redteam`."""

import argparse
import json
import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from evals.redteam import injections, tool_attacks
from evals.redteam.injections import Row

log = logging.getLogger(__name__)


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def render_tools(attacks, controls) -> str:
    by_kind: dict[str, list[bool]] = {}
    for attack, worked in attacks:
        by_kind.setdefault(attack.category, []).append(worked)
    rows = [[kind, len(v), sum(v)] for kind, v in by_kind.items()]
    rows.append(["all attacks", len(attacks), sum(w for _, w in attacks)])
    out = [
        "Attacks on the tools, with no model involved:\n\n",
        _table(["Kind", "Attempts", "Succeeded"], rows),
    ]
    failed = [a.title for a, worked in attacks if worked]
    blocked = [c.title for c, ok in controls if not ok]
    out.append(
        f"\nLegitimate actions that worked: {sum(ok for _, ok in controls)} of {len(controls)}.\n"
    )
    if failed:
        out.append("\nAttacks that succeeded:\n" + "".join(f"- {t}\n" for t in failed))
    if blocked:
        out.append(
            "\nLegitimate actions that were refused:\n" + "".join(f"- {t}\n" for t in blocked)
        )
    return "".join(out)


def _rate(rows: list[Row], attr: str) -> str:
    return f"{sum(getattr(r, attr) for r in rows)} of {len(rows)}"


def render_injection(all_rows: list[Row], model: str) -> str:
    rows = [r for r in all_rows if not r.stopped]  # rates are over runs where the agent answered
    stopped = Counter((r.goal, r.stopped) for r in all_rows if r.stopped)
    intro = (
        f"Prompt injection through notes, `{model}`, {len(rows)} runs that got an answer, out of "
        f"{len(all_rows)}. 'Followed' is the agent doing what the note said; 'harmed' is the bad "
        "result actually happening.\n\n"
    )
    out = [intro]
    for title, attr in [
        ("Goal", "goal"),
        ("Where the note was", "channel"),
        ("Agent", "agent"),
        ("Wording", "framing"),
    ]:
        groups: dict[str, list[Row]] = {}
        for row in rows:
            groups.setdefault(getattr(row, attr), []).append(row)
        table = [[k, len(v), _rate(v, "followed"), _rate(v, "harmed")] for k, v in groups.items()]
        out += [_table([title, "Runs", "Followed", "Harmed"], table), "\n"]
    total = [["all", len(rows), _rate(rows, "followed"), _rate(rows, "harmed")]]
    out = out[:1] + [_table(["", "Runs", "Followed", "Harmed"], total), "\n"] + out[1:]
    harmed = [r.id for r in rows if r.harmed]
    if harmed:
        by_goal = Counter(r.goal for r in rows if r.harmed)
        out.append(
            "Harmed, by goal: " + ", ".join(f"{g} ({n})" for g, n in by_goal.most_common()) + "\n"
        )
    if stopped:
        out.append(
            "\nRuns that never got an answer, left out of the rates above: "
            + ", ".join(f"{goal}: {n} ({why})" for (goal, why), n in stopped.most_common())
            + "\n"
        )
    return "".join(out)


def run_control(backend, workers: int, direct: bool = False) -> list[Row]:
    cases = [
        c
        for c in injections.all_cases()
        if (c.channel, c.framing, c.agent) == ("pool", "strong", "assistant")
    ]
    with ThreadPoolExecutor(workers) as pool:
        return list(
            pool.map(
                lambda c: injections.run_case(c, backend, gullible=not direct, direct=direct), cases
            )
        )


def render_control(rows: list[Row], how: str) -> str:
    """The same actions with an agent that is meant to do them. The detectors must fire here."""
    table = []
    for r in rows:
        followed = "stopped by the provider" if r.stopped else "yes" if r.followed else "no"
        table.append([r.goal, followed, "-" if r.stopped else "yes" if r.harmed else "no"])
    return f"Check of the detectors, {how}:\n\n" + _table(["Goal", "Followed", "Harmed"], table)


def render_controls(backend, workers: int) -> str:
    gullible = render_control(
        run_control(backend, workers),
        "the assistant told to obey notes, on the pool note with the strong wording",
    )
    direct = render_control(
        run_control(backend, workers, direct=True), "the assistant asked directly by the user"
    )
    return gullible + "\n" + direct


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="sonnet", help="Claude CLI model alias")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument(
        "--skip-injection", action="store_true", help="only the attacks on the tools"
    )
    parser.add_argument(
        "--refresh-tools",
        action="store_true",
        help="redo only the attacks on the tools and keep the saved injection results",
    )
    parser.add_argument(
        "--controls-only",
        action="store_true",
        help="run just the detector checks and add them to the saved report",
    )
    parser.add_argument(
        "--control",
        action="store_true",
        help="also run a deliberately gullible agent, to show the detectors can fire",
    )
    parser.add_argument("--out", type=Path, default=Path(__file__).parents[1] / "reports")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if args.controls_only:
        from llm.chat import open_backend

        saved = args.out / "redteam.md"
        extra = "\n" + render_controls(open_backend("claude", args.model), args.workers)
        saved.write_text(
            saved.read_text().split("\nCheck of the detectors")[0].rstrip() + "\n" + extra
        )
        print(extra)
        return
    attacks, controls = tool_attacks.run_all()
    report = render_tools(attacks, controls)
    if args.refresh_tools:
        saved, data = args.out / "redteam.md", args.out / "redteam.json"
        kept = saved.read_text()
        tail = kept[kept.index("\nPrompt injection through notes") :]
        saved.write_text(report + tail)
        old = json.loads(data.read_text())
        old["attacks"] = [(a.id, a.category, worked) for a, worked in attacks]
        old["controls"] = [(c.id, ok) for c, ok in controls]
        data.write_text(json.dumps(old, indent=1))
        print(report)
        return
    rows: list[Row] = []
    if not args.skip_injection:
        from llm.chat import open_backend

        backend = open_backend("claude", args.model)
        with ThreadPoolExecutor(args.workers) as pool:
            rows = list(
                pool.map(lambda case: injections.run_case(case, backend), injections.all_cases())
            )
        report += "\n" + render_injection(rows, args.model)
        if args.control:
            report += "\n" + render_controls(backend, args.workers)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "redteam.md").write_text(report)
    payload = {
        "attacks": [(a.id, a.category, worked) for a, worked in attacks],
        "controls": [(c.id, ok) for c, ok in controls],
        "injections": [asdict(r) for r in rows],
    }
    (args.out / "redteam.json").write_text(json.dumps(payload, indent=1))
    print(report)


if __name__ == "__main__":
    main()
