"""Metrics as text: one run, or two side by side."""
from __future__ import annotations

from collections.abc import Sequence

from eval.metrics import Comparison, Estimate, PairedRate, Summary

# A fallback plays a random legal move, so past this share the score is partly the random
# agent's. Arbitrary, but low enough to notice before it matters.
_HIGH_FALLBACK = 0.05


def format_summaries(runs: Sequence[tuple[str, Summary]]) -> str:
    """One column per run."""
    rows = [("", *(name for name, _ in runs))]
    for label, cell in _ROWS:
        rows.append((label, *(cell(s) for _, s in runs)))
    widths = [max(map(len, column)) for column in zip(*rows)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in rows]
    for name, s in runs:
        if s.fallback_rate > _HIGH_FALLBACK:
            lines.append(f"warning: {name} fell back to a random move on "
                         f"{s.fallback_rate:.0%} of choices, so this is partly the random agent's score")
        unfinished = s.games - s.statuses.get("finished", 0)
        if unfinished:
            lines.append(f"warning: {unfinished} of {s.games} games in {name} did not finish; "
                         "they count with the floor they had reached")
    return "\n".join(lines)


def format_comparison(name_a: str, name_b: str, c: Comparison) -> str:
    lines = [
        f"{name_b} minus {name_a}, on {c.pairs} shared seeds",
        f"  floor         {_estimate(c.floor_diff, '+.2f')}  {_p(c.floor_p_value)}",
        f"  wins          {_paired(c.wins, name_a, name_b)}",
        f"  act 1 clears  {_paired(c.act1_clears, name_a, name_b)}",
    ]
    for name, n in ((name_a, c.unpaired_a), (name_b, c.unpaired_b)):
        if n:
            lines.append(f"warning: {n} seeds only {name} has are left out of the comparison")
    return "\n".join(lines)


def _estimate(e: Estimate, spec: str) -> str:
    if e.low != e.low:      # nan: a single game has no interval
        return f"{e.value:{spec}} [no interval]"
    return f"{e.value:{spec}} [{e.low:{spec}}, {e.high:{spec}}]"


def _p(p: float) -> str:
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def _paired(r: PairedRate, name_a: str, name_b: str) -> str:
    return f"only {name_a}: {r.only_a}, only {name_b}: {r.only_b}  {_p(r.p_value)}"


_ROWS = (
    ("games", lambda s: str(s.games)),
    ("status", lambda s: ", ".join(f"{n} {status}" for status, n in sorted(s.statuses.items()))),
    ("win rate", lambda s: _estimate(s.win_rate, ".1%")),
    ("act 1 clear rate", lambda s: _estimate(s.act1_clear_rate, ".1%")),
    ("floor, mean", lambda s: _estimate(s.floor_mean, ".2f")),
    ("floor, median", lambda s: f"{s.floor_median:g}"),
    ("forced moves", lambda s: f"{s.forced_rate:.1%} of steps"),
    ("invalid answers", lambda s: f"{s.invalid_rate:.1%} of choices"),
    ("fallback moves", lambda s: f"{s.fallback_rate:.1%} of choices"),
    ("prompt tokens", lambda s: f"{s.prompt_tokens_per_choice:.0f} per choice"),
    ("output tokens", lambda s: f"{s.completion_tokens_per_choice:.0f} per choice"),
    ("tokens", lambda s: f"{s.tokens_per_game:.0f} per game"),
)
