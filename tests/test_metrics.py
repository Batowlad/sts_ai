"""Tests for the seed files and the statistics, on fake games with known answers.

    python tests/test_metrics.py
"""
import math
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from eval.metrics import compare, summarize
from eval.seeds import DEV_SEEDS, EVAL_SEED_MIN, TEST_SEEDS, draw_seeds, load_seeds


def _game(seed, floor=5, act=1, won=False, status="finished", steps=10, invalid=0, fallbacks=0,
          prompt_tokens=0, completion_tokens=0, forced=0):
    # A stand-in for GameRecord, whose module loads the engine.
    return SimpleNamespace(seed=seed, floor=floor, act=act, status=status, steps=steps,
                           outcome="PLAYER_VICTORY" if won else "PLAYER_LOSS", invalid=invalid,
                           fallbacks=fallbacks, prompt_tokens=prompt_tokens,
                           completion_tokens=completion_tokens, forced=forced)


def _floors(floors):
    return [_game(i, floor=int(f)) for i, f in enumerate(floors)]


def _near(x, y, tol=1e-3):
    assert abs(x - y) <= tol, (x, y)


def _raises(match, fn, *args):
    try:
        fn(*args)
    except ValueError as exc:
        assert match in str(exc), exc
    else:
        raise AssertionError(f"no ValueError about {match!r}")


def test_seed_files_are_frozen():
    dev, test = load_seeds(DEV_SEEDS), load_seeds(TEST_SEEDS)
    assert (len(dev), len(test)) == (50, 300)
    assert not set(dev) & set(test) and min(dev + test) >= EVAL_SEED_MIN
    assert draw_seeds() == {DEV_SEEDS: dev, TEST_SEEDS: test}, "a seed file was edited"


def test_seed_file_mistakes_are_caught():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "seeds.txt"
        path.write_text("# header\r\n\r\n5\r\n7  # why\r\n")
        assert load_seeds(path) == [5, 7]
        for text, match in (("5\nx\n", "line 2"), ("5\n5\n", "repeats"), ("# none\n", "no seeds")):
            path.write_text(text)
            _raises(match, load_seeds, path)


def test_summary_counts():
    s = summarize([
        _game(1, floor=2, steps=10, invalid=3, fallbacks=2, prompt_tokens=1000, completion_tokens=100),
        _game(2, floor=20, act=2, steps=55, forced=25, invalid=1, prompt_tokens=3000, completion_tokens=300),
        _game(3, floor=50, act=3, won=True, steps=60, prompt_tokens=6000, completion_tokens=600),
        _game(4, floor=4, status="timeout", steps=0),
    ])
    assert s.games == 4 and s.statuses == {"finished": 3, "timeout": 1}
    assert (s.wins, s.win_rate.value) == (1, 0.25)      # the timeout stays in the denominator
    assert (s.act1_clears, s.act1_clear_rate.value) == (2, 0.5)
    assert (s.floor_median, s.floor_mean.value) == (12, 19)
    assert (s.invalid_rate, s.fallback_rate) == (0.04, 0.02)
    assert (s.prompt_tokens_per_choice, s.completion_tokens_per_choice) == (100, 10)
    assert s.tokens_per_game == 2750
    assert s.forced_rate == 0.2             # and the rates above leave those steps out


def test_wilson_interval():
    """10 of 200 is [2.7%, 9.0%], and 0 of 200 is not [0, 0]."""
    ten = summarize([_game(i, won=i < 10) for i in range(200)]).win_rate
    _near(ten.low, 0.0274)
    _near(ten.high, 0.0896)
    none = summarize([_game(i) for i in range(200)]).win_rate
    _near(none.low, 0)
    _near(none.high, 0.0188)


def test_floor_interval():
    """On well-behaved data the bootstrap has to agree with the textbook mean ± 1.96 SE."""
    floors = np.random.default_rng(1).integers(1, 17, 200)
    ci = summarize(_floors(floors)).floor_mean
    half = 1.96 * floors.std(ddof=1) / math.sqrt(200)
    _near(ci.low, floors.mean() - half, 0.1)
    _near(ci.high, floors.mean() + half, 0.1)
    # No fresh randomness, and the order the games ended in doesn't matter.
    assert ci == summarize(_floors(floors)).floor_mean == summarize(_floors(floors)[::-1]).floor_mean


def test_degenerate_runs():
    one = summarize([_game(1, floor=3)]).floor_mean
    assert one.value == 3 and math.isnan(one.low)
    same = summarize(_floors([3, 3, 3])).floor_mean
    assert (same.low, same.high) == (3, 3)
    c = compare(_floors([3, 4]), _floors([3, 4]))
    assert (c.floor_diff.value, c.floor_p_value, c.wins.p_value) == (0, 1, 1)
    _raises("no games", summarize, [])
    _raises("twice", summarize, [_game(1), _game(1)])
    _raises("in common", compare, [_game(1)], [_game(2)])


def test_compare_pairs_by_seed():
    a = [_game(s, floor=s) for s in range(1, 11)]
    b = [_game(s, floor=s + 1 + s % 2) for s in range(12, 1, -1)]   # other order, other seeds
    c = compare(a, b)
    assert (c.pairs, c.unpaired_a, c.unpaired_b) == (9, 1, 2)
    _near(c.floor_diff.value, 13 / 9)               # seeds 2-10: five +1, four +2
    assert c.floor_diff.low > 0
    # All 9 differences positive. Ties make scipy approximate the exact 2/2^9.
    assert c.floor_p_value < 0.02
    back = compare(b, a)
    _near(back.floor_diff.value, -13 / 9)
    _near(back.floor_p_value, c.floor_p_value)


def test_mcnemar():
    """8 seeds only b wins, 1 only a, the rest agree: p = 2 * (1 + 9) / 2^9."""
    a = [_game(i, won=i < 11, act=2 if i < 3 else 1) for i in range(100)]
    b = [_game(i, won=1 <= i < 19) for i in range(100)]
    c = compare(a, b)
    assert (c.wins.only_a, c.wins.only_b) == (1, 8)
    _near(c.wins.p_value, 20 / 512, 1e-9)
    assert (c.act1_clears.only_a, c.act1_clears.only_b, c.act1_clears.p_value) == (3, 0, 0.25)


def test_false_alarms_and_power():
    """Same policy twice: about 5% of comparisons should look significant, not more.
    One floor better: nearly all should."""
    rng = np.random.default_rng(0)
    runs, n = 200, 100
    alarms = np.zeros(2)
    found = 0
    for _ in range(runs):
        luck = rng.integers(0, 6, n)                # what the seed deals both arms
        a, b = (luck + rng.geometric(0.4, n) for _ in range(2))
        c = compare(_floors(a), _floors(b))
        alarms += (c.floor_p_value < 0.05, not c.floor_diff.low <= 0 <= c.floor_diff.high)
        found += compare(_floors(a), _floors(b + 1)).floor_p_value < 0.05
    # 5% of 200 is 10, give or take 3 (one sd); 20 is over three sd out.
    assert all(1 <= k <= 20 for k in alarms), alarms
    assert found > 0.9 * runs, found


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    assert "slaythespire" not in sys.modules, "eval.metrics must not need the engine"
    print("all metrics tests passed")


if __name__ == "__main__":
    main()
