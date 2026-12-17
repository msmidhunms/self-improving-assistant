"""Run swapkit evaluators for the evals here."""

from swapkit.eval import EvalRunner, Sample
from swapkit.eval.runner import Result


def score(runner: EvalRunner, samples: list[Sample]) -> Result:
    result = runner.run(samples)
    if result.errors:  # the runner carries on without the scores that failed
        raise RuntimeError(f"could not score: {result.errors}")
    return result


def pct(share: float | None) -> str:
    return "-" if share is None else f"{share:.0%}"
