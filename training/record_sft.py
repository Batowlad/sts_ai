"""Record SFT examples: the engine's fair search bot plays, we keep its fight decisions.

    python -m training.record_sft --name pilot --games 20
    python -m training.record_sft --name full --games 1000 --first-seed 200000

Each example is the exact user message the eval would send (same config, same code) and the
answer we want back. Forced moves are played but not saved, like in the eval.

Only fights are recorded. Everywhere else the bot follows simple rules or picks at random, so
there it only serves to reach the next fight.

Output, in data/sft/<name>/ (same format as an eval run, so it resumes the same way):
    steps.jsonl     one Example per line
    games.jsonl     how each game ended
    config.yaml, meta.json
"""
# Every worker process re-imports this file, so keep heavy imports inside the functions.
from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CONFIG = "configs/frozen_v2/direct.yaml"
_OUT_DIR = _REPO_ROOT / "data" / "sft"
_BOSS_MULTIPLIER = 3        # like eval/search_agent.py


@dataclass(frozen=True, slots=True)
class Example:
    seed: int
    step: int                   # counts every decision of the game, also the ones not saved
    floor: int
    act: int
    room: str                   # MONSTER, ELITE, BOSS or EVENT
    turn: int                   # of the fight, from 0
    hp: int
    prompt: str                 # user message only; the system prompt is the config's
    answer: str                 # what the model should reply
    key: str                    # the same move without the JSON around it
    scores: dict[str, float]    # per key the search looked at, best first
    top_blocked: bool           # the bot's very best move has no key of its own, see rank_keys


def answer_for(key: str) -> str:
    """The reply format the `direct` system prompt asks for."""
    return json.dumps({"action": key})


def rank_keys(options, moves) -> tuple[dict[str, float], bool]:
    """The search's moves -> {key: score}, best first, and whether its top move was lost.

    A key doesn't always name one move: Strike and Strike+ in the same hand are both
    'play_card:STRIKE_RED->0', and step() plays the first. So a key gets the score of what it
    really plays, and a move that no key reaches can't become the answer.
    """
    played = {}                                     # key -> the option step() would pick
    for option in options:
        played.setdefault(option.key, option)
    by_bits = {option.bits: option for option in options}

    scores, top_blocked = {}, False
    for rank, (bits, score) in enumerate(moves):    # best first
        option = by_bits[bits]
        # The search tries only one of several identical cards, not always the first.
        reachable = played[option.key].label == option.label
        if reachable:
            scores.setdefault(option.key, score)
        elif rank == 0:
            top_blocked = True
    if not scores:
        raise RuntimeError(f"no key for any of the search's moves: {[o.key for o in options]}")
    return scores, top_blocked


def record_game(seed: int, cfg, simulations: int, worlds: int) -> tuple[dict, list[Example]]:
    """Play one game. Returns the GameRecord fields the bot decides, and the examples."""
    from agent.runner import Game
    from env.action_parser import parse_decision
    from env.game_interface import sts

    agent = sts.Agent()
    agent.print_logs = False
    agent.seed(random.Random(f"record_sft path:{seed}").getrandbits(32))

    game, examples, forced = Game(seed, cfg), [], 0
    gi = game.gi
    while True:
        turn = game.turn()
        if turn.error:
            raise RuntimeError(f"seed {seed}, step {game.played}: {turn.error}")
        if turn.query is None:
            break
        query = turn.query

        if not gi.bc_initiated:
            gi.step_with(agent)
            game.played += 1
            continue
        if len(query.legal_keys) == 1:
            forced += 1
            game.play(next(iter(query.legal_keys)))
            continue

        room = str(gi.gc.cur_room).split(".")[-1]
        moves = sts.search_battle(
            gi.bc, simulations * (_BOSS_MULTIPLIER if room == "BOSS" else 1), worlds,
            random.Random(f"record_sft search:{seed}:{query.step}").getrandbits(64))
        scores, top_blocked = rank_keys(gi.legal_action_options(),
                                        [(a.bits, score) for a, score, _ in moves])
        key = next(iter(scores))
        answer = answer_for(key)
        # Through the eval's own parser, so a bad answer stops the game instead of being saved.
        if parse_decision(answer, query.legal_keys) != key:
            raise RuntimeError(f"seed {seed}, step {query.step}: {answer} doesn't parse back")
        examples.append(Example(
            seed=seed, step=query.step, floor=turn.floor, act=turn.act, room=room,
            turn=gi.bc.turn, hp=turn.hp, prompt=query.prompt, answer=answer, key=key,
            scores={k: round(s, 3) for k, s in scores.items()}, top_blocked=top_blocked))
        game.play(key)

    result = dict(status=turn.status, outcome=turn.outcome, floor=turn.floor, act=turn.act,
                  hp=turn.hp, max_hp=turn.max_hp, steps=game.played, forced=forced)
    return result, examples


def _worker(conn, seed: int, *args) -> None:
    conn.send(record_game(seed, *args))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m training.record_sft",
                                     description="Record the fair search bot's fights for SFT.")
    parser.add_argument("--name", required=True,
                        help="directory under data/sft; an existing one is resumed")
    parser.add_argument("--games", type=int, required=True)
    parser.add_argument("--first-seed", type=int, default=100_000,
                        help="plays this seed and the ones after it (default: 100000)")
    parser.add_argument("--simulations", type=int, default=1000,
                        help="per move, over all versions, times 3 for bosses (default: 1000)")
    parser.add_argument("--worlds", type=int, default=10,
                        help="versions of the hidden information per move (default: 10)")
    parser.add_argument("--jobs", type=int, default=4, help="games at once, one CPU core each")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per game")
    args = parser.parse_args(argv)

    from agent.runner import GameRecord
    from agent.storage import RunStore
    from configs.config import load_config
    from eval.search_agent import play_all
    from eval.seeds import EVAL_SEED_MIN

    if min(args.games, args.jobs, args.timeout) <= 0 or args.first_seed < 0:
        parser.error("--games, --jobs and --timeout must be positive, --first-seed not negative")
    if not 1 <= args.worlds <= args.simulations:
        parser.error("--worlds must be between 1 and --simulations: without it the bot cheats")
    if args.first_seed + args.games > EVAL_SEED_MIN:
        parser.error(f"training seeds stay below {EVAL_SEED_MIN}, the rest is for evaluation")
    if Path(args.name).name != args.name or args.name in (".", ".."):
        parser.error("--name is a plain directory name, not a path")

    cfg = load_config(_CONFIG)
    identity = {"kind": "record_sft", "simulations": args.simulations, "fair_worlds": args.worlds,
                "boss_multiplier": _BOSS_MULTIPLIER}
    try:
        store = RunStore(_OUT_DIR / args.name, cfg, policy=identity)
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from None
    seeds = range(args.first_seed, args.first_seed + args.games)
    todo = [s for s in seeds if s not in store.done]
    print(f"{store.dir}: {len(seeds) - len(todo)} of {len(seeds)} games already recorded", flush=True)

    def save(seed: int, result, seconds: float) -> None:
        game, examples = result
        store.append(GameRecord(seed=seed, **game, invalid=0, fallbacks=0, prompt_tokens=0,
                                completion_tokens=0, wall_time=seconds), examples)
        print(f"[{len(store.done)}] seed {seed}: floor {game['floor']}, {len(examples)} examples, "
              f"{seconds:.0f} s", flush=True)

    try:
        failed = play_all(todo, (cfg, args.simulations, args.worlds), args.jobs, args.timeout,
                          save, target=_worker)
    except KeyboardInterrupt:
        print("\ninterrupted; run the same command again to resume", file=sys.stderr)
        raise SystemExit(130) from None
    for seed, why in failed.items():
        print(f"warning: seed {seed} was not recorded: {why}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
