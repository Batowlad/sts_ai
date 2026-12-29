"""Tests for the episode runner and the random policy.

    python tests/test_runner.py
"""
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.drop_answers import DROPPED, DropAnswers
from agent.interface import Completion, Query
from agent.random_policy import FirstLegalPolicy, RandomPolicy
from agent.runner import Episode, Game, run_episode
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
        assert s.valid and (s.forced or json.loads(s.output)["action"] == s.key)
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


def test_first_legal_policy():
    _, steps = run_episode(SEED, FirstLegalPolicy(), _cfg(max_steps=10))
    assert all(s.valid for s in steps)
    [answer] = FirstLegalPolicy().act_batch([Query(1, 0, "", "", frozenset({"b", "a"}))])
    assert json.loads(answer.text) == {"action": "a"}


def test_bad_output_falls_back_and_is_counted():
    for text in ("I will play Bash.", '{"action": "not_a_key"}'):
        game, steps = run_episode(SEED, FixedText(text), _cfg(max_steps=5))
        assert game.invalid == game.fallbacks == game.steps == 5
        assert (game.prompt_tokens, game.completion_tokens) == (50, 10)
        for s in steps:
            assert not s.valid and s.fallback and s.parse_error and s.output == text
            assert f'"{s.key}"' in s.prompt


def test_dropped_answers_are_ordinary_fallbacks():
    game, steps = run_episode(SEED, DropAnswers(RandomPolicy(), 1.0), _cfg())
    choices = [s for s in steps if not s.forced]
    assert game.fallbacks == len(choices) > 0
    assert all(s.output == "" and s.finish_reason == DROPPED for s in choices)

    plain, dropping = RandomPolicy(), DropAnswers(RandomPolicy(), 0.077)
    queries = [Query(s, t, "", "", frozenset("ab")) for s in range(100) for t in range(100)]
    before, after = plain.act_batch(queries), dropping.act_batch(queries)
    dropped = [a.finish_reason == DROPPED for a in after]
    assert 0.07 < sum(dropped) / len(queries) < 0.084
    assert all(d or a == b for a, b, d in zip(after, before, dropped))      # the rest untouched
    assert after == [dropping.act_batch([q])[0] for q in queries]           # whatever the batch


def test_forced_moves_skip_the_policy():
    class Watching(RandomPolicy):
        asked = 0

        def act_batch(self, queries):
            assert all(len(q.legal_keys) > 1 for q in queries)
            self.asked += len(queries)
            return super().act_batch(queries)

    policy = Watching()
    game, steps = run_episode(SEED, policy, _cfg())
    forced = [s for s in steps if s.forced]
    assert 0 < game.forced == len(forced) and policy.asked == game.steps - game.forced
    for s in forced:
        assert f'"{s.key}"' in s.prompt and s.output == "" and s.prompt_tokens == 0
        assert s.valid and not s.fallback


def test_max_steps_truncates():
    game, _ = run_episode(SEED, RandomPolicy(), _cfg(max_steps=3))
    assert (game.status, game.outcome, game.steps) == ("truncated", "UNDECIDED", 3)


def test_engine_failures_are_not_the_policys():
    def broken(*_):
        raise IndexError("boom")

    game, episode = Game(SEED, _cfg()), Episode(SEED)
    episode.update(game.turn())
    key = episode.answer(RandomPolicy().act_batch([episode.query])[0])
    game.gi.step = broken
    episode.update(game.play(key))
    record = episode.record()
    assert (record.status, record.error) == ("engine_error", "IndexError: boom")
    assert record.steps == 1 and record.invalid == 0    # the fatal action is still logged

    game = Game(SEED, _cfg())
    game.gi.legal_action_options = lambda: ()
    assert game.turn().status == "engine_error"


def test_abort_keeps_the_last_known_position():
    """What a hang leaves behind: the floor and HP of the last turn we heard about."""
    episode = Episode(SEED)
    turn = Game(SEED, _cfg()).turn()
    episode.update(turn)
    episode.abort("timeout", "silence")
    record = episode.record()
    assert episode.over and episode.query is None
    assert (record.status, record.error, record.outcome) == ("timeout", "silence", "UNDECIDED")
    assert (record.floor, record.hp, record.max_hp) == (turn.floor, turn.hp, turn.max_hp)

    never = Episode(SEED)
    never.abort("timeout", "silence")
    assert never.record().floor == 0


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
