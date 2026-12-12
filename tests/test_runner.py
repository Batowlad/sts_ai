"""Tests for the episode runner and the random policy.

    python tests/test_runner.py
"""
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.interface import Completion, Query
from agent.random_policy import RandomPolicy
from agent.runner import Episode, run_episode
from configs.config import RunConfig

SEED = 42       # a random game on this seed is known to finish


def _cfg(max_steps=2000, **env) -> RunConfig:
    return RunConfig.model_validate({"env": env, "rollout": {"max_steps": max_steps}})


class FixedText:
    """Always says the same thing."""

    def __init__(self, text):
        self.text = text

    def act_batch(self, queries):
        return [Completion(self.text, prompt_tokens=10, completion_tokens=2) for _ in queries]


def test_random_game_finishes():
    game, steps = run_episode(SEED, RandomPolicy(), _cfg())
    assert (game.status, game.outcome, game.error) == ("finished", "PLAYER_LOSS", None)
    assert game.hp == 0 and game.max_hp > 0 and game.floor >= 1 and game.act >= 1
    assert game.steps == len(steps) and [s.step for s in steps] == list(range(len(steps)))
    assert game.invalid == game.fallbacks == 0
    for s in steps:
        assert s.valid and json.loads(s.output)["action"] == s.key
        assert f'"{s.key}"' in s.prompt         # only plays what the prompt offered
    json.dumps([asdict(game), *map(asdict, steps)])


def test_same_seeds_same_game():
    (a, a_steps), (b, b_steps) = (run_episode(SEED, RandomPolicy(1), _cfg()) for _ in range(2))
    assert a_steps == b_steps and replace(a, wall_time=0) == replace(b, wall_time=0)
    _, other = run_episode(SEED, RandomPolicy(2), _cfg())
    assert [s.key for s in other] != [s.key for s in a_steps]


def test_random_choice_ignores_the_batch():
    queries = [Query(s, 0, "", "", frozenset("abcdefgh")) for s in range(20)]
    policy = RandomPolicy()
    together = policy.act_batch(queries)
    assert together == [policy.act_batch([q])[0] for q in queries]
    assert len({c.text for c in together}) > 1


def test_bad_output_falls_back_and_is_counted():
    for text in ("I will play Bash.", '{"action": "not_a_key"}'):
        game, steps = run_episode(SEED, FixedText(text), _cfg(max_steps=5))
        assert game.invalid == game.fallbacks == game.steps == 5
        assert (game.prompt_tokens, game.completion_tokens) == (50, 10)
        for s in steps:
            assert not s.valid and s.fallback and s.parse_error and s.output == text
            assert f'"{s.key}"' in s.prompt


def test_max_steps_truncates():
    game, _ = run_episode(SEED, RandomPolicy(), _cfg(max_steps=3))
    assert (game.status, game.outcome, game.steps) == ("truncated", "UNDECIDED", 3)


def test_engine_failures_are_not_the_policys():
    def broken(*_):
        raise IndexError("boom")

    episode = Episode(SEED, _cfg())
    query = episode.query()
    episode.gi.step = broken
    episode.apply(RandomPolicy().act_batch([query])[0])
    assert episode.query() is None
    game = episode.record()
    assert (game.status, game.error) == ("engine_error", "IndexError: boom")
    assert game.steps == 1 and game.invalid == 0    # the fatal action is still logged

    episode = Episode(SEED, _cfg())
    episode.gi.legal_action_options = lambda: ()
    assert episode.query() is None
    assert episode.record().status == "engine_error"


def test_policy_crash_is_not_a_result():
    class Crashes:
        def act_batch(self, queries):
            raise RuntimeError("CUDA out of memory")

    try:
        run_episode(SEED, Crashes(), _cfg())
    except RuntimeError as exc:
        assert "CUDA" in str(exc)
    else:
        raise AssertionError("a policy crash was swallowed")


def test_env_switches_reach_the_prompt():
    """An ablation is worthless if the switch never makes it to render()."""
    def map_prompt(**env):
        _, steps = run_episode(SEED, RandomPolicy(), _cfg(max_steps=30, **env))
        return next(s.prompt for s in steps if s.screen == "MAP_SCREEN")

    default = map_prompt()
    for switch in ({"describe_deck": False}, {"route_summary": False}, {"ascii_map": True}):
        assert map_prompt(**switch) != default, switch


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all runner tests passed")


if __name__ == "__main__":
    main()
