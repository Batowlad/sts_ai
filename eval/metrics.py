"""Statistics over finished runs: `summarize` one, `compare` two on the same seeds.

    summarize(RunStore(...).games())
    compare(games_a, games_b)           # differences are b - a

Pure functions over GameRecords: no engine, no model, no files. eval/eval_plan.md explains
the choice of statistics.

Every game counts, including the ones that didn't finish: a truncated or hung game scores
the floor it had reached and is not a win. Dropping them would bias the numbers if a
policy's play is what causes them, so read `statuses` next to every result.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from scipy import stats

if TYPE_CHECKING:       # importing the runner would load the engine
    from agent.runner import GameRecord

_BOOTSTRAP_SEED = 0     # the same games always give the same interval


@dataclass(frozen=True, slots=True)
class Estimate:
    """A value with its 95% confidence interval."""

    value: float
    low: float
    high: float


@dataclass(frozen=True, slots=True)
class Summary:
    games: int
    statuses: dict[str, int]
    wins: int
    win_rate: Estimate
    act1_clears: int                # beat the act 1 boss
    act1_clear_rate: Estimate
    floor_median: float
    floor_mean: Estimate
    forced_rate: float              # steps with one legal move, played without the policy
    # Per choice, i.e. per step the policy was asked about:
    invalid_rate: float
    fallback_rate: float            # a high one means you measured the random agent
    prompt_tokens_per_choice: float
    completion_tokens_per_choice: float
    tokens_per_game: float          # prompt + completion


@dataclass(frozen=True, slots=True)
class PairedRate:
    """A yes/no outcome on the same seeds. Only seeds where the arms differ carry
    information, so `p_value` is an exact binomial test on those (exact McNemar)."""

    only_a: int
    only_b: int
    p_value: float


@dataclass(frozen=True, slots=True)
class Comparison:
    pairs: int
    unpaired_a: int                 # seeds only one arm has; left out of everything below
    unpaired_b: int
    floor_diff: Estimate            # mean of b - a per seed
    floor_p_value: float            # Wilcoxon signed-rank
    wins: PairedRate
    act1_clears: PairedRate


def summarize(games: Sequence[GameRecord]) -> Summary:
    if not games:
        raise ValueError("no games to summarize")
    _by_seed(games)                 # rejects repeated seeds
    n = len(games)
    steps = sum(g.steps for g in games)
    forced = sum(g.forced for g in games)
    choices = steps - forced
    wins = sum(map(_won, games))
    clears = sum(map(_cleared_act1, games))
    floors = [g.floor for g in games]
    prompt = sum(g.prompt_tokens for g in games)
    completion = sum(g.completion_tokens for g in games)

    def per_choice(total: int) -> float:
        return total / choices if choices else 0.0

    return Summary(
        games=n,
        statuses=dict(Counter(g.status for g in games)),
        wins=wins,
        win_rate=_rate(wins, n),
        act1_clears=clears,
        act1_clear_rate=_rate(clears, n),
        floor_median=float(np.median(floors)),
        floor_mean=_mean(floors),
        forced_rate=forced / steps if steps else 0.0,
        invalid_rate=per_choice(sum(g.invalid for g in games)),
        fallback_rate=per_choice(sum(g.fallbacks for g in games)),
        prompt_tokens_per_choice=per_choice(prompt),
        completion_tokens_per_choice=per_choice(completion),
        tokens_per_game=(prompt + completion) / n,
    )


def compare(a: Sequence[GameRecord], b: Sequence[GameRecord]) -> Comparison:
    """Paired by seed, which cancels most of the luck of which run a seed deals."""
    by_seed_a, by_seed_b = _by_seed(a), _by_seed(b)
    shared = sorted(by_seed_a.keys() & by_seed_b.keys())
    if not shared:
        raise ValueError("the two runs have no seed in common")
    pairs = [(by_seed_a[s], by_seed_b[s]) for s in shared]
    diffs = [y.floor - x.floor for x, y in pairs]
    return Comparison(
        pairs=len(pairs),
        unpaired_a=len(by_seed_a) - len(pairs),
        unpaired_b=len(by_seed_b) - len(pairs),
        floor_diff=_mean(diffs),
        # Undefined when no seed differs; that is no evidence at all, so p = 1.
        floor_p_value=float(stats.wilcoxon(diffs).pvalue) if any(diffs) else 1.0,
        wins=_paired_rate([(_won(x), _won(y)) for x, y in pairs]),
        act1_clears=_paired_rate([(_cleared_act1(x), _cleared_act1(y)) for x, y in pairs]),
    )


def _won(game: GameRecord) -> bool:
    return game.outcome == "PLAYER_VICTORY"


def _cleared_act1(game: GameRecord) -> bool:
    return game.act > 1


def _by_seed(games: Sequence[GameRecord]) -> dict[int, GameRecord]:
    by_seed = {g.seed: g for g in games}
    if len(by_seed) != len(games):
        raise ValueError("a seed appears twice in one run")
    return by_seed


def _rate(k: int, n: int) -> Estimate:
    """Wilson interval: unlike mean ± SE it still says something at 0 wins."""
    ci = stats.binomtest(k, n).proportion_ci(method="wilson")
    return Estimate(k / n, float(ci.low), float(ci.high))


def _mean(values: Sequence[float]) -> Estimate:
    """Bootstrap interval, since floors are lumpy: deaths cluster at elites and bosses."""
    mean = float(np.mean(values))
    if len(values) < 2:
        return Estimate(mean, float("nan"), float("nan"))   # one game says nothing about spread
    if len(set(values)) == 1:
        return Estimate(mean, mean, mean)       # BCa divides by the spread
    # sorted: games are saved in the order they ended, which must not move the interval.
    ci = stats.bootstrap((sorted(values),), np.mean, method="BCa",
                         rng=np.random.default_rng(_BOOTSTRAP_SEED)).confidence_interval
    return Estimate(mean, float(ci.low), float(ci.high))


def _paired_rate(pairs: list[tuple[bool, bool]]) -> PairedRate:
    only_a = sum(x and not y for x, y in pairs)
    only_b = sum(y and not x for x, y in pairs)
    differ = only_a + only_b
    p = float(stats.binomtest(only_a, differ).pvalue) if differ else 1.0
    return PairedRate(only_a, only_b, p)
