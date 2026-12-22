"""Plays one game with a policy and records it.

Eval and rollout collection both go through here; they differ only in the seeds.

    record, steps = run_episode(seed=7, policy=RandomPolicy(), cfg=load_config())

or, from the repo root:

    python -m agent.runner --seed 7                                 # print the record
    python -m agent.runner --seed 7 8 9 --out results/random-test   # save, or resume

An episode is two halves: `Game` drives the engine, `Episode` parses and logs. Here they
run in one process; agent/parallel.py puts every Game in its own, because the engine can
hang inside a C++ call and Python cannot interrupt that.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, replace

from agent.interface import Completion, Policy, Query
from configs.config import RunConfig
from env.action_parser import ActionFormatError, parse_decision
from env.game_interface import GameInterface
from env.render import render, render_action_options

FINISHED = "finished"               # the run ended, won or lost
TRUNCATED = "truncated"             # hit max_steps, e.g. a policy stuck in a loop
ENGINE_ERROR = "engine_error"       # our side failed, not the policy
TIMEOUT = "timeout"                 # the engine hung (only agent/parallel.py can tell)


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
    wall_time: float                # seconds, including waiting for the rest of the batch;
                                    # the one field that differs between identical runs
    error: str | None = None        # set for 'engine_error' and 'timeout'


@dataclass(frozen=True, slots=True)
class Turn:
    """Where a game stands between two actions. Plain data, so it can cross a process
    boundary, and enough of it to write a GameRecord if the engine never answers again."""

    query: Query | None             # the decision to make; None once the game is over
    screen: str
    status: str | None              # None while the game is still going
    outcome: str
    floor: int
    act: int
    hp: int
    max_hp: int
    error: str | None = None


class Game:
    """The engine side of an episode: applies actions, reports where that leaves things.

    Knows nothing about policies or logging, so it can run in a worker process that may
    have to be killed (agent/parallel.py).
    """

    def __init__(self, seed: int, cfg: RunConfig):
        self.seed = seed
        self.max_steps = cfg.rollout.max_steps
        self.played = 0
        # Everything in the env section that isn't about which game to play is a
        # render() switch. Passed by name so a new switch can't be silently ignored.
        self._render_opts = cfg.env.model_dump(exclude={"character", "seed", "ascension"})
        self.gi = GameInterface(cfg.env.character, seed, cfg.env.ascension)

    def turn(self) -> Turn:
        if self.gi.done:
            return self._turn(status=FINISHED)
        if self.played >= self.max_steps:
            return self._turn(status=TRUNCATED)
        try:
            options = self.gi.legal_action_options()
            if not options:
                raise RuntimeError("no legal actions, but the run is not over")
            obs = self.gi.observe()
            return self._turn(query=Query(
                seed=self.seed,
                step=self.played,
                state_text=render(obs, **self._render_opts),
                legal_text=render_action_options(options, obs.screen),
                legal_keys=frozenset(o.key for o in options),
            ))
        except Exception as exc:
            return self._failed(exc)

    def play(self, key: str) -> Turn:
        """Apply a key from the last turn's `legal_keys`."""
        self.played += 1
        try:
            self.gi.step(key)
        except Exception as exc:    # the key was legal, so this isn't the policy's fault
            return self._failed(exc)
        return self.turn()

    def _failed(self, exc: Exception) -> Turn:
        return self._turn(status=ENGINE_ERROR, error=f"{type(exc).__name__}: {exc}")

    def _turn(self, query: Query | None = None, status: str | None = None,
              error: str | None = None) -> Turn:
        gc = self.gi.gc
        # Mid-fight, gc still holds the HP from before the fight.
        body = self.gi.bc.player if self.gi.bc_initiated else gc
        return Turn(query=query, screen=str(gc.screen_state).split(".")[-1], status=status,
                    outcome=self.gi.run_outcome, floor=gc.floor_num, act=gc.act,
                    hp=body.cur_hp, max_hp=body.max_hp, error=error)


# Stands in for the last turn when a game dies before reporting its first one.
_NEVER_STARTED = Turn(query=None, screen="", status=None, outcome="UNDECIDED",
                      floor=0, act=0, hp=0, max_hp=0)


class Episode:
    """The bookkeeping side: turns policy text into a key and logs every step.

    Never touches the engine, so it can still write the record after the engine hangs or
    crashes. Whoever drives it feeds in each Turn with `update()`.
    """

    def __init__(self, seed: int):
        self.seed = seed
        self.steps: list[StepRecord] = []
        self._turn = _NEVER_STARTED
        self._started = time.perf_counter()

    @property
    def query(self) -> Query | None:
        """The decision waiting for an answer."""
        return self._turn.query

    @property
    def over(self) -> bool:
        return self._turn.status is not None

    def update(self, turn: Turn) -> None:
        self._turn = turn

    def answer(self, completion: Completion) -> str:
        """Parse the policy's answer to `query`, log it, and return the key to play."""
        query = self.query
        if query is None:
            raise RuntimeError("no query is waiting for an answer")
        parse_error = None
        try:
            key = parse_decision(completion.text, query.legal_keys)
        except ActionFormatError as exc:
            parse_error = str(exc)
            key = _fallback_key(query)

        # Logged before it is played, so the action that breaks the engine is on record.
        self.steps.append(StepRecord(
            seed=self.seed,
            step=query.step,
            screen=self._turn.screen,
            prompt=query.prompt,
            output=completion.text,
            key=key,
            valid=parse_error is None,
            fallback=parse_error is not None,
            parse_error=parse_error,
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
        ))
        return key

    def abort(self, status: str, error: str) -> None:
        """End the game where it last stood, because the engine will not say more."""
        self._turn = replace(self._turn, query=None, status=status, error=error)

    def record(self) -> GameRecord:
        turn = self._turn
        if turn.status is None:
            raise RuntimeError("the episode is still running")
        return GameRecord(
            seed=self.seed,
            status=turn.status,
            outcome=turn.outcome,
            floor=turn.floor,
            act=turn.act,
            hp=turn.hp,
            max_hp=turn.max_hp,
            steps=len(self.steps),
            invalid=sum(not s.valid for s in self.steps),
            fallbacks=sum(s.fallback for s in self.steps),
            prompt_tokens=sum(s.prompt_tokens for s in self.steps),
            completion_tokens=sum(s.completion_tokens for s in self.steps),
            wall_time=time.perf_counter() - self._started,
            error=turn.error,
        )


def _fallback_key(query: Query) -> str:
    """A random legal key to play in place of an unusable answer."""
    rng = random.Random(f"fallback:{query.seed}:{query.step}")
    return rng.choice(sorted(query.legal_keys))


def run_episode(seed: int, policy: Policy, cfg: RunConfig) -> tuple[GameRecord, list[StepRecord]]:
    """Play one game in this process: simple to debug, but an engine hang is forever.

    Exceptions from the policy itself (CUDA, a bug) propagate: they say nothing about the
    game, so they must not be recorded as a result.
    """
    game, episode = Game(seed, cfg), Episode(seed)
    episode.update(game.turn())
    while not episode.over:
        [completion] = policy.act_batch([episode.query])
        episode.update(game.play(episode.answer(completion)))
    return episode.record(), episode.steps


def main() -> None:
    import argparse
    import json
    from dataclasses import asdict

    from agent.parallel import play_seeds
    from agent.random_policy import RandomPolicy
    from agent.storage import RunStore
    from configs.config import load_config

    parser = argparse.ArgumentParser(description="Play games with the random policy.")
    parser.add_argument("--config", default=None, help="YAML config (default: configs/default.yaml)")
    parser.add_argument("--seed", type=int, nargs="+", help="game seeds (default: env.seed)")
    parser.add_argument("--policy-seed", type=int, default=0)
    parser.add_argument("--out", default=None,
                        help="run directory to save to, or resume; without it, just print")
    parser.add_argument("--concurrency", type=int, default=32, help="games at once (with --out)")
    parser.add_argument("--step-timeout", type=float, default=30.0,
                        help="seconds before a silent engine counts as hung (with --out)")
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
    play_seeds(seeds, policy, cfg, store, concurrency=args.concurrency,
               step_timeout=args.step_timeout)
    print(f"{len(store.done)} games in {store.dir}")


if __name__ == "__main__":
    main()
