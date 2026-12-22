"""Tests for crash-safe run storage.

    python tests/test_storage.py
"""
import contextlib
import io
import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agent.parallel import play_seeds
from agent.random_policy import RandomPolicy
from agent.runner import GameRecord, StepRecord
from agent.storage import RunStore
from configs.config import RunConfig

CFG = RunConfig()
POLICY = {"kind": "random", "policy_seed": 0}


def _open(run_dir, cfg=CFG, policy=POLICY) -> RunStore:
    # Swallow the "different git_dirty" warning, should the checkout change mid-test.
    with contextlib.redirect_stdout(io.StringIO()):
        return RunStore(run_dir, cfg, policy)


def _game(seed, steps=2):
    game = GameRecord(seed=seed, status="finished", outcome="PLAYER_LOSS", floor=3, act=1, hp=0,
                      max_hp=80, steps=steps, invalid=0, fallbacks=0, prompt_tokens=0,
                      completion_tokens=0, wall_time=0.1)
    return game, [StepRecord(seed=seed, step=i, screen="BATTLE", prompt="línea\ndos", output="{}",
                             key="end_turn", valid=True, fallback=False, parse_error=None,
                             prompt_tokens=0, completion_tokens=0) for i in range(steps)]


def _raises(match, fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        assert match in str(exc), exc
    else:
        raise AssertionError(f"no ValueError about {match!r}")


def test_round_trip(tmp):
    store = _open(tmp)
    a, b = _game(1), _game(2)
    store.append(*a)
    store.append(*b)
    _raises("already recorded", store.append, *a)
    again = _open(tmp)
    assert again.done == {1, 2}
    assert again.games() == [a[0], b[0]] and again.steps() == a[1] + b[1]
    assert {p.name for p in tmp.iterdir()} == {"config.yaml", "meta.json", "games.jsonl", "steps.jsonl"}


def test_every_possible_crash_point_recovers(tmp):
    """Cut the write of game 2 at each byte: game 1 survives, and game 2 is all or nothing."""
    store = _open(tmp)
    a, b = _game(1), _game(2)
    store.append(*a)
    games, steps = tmp / "games.jsonl", tmp / "steps.jsonl"
    games_1, steps_1 = games.read_bytes(), steps.read_bytes()
    store.append(*b)
    games_2, steps_2 = games.read_bytes(), steps.read_bytes()

    crashes = [(games_1, steps_2[:n]) for n in range(len(steps_1), len(steps_2) + 1)]
    crashes += [(games_2[:n], steps_2) for n in range(len(games_1), len(games_2))]
    for games_left, steps_left in crashes:
        games.write_bytes(games_left)
        steps.write_bytes(steps_left)
        # _recover directly: _open also shells out to git, too slow for every byte.
        assert store._recover() == {1}
        assert (games.read_bytes(), steps.read_bytes()) == (games_1, steps_1)

    store = _open(tmp)
    store.append(*b)
    assert (games.read_bytes(), steps.read_bytes()) == (games_2, steps_2)


def test_damage_before_the_tail_is_not_hidden(tmp):
    _open(tmp).append(*_game(1))
    path = tmp / "games.jsonl"
    path.write_bytes(b"garbage\n" + path.read_bytes())
    _raises("Expecting value", _open, tmp)      # JSONDecodeError is a ValueError


def test_resume_refuses_another_experiment(tmp):
    _open(tmp).append(*_game(1))
    _raises("different config", _open, tmp, RunConfig.model_validate({"env": {"ascension": 5}}))
    _raises("different policy", _open, tmp, CFG, {**POLICY, "policy_seed": 1})
    (tmp / "meta.json").unlink()
    _raises("no telling", _open, tmp)


def test_meta_records_each_session(tmp):
    _open(tmp)
    _open(tmp)
    meta = json.loads((tmp / "meta.json").read_text(encoding="utf-8"))
    assert meta["policy"] == POLICY and len(meta["sessions"]) == 2
    session = meta["sessions"][0]
    assert {"started", "git_sha", "git_dirty", "engine_sha", "vllm", "gpu"} <= set(session)
    if (REPO_ROOT / ".git").exists():       # not in the Docker image
        assert len(session["git_sha"]) == 40 and session["engine_sha"] != session["git_sha"]


def test_interrupted_run_resumes_to_the_same_result(tmp):
    """Die mid-game, resume: same files as a run that never stopped."""
    class DiesAt(RandomPolicy):
        def act_batch(self, queries):
            if (queries[0].seed, queries[0].step) == (101, 10):
                raise KeyboardInterrupt
            return super().act_batch(queries)

    seeds = [100, 101, 102, 100]
    broken = _open(tmp / "broken")
    try:
        play_seeds(seeds, DiesAt(), CFG, broken, concurrency=1)
    except KeyboardInterrupt:
        pass
    assert broken.done == {100}
    resumed, straight = _open(tmp / "broken"), _open(tmp / "straight")
    play_seeds(seeds, RandomPolicy(), CFG, resumed, concurrency=1)
    play_seeds(seeds, RandomPolicy(), CFG, straight, concurrency=1)
    assert resumed.done == {100, 101, 102} and resumed.steps() == straight.steps()
    assert [replace(g, wall_time=0) for g in resumed.games()] == \
           [replace(g, wall_time=0) for g in straight.games()]


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as tmp:
                fn(Path(tmp))
            print(f"  ok  {name}")
    print("all storage tests passed")


if __name__ == "__main__":
    main()
