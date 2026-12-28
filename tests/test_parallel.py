"""Tests for playing many games at once in worker processes.

    python tests/test_parallel.py
"""
import contextlib
import io
import multiprocessing as mp
import os
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.interface import Completion
from agent.parallel import play_seeds
from agent.random_policy import RandomPolicy
from agent.runner import Game, run_episode
from agent.storage import RunStore
from configs.config import RunConfig

CFG = RunConfig()
SEEDS = list(range(100, 112))
BAD = 103               # the seed the broken games below break on
BAD_STEP = 5


# Module level, so the worker processes can import them.
class HangingGame(Game):
    def play(self, key):
        if (self.seed, self.played) == (BAD, BAD_STEP):
            while True:
                pass
        return super().play(key)


class HangingStart(Game):
    def __init__(self, seed, cfg):
        super().__init__(seed, cfg)
        if seed == BAD:
            time.sleep(1000)


class CrashingGame(Game):
    def play(self, key):
        if (self.seed, self.played) == (BAD, BAD_STEP):
            os._exit(42)        # no exception, no goodbye: what a segfault looks like
        return super().play(key)


class BuggyGame(Game):
    def play(self, key):
        raise ZeroDivisionError("our bug")


class CountingPolicy(RandomPolicy):
    def __init__(self):
        super().__init__()
        self.batches = []

    def act_batch(self, queries):
        self.batches.append(len(queries))
        return super().act_batch(queries)


def _play(tmp, policy=None, seeds=SEEDS, cfg=CFG, **kwargs) -> RunStore:
    with contextlib.redirect_stdout(io.StringIO()):
        store = RunStore(tmp, cfg, {})
    play_seeds(seeds, policy or RandomPolicy(), cfg, store, **{"concurrency": 4, **kwargs})
    return store


def _by_seed(store):
    games = {g.seed: replace(g, wall_time=0) for g in store.games()}
    steps = {s: [r for r in store.steps() if r.seed == s] for s in games}
    return games, steps


def _expected(seeds=SEEDS):
    """The same games played one at a time in this process."""
    played = [run_episode(s, RandomPolicy(), CFG) for s in seeds]
    return ({g.seed: replace(g, wall_time=0) for g, _ in played},
            {g.seed: steps for g, steps in played})


def test_same_games_as_one_at_a_time(tmp):
    policy = CountingPolicy()
    store = _play(tmp, policy)
    assert _by_seed(store) == _expected()
    assert max(policy.batches) == 4                     # really batched, never over the limit
    assert sum(policy.batches) == sum(not s.forced for s in store.steps())
    # Refilled as games end: only the last games may leave the batch under-full for long.
    assert sum(policy.batches) / len(policy.batches) > 2.5, policy.batches


def _one_bad_game(tmp, game_type, status, error, steps):
    store = _play(tmp, game_type=game_type, step_timeout=3)
    (games, logged), (want_games, want_steps) = _by_seed(store), _expected()
    bad = games.pop(BAD)
    want_games.pop(BAD)
    assert games == want_games                          # the others never noticed
    assert (bad.status, bad.outcome, bad.steps) == (status, "UNDECIDED", steps)
    assert error in bad.error
    # Everything up to and including the fatal action is on record.
    assert logged[BAD] == want_steps[BAD][:steps]
    if steps:
        assert bad.max_hp > 0


def test_hang_is_recorded_and_the_rest_play_on(tmp):
    _one_bad_game(tmp, HangingGame, "timeout", "no answer", BAD_STEP + 1)


def test_hang_before_the_first_turn(tmp):
    _one_bad_game(tmp, HangingStart, "timeout", "no answer", 0)


def test_dead_process_is_recorded_and_the_rest_play_on(tmp):
    _one_bad_game(tmp, CrashingGame, "engine_error", "exit code 42", BAD_STEP + 1)


def _raises(match, tmp, **kwargs):
    try:
        _play(tmp, **kwargs)
    except RuntimeError as exc:
        assert match in str(exc), exc
    else:
        raise AssertionError(f"no RuntimeError about {match!r}")


def test_our_own_bugs_stop_the_run(tmp):
    """Recording them as engine errors would fill the results with garbage."""
    _raises("our bug", tmp / "a", game_type=BuggyGame, seeds=SEEDS[:2])
    _raises("unknown character", tmp / "b", seeds=SEEDS[:2],
            cfg=RunConfig.model_validate({"env": {"character": "NOBODY"}}))
    assert not (tmp / "a" / "games.jsonl").exists() and not (tmp / "b" / "games.jsonl").exists()


def test_policy_failures_stop_the_run(tmp):
    class Dies(RandomPolicy):
        def act_batch(self, queries):
            raise RuntimeError("CUDA out of memory")

    class Short(RandomPolicy):
        def act_batch(self, queries):
            return [Completion("{}")]       # one answer for two questions

    _raises("CUDA", tmp / "a", policy=Dies(), seeds=SEEDS[:2])
    try:
        _play(tmp / "b", policy=Short(), seeds=SEEDS[:2])
    except ValueError:
        pass
    else:
        raise AssertionError("a missing completion went unnoticed")


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as tmp:
                fn(Path(tmp))
            assert not mp.active_children(), f"{name} left workers behind"
            print(f"  ok  {name}", flush=True)
    print("all parallel tests passed")


if __name__ == "__main__":
    main()
