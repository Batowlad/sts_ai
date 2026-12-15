"""Plays one game with a policy and records it.

Eval and rollout collection both go through here; they differ only in the seeds.

    record, steps = run_episode(seed=7, policy=RandomPolicy(), cfg=load_config())

or, from the repo root:

    python -m agent.runner --seed 7                                 # print the record
    python -m agent.runner --seed 7 8 9 --out results/random-test   # save, or resume

The engine can hang inside a C++ call on some seeds and Python cannot interrupt that, so
run many seeds with one process and a timeout per game.
"""
from __future__ import annotations

import random
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent.interface import Completion, Policy, Query
from configs.config import RunConfig
from env.action_parser import ActionFormatError, parse_decision
from env.game_interface import GameInterface
from env.render import render, render_action_options

if TYPE_CHECKING:       # storage imports the records from here
    from agent.storage import RunStore

FINISHED = "finished"               # the run ended, won or lost
TRUNCATED = "truncated"             # hit max_steps, e.g. a policy stuck in a loop
ENGINE_ERROR = "engine_error"       # our side failed, not the policy


@dataclass(frozen=True, slots=True)
class StepRecord:
    seed: int
    step: int
    screen: str
    prompt: str                     # user message only; the system prompt is in the config
    output: str                     # raw policy text
    key: str                        # what was played, which on a fallback is not in `output`
    valid: bool
    fallback: bool
    parse_error: str | None         # why the output was rejected
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True, slots=True)
class GameRecord:
    seed: int
    status: str
    outcome: str                    # 'PLAYER_LOSS', 'PLAYER_VICTORY', or 'UNDECIDED' if unfinished
    floor: int
    act: int
    hp: int
    max_hp: int
    steps: int
    invalid: int
    fallbacks: int
    prompt_tokens: int
    completion_tokens: int
    wall_time: float                # seconds; the one field that differs between identical runs
    error: str | None = None        # set when status is 'engine_error'


class Episode:
    """One game in progress: `query()` for the pending decision, `apply()` to answer it.

    Split in two, rather than one loop that calls the policy, so many episodes can be
    advanced together with a single batched policy call.
    """

    def __init__(self, seed: int, cfg: RunConfig):
        self.seed = seed
        self.max_steps = cfg.rollout.max_steps
        # Everything in the env section that isn't about which game to play is a
        # render() switch. Passed by name so a new switch can't be silently ignored.
        self._render_opts = cfg.env.model_dump(exclude={"character", "seed", "ascension"})
        self.gi = GameInterface(cfg.env.character, seed, cfg.env.ascension)
        self.steps: list[StepRecord] = []
        self.status: str | None = None      # None while the game is still going
        self.error: str | None = None
        self._pending: tuple[Query, str] | None = None
        self._started = time.perf_counter()

    def query(self) -> Query | None:
        """The decision waiting for an answer, or None once the episode is over."""
        if self.status is not None:
            return None
        if self._pending is not None:
            return self._pending[0]
        if self.gi.done:
            self.status = FINISHED
            return None
        if len(self.steps) >= self.max_steps:
            self.status = TRUNCATED
            return None
        try:
            options = self.gi.legal_action_options()
            if not options:
                raise RuntimeError("no legal actions, but the run is not over")
            obs = self.gi.observe()
            query = Query(
                seed=self.seed,
                step=len(self.steps),
                state_text=render(obs, **self._render_opts),
                legal_text=render_action_options(options, obs.screen),
                legal_keys=frozenset(o.key for o in options),
            )
        except Exception as exc:
            self._fail(exc)
            return None
        self._pending = (query, obs.screen)
        return query

    def apply(self, completion: Completion) -> None:
        """Parse the policy's answer to the pending query and play it."""
        if self._pending is None:
            raise RuntimeError("no pending query; call query() first")
        query, screen = self._pending
        self._pending = None

        parse_error = None
        try:
            key = parse_decision(completion.text, query.legal_keys)
        except ActionFormatError as exc:
            parse_error = str(exc)
            key = _fallback_key(query)

        # Logged before stepping, so the action that breaks the engine is on record.
        self.steps.append(StepRecord(
            seed=self.seed,
            step=query.step,
            screen=screen,
            prompt=query.prompt,
            output=completion.text,
            key=key,
            valid=parse_error is None,
            fallback=parse_error is not None,
            parse_error=parse_error,
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
        ))
        try:
            self.gi.step(key)
        except Exception as exc:    # the key was legal, so this isn't the policy's fault
            self._fail(exc)

    def record(self) -> GameRecord:
        if self.status is None:
            raise RuntimeError("the episode is still running")
        gi = self.gi
        # Mid-fight, gc still holds the HP from before the fight.
        body = gi.bc.player if gi.bc_initiated else gi.gc
        return GameRecord(
            seed=self.seed,
            status=self.status,
            outcome=gi.run_outcome,
            floor=gi.gc.floor_num,
            act=gi.gc.act,
            hp=body.cur_hp,
            max_hp=body.max_hp,
            steps=len(self.steps),
            invalid=sum(not s.valid for s in self.steps),
            fallbacks=sum(s.fallback for s in self.steps),
            prompt_tokens=sum(s.prompt_tokens for s in self.steps),
            completion_tokens=sum(s.completion_tokens for s in self.steps),
            wall_time=time.perf_counter() - self._started,
            error=self.error,
        )

    def _fail(self, exc: Exception) -> None:
        self.status = ENGINE_ERROR
        self.error = f"{type(exc).__name__}: {exc}"


def _fallback_key(query: Query) -> str:
    """A random legal key to play in place of an unusable answer."""
    rng = random.Random(f"fallback:{query.seed}:{query.step}")
    return rng.choice(sorted(query.legal_keys))


def run_episode(seed: int, policy: Policy, cfg: RunConfig) -> tuple[GameRecord, list[StepRecord]]:
    """Play `seed` to the end. Exceptions from the policy itself (CUDA, a bug) propagate:
    they say nothing about the game, so they must not be recorded as a result."""
    episode = Episode(seed, cfg)
    while (query := episode.query()) is not None:
        [completion] = policy.act_batch([query])
        episode.apply(completion)
    return episode.record(), episode.steps


def run_seeds(seeds: Iterable[int], policy: Policy, cfg: RunConfig, store: RunStore) -> None:
    """Play every seed `store` doesn't have yet, saving each game as it ends."""
    for seed in dict.fromkeys(seeds):       # a repeated seed is one game, not two
        if seed not in store.done:
            store.append(*run_episode(seed, policy, cfg))


def main() -> None:
    import argparse
    import json
    from dataclasses import asdict

    from agent.random_policy import RandomPolicy
    from agent.storage import RunStore
    from configs.config import load_config

    parser = argparse.ArgumentParser(description="Play games with the random policy.")
    parser.add_argument("--config", default=None, help="YAML config (default: configs/default.yaml)")
    parser.add_argument("--seed", type=int, nargs="+", help="game seeds (default: env.seed)")
    parser.add_argument("--policy-seed", type=int, default=0)
    parser.add_argument("--out", default=None,
                        help="run directory to save to, or resume; without it, just print")
    args = parser.parse_args()

    cfg = load_config(args.config)
    seeds = args.seed or [cfg.env.seed]
    policy = RandomPolicy(args.policy_seed)
    if args.out is None:
        for seed in seeds:
            print(json.dumps(asdict(run_episode(seed, policy, cfg)[0])), flush=True)
        return
    store = RunStore(args.out, cfg, policy={"kind": "random", "policy_seed": args.policy_seed})
    print(f"{len(store.done & set(seeds))} of {len(set(seeds))} seeds already done")
    run_seeds(seeds, policy, cfg, store)
    print(f"{len(store.done)} games in {store.dir}")


if __name__ == "__main__":
    main()
