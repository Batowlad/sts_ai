"""Compare two runs seed by seed.

    python -m eval.compare results/A results/B      # differences are B minus A

Reads only, so it is safe on runs that are still going.
"""
from __future__ import annotations

import argparse

from agent.storage import SavedRun, differences, experiment, read_run
from eval.metrics import compare, summarize
from eval.report import format_comparison, format_summaries


def _versions(run: SavedRun) -> dict:
    """From the run's last session, plus the policy identity."""
    session = run.meta["sessions"][-1]
    return {**{f"policy {k}": v for k, v in run.meta["policy"].items()},
            **{k: v for k, v in session.items() if k != "started"}}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.compare",
                                     description="Compare two runs on the seeds they share.")
    parser.add_argument("a", help="run directory, the baseline")
    parser.add_argument("b", help="run directory")
    args = parser.parse_args(argv)

    try:
        a, b = read_run(args.a), read_run(args.b)
        comparison = compare(a.games, b.games)
        summaries = [(a.name, summarize(a.games)), (b.name, summarize(b.games))]
    except (ValueError, FileNotFoundError) as exc:
        raise SystemExit(f"error: {exc}") from None

    print(format_summaries(summaries) + "\n")
    print(format_comparison(a.name, b.name, comparison) + "\n")
    # A result only means something if you know what was varied.
    settings = differences(experiment(a.config), experiment(b.config))
    print("settings that differ: " + (", ".join(settings) or "none"))
    versions = differences(_versions(a), _versions(b))
    if versions:
        print("versions that differ: " + ", ".join(versions))


if __name__ == "__main__":
    main()
