"""Tests for the engine's fair search (sts_lightspeed/include/sim/search/FairSearch.h).

    python tests/test_fair_search.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from env.game_interface import GameInterface, sts
from env.render import render

SEEDS = range(1_000, 1_012)


def _fights():
    """Decisions from the fights of a few random games, a new one each time."""
    for seed in SEEDS:
        gi, rng = GameInterface("IRONCLAD", seed), random.Random(seed)
        found = 0
        while not gi.done and found < 6:
            if gi.bc_initiated and rng.random() < 0.15:
                found += 1
                yield gi
            gi.step(rng.choice(gi.legal_action_options()))


def _search(bc, simulations=400, worlds=4, seed=7):
    return [(a.bits, score, n) for a, score, n in sts.search_battle(bc, simulations, worlds, seed)]


def test_fair_search_cannot_see_hidden_information():
    """Same fight to a player, different draw order and luck: exactly the same answer. The
    cheating search is the control: it has to notice, or this test would prove nothing."""
    fair_differs = cheat_differs = fights = 0
    for gi in _fights():
        other = sts.BattleContext(gi.bc)
        sts.randomize_hidden(other, 12345)
        fights += 1
        fair_differs += _search(gi.bc) != _search(other)
        cheat_differs += _search(gi.bc, worlds=0) != _search(other, worlds=0)
    assert fights > 40 and fair_differs == 0, (fights, fair_differs)
    assert cheat_differs > fights / 2, (fights, cheat_differs)


def _visible(gi):
    """Everything the LLM reads."""
    return render(gi.observe()) + "\n" + gi.legal_actions()


def test_prompt_does_not_leak_hidden_information():
    """The baseline-v1 prompt failed this: it listed the draw pile in order (results/NOTES.md)."""
    reordered = 0
    for gi in _fights():
        before = _visible(gi)
        pile = [str(c) for c in gi.bc.cards.draw_pile]
        real, gi.bc = gi.bc, sts.BattleContext(gi.bc)
        sts.randomize_hidden(gi.bc, 1)
        shuffled = [str(c) for c in gi.bc.cards.draw_pile]
        assert _visible(gi) == before and sorted(shuffled) == sorted(pile)
        reordered += shuffled != pile
        gi.bc = real
    assert reordered > 20


def test_picking_from_the_draw_pile_does_not_leak_its_order():
    gi = GameInterface("IRONCLAD", 1_000)
    for card in ("SECRET_WEAPON", "BASH", "ANGER", "CLEAVE", "CLOTHESLINE", "HEADBUTT"):
        gi.gc.obtain_card(sts.Card(getattr(sts.CardId, card)))
    rng = random.Random(0)
    while True:
        plays = [o for o in gi.legal_action_options() if o.key == "play_card:SECRET_WEAPON"]
        if plays:
            break
        gi.step(rng.choice(gi.legal_action_options()))
    gi.step(plays[0])
    assert gi.bc.card_select_info.task == sts.CardSelectTask.SECRET_WEAPON
    real, seen = gi.bc, set()
    for seed in range(10):
        gi.bc = sts.BattleContext(real)
        sts.randomize_hidden(gi.bc, seed)
        seen.add(_visible(gi))
        for option in gi.legal_action_options():        # still plays what it says
            card = gi.bc.cards.draw_pile[option.idx1]
            assert str(card.id).endswith(option.card_id)
    assert len(gi.legal_action_options()) > 2 and len(seen) == 1


def test_search_leaves_the_fight_alone():
    for gi in _fights():
        gi_before = (render(gi.observe(), reveal_draw_pile=True), _search(gi.bc, worlds=0))
        _search(gi.bc)
        assert (render(gi.observe(), reveal_draw_pile=True), _search(gi.bc, worlds=0)) == gi_before


def test_moves_are_legal_and_ranked():
    for gi in _fights():
        legal = {a.bits for a in sts.get_legal_actions(gi.bc)}
        keys = {o.bits for o in gi.legal_action_options()}
        for worlds in (0, 4):
            moves = _search(gi.bc, worlds=worlds)
            assert moves and {bits for bits, _, _ in moves} <= legal & keys
            scores = [score for _, score, _ in moves]
            assert scores == sorted(scores, reverse=True)
            assert sum(n for _, _, n in moves) == 400


def test_same_seed_same_answer():
    seeds_differ = 0
    for gi in _fights():
        assert _search(gi.bc) == _search(gi.bc)
        seeds_differ += _search(gi.bc) != _search(gi.bc, seed=8)
    assert seeds_differ > 20


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all fair search tests passed")


if __name__ == "__main__":
    main()
