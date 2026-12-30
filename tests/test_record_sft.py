"""Tests for training/record_sft.py.

    python tests/test_record_sft.py
"""
import contextlib
import io
import random
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.runner import Game
from configs.config import load_config
from env.action_parser import parse_decision
from env.game_interface import GameInterface, sts
from training import record_sft
from training.record_sft import main as record_main
from training.record_sft import rank_keys, record_game

CFG = load_config(record_sft._CONFIG)
SEEDS = (500, 501, 502)
GAMES = {seed: record_game(seed, CFG, 60, 3) for seed in SEEDS}


def _option(key, label, bits):
    return SimpleNamespace(key=key, label=label, bits=bits)


def test_a_key_gets_the_score_of_what_it_plays():
    strike, plus = _option("strike", "play Strike", 1), _option("strike", "play Strike+", 2)
    end = _option("end", "end turn", 3)
    # Strike+ is best, but 'strike' would play the plain one.
    assert rank_keys([strike, plus, end], [(2, 9.0), (3, 5.0), (1, 4.0)]) == (
        {"end": 5.0, "strike": 4.0}, True)
    assert list(rank_keys([strike, plus, end], [(2, 9.0), (3, 5.0), (1, 4.0)])[0]) == ["end", "strike"]
    # The upgraded one comes first in the hand: now the key plays it.
    assert rank_keys([plus, strike, end], [(2, 9.0), (3, 5.0), (1, 4.0)]) == (
        {"strike": 9.0, "end": 5.0}, False)


def test_identical_cards_share_a_score():
    first, second = _option("strike", "play Strike", 1), _option("strike", "play Strike", 2)
    assert rank_keys([first, second], [(2, 9.0)]) == ({"strike": 9.0}, False)


def test_examples_are_usable():
    for game, examples in GAMES.values():
        assert game["status"] == "finished" and len(examples) > 10
        for x in examples:
            assert parse_decision(x.answer) == x.key == next(iter(x.scores))
            assert f'"{x.key}"' in x.prompt and x.prompt.startswith("Screen: BATTLE")
            assert x.scores[x.key] == max(x.scores.values())
            assert x.room in ("MONSTER", "ELITE", "BOSS", "EVENT"), x.room


def test_same_seed_same_examples():
    seed = SEEDS[0]
    assert record_game(seed, CFG, 60, 3) == GAMES[seed]


def test_replaying_the_keys_gives_the_prompts_of_the_eval():
    """Without the search: only the saved keys, and the bot for what wasn't saved."""
    for seed, (result, examples) in GAMES.items():
        saved = {x.step: x for x in examples}
        agent, game = sts.Agent(), Game(seed, CFG)
        agent.seed(random.Random(f"record_sft path:{seed}").getrandbits(32))
        while (turn := game.turn()).query is not None:
            if not game.gi.bc_initiated:
                game.gi.step_with(agent)
                game.played += 1
            elif len(turn.query.legal_keys) == 1:
                game.play(*turn.query.legal_keys)
            else:
                x = saved.pop(turn.query.step)
                assert turn.query.prompt == x.prompt
                game.play(x.key)
        assert not saved
        assert (turn.floor, turn.outcome, game.played) == (
            result["floor"], result["outcome"], result["steps"])


def test_the_bots_path_depends_on_the_seed():
    """Without Agent.seed every agent makes the same random choices."""
    def path(agent_seed):
        gi, agent = GameInterface("IRONCLAD", 500), sts.Agent()
        agent.seed(agent_seed)
        while not gi.bc_initiated:
            gi.step_with(agent)
        return str(gi.gc.deck), gi.gc.gold, gi.gc.cur_hp, gi.gc.cur_map_node_x
    assert len({path(random.Random(s).getrandbits(32)) for s in range(20)}) > 3


def test_the_bot_refuses_fights():
    gi, agent = GameInterface("IRONCLAD", 500), sts.Agent()
    while not gi.bc_initiated:
        gi.step_with(agent)
    try:
        gi.step_with(agent)
    except ValueError:
        return
    raise AssertionError("Agent.step accepted a fight")


def test_never_records_eval_seeds_or_a_cheating_bot():
    for bad in (["--first-seed", "999999", "--games", "2"], ["--games", "1", "--worlds", "0"]):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                record_main(["--name", "never", *bad])
        except SystemExit as exc:
            assert exc.code == 2
        else:
            raise AssertionError(f"accepted {bad}")
    assert not (record_sft._OUT_DIR / "never").exists()


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all SFT recording tests passed")


if __name__ == "__main__":
    main()
