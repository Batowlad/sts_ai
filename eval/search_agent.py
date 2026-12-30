"""How far does the engine's own bot get? A reference point, not a fair opponent.

    python -m eval.search_agent --name search-smoke --limit 2 --simulations 1000
    python -m eval.search_agent --name search-dev
    python -m eval.search_agent --name search-dev-fair --worlds 10
    python -m eval.compare results/llm-dev results/search-dev

`sts.Agent` searches every fight and plays the rest by simple hand-written rules, or at random
(always on the map). It searches exact copies of the real fight, random number generators
included, and then replays the best line it found. So it knows what a player can't: the draw
order, but also every coming shuffle, enemy move and random effect. Say so wherever its score
is quoted.

`--worlds N` makes it play fair in fights: for every move it draws the hidden part again N times,
searches each version and picks the move that does best on average (FairSearch.h in the engine).
--simulations is then the total for one move, split over the versions. Without --worlds it plans up
to 15 moves per search, so the same number costs the fair bot a lot more time.

The run directory has the same format as any other run, so it resumes and compares the same
way. Differences: the bot doesn't report its moves, so steps are 0 and steps.jsonl is empty,
and the policy section of config.yaml is unused (meta.json says what played).
"""
# Every worker process re-imports this file, so keep heavy imports inside the functions.
from __future__ import annotations

import argparse
import multiprocessing as mp
import sys
import time
from collections import deque
from multiprocessing.connection import wait
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BOSS_MULTIPLIER = 3.0      # the engine's default, set explicitly so that it is on record


def play(conn, seed: int, character: str, ascension: int, simulations: int,
         worlds: int = 0) -> None:
    """Runs in its own process: one whole game is a single C++ call."""
    from env.game_interface import new_game, sts

    gc = new_game(character, seed, ascension)
    agent = sts.Agent()
    agent.simulation_count_base = simulations
    agent.boss_simulation_multiplier = _BOSS_MULTIPLIER
    agent.print_logs = False
    if worlds:                  # so that an engine without it can still play the cheating bot
        agent.fair_worlds = worlds
    agent.playout(gc)
    conn.send(dict(outcome=str(gc.outcome).split(".")[-1], floor=gc.floor_num, act=gc.act,
                   hp=gc.cur_hp, max_hp=gc.max_hp))


def play_all(seeds, args: tuple, jobs: int, timeout: float, on_result, target=play) -> dict[int, str]:
    """Play every seed, `jobs` at a time. Returns {seed: why} for the ones without a result."""
    ctx = mp.get_context("spawn")
    todo, live, failed = deque(seeds), {}, {}
    try:
        while todo or live:
            while todo and len(live) < jobs:
                seed = todo.popleft()
                ours, theirs = ctx.Pipe(duplex=False)
                process = ctx.Process(target=target, args=(theirs, seed, *args), daemon=True)
                process.start()
                theirs.close()      # or a dead process wouldn't close the pipe
                live[ours] = (seed, process, time.monotonic())

            ready = wait(list(live), timeout=1.0)
            for conn, (seed, process, started) in list(live.items()):
                seconds = time.monotonic() - started
                if conn in ready:
                    try:
                        on_result(seed, conn.recv(), seconds)
                    except EOFError:
                        process.join()
                        failed[seed] = f"crashed (exit code {process.exitcode})"
                elif seconds > timeout:
                    failed[seed] = f"not done after {timeout:g} s"
                else:
                    continue
                process.kill()
                process.join()
                conn.close()
                del live[conn]
    finally:
        for _, process, _ in live.values():
            process.kill()
    return failed


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eval.search_agent",
                                     description="Play the engine's search bot on a list of seeds.")
    parser.add_argument("--name", required=True, help="run directory under eval.out_dir; "
                        "an existing one is resumed")
    parser.add_argument("--seeds", default="configs/seeds/dev.txt", help="seed file")
    parser.add_argument("--limit", type=int, default=None, help="only the first N seeds of the file")
    parser.add_argument("--simulations", type=int, default=50_000,
                        help="per search, times 3 for bosses (default: the engine's, 50000)")
    parser.add_argument("--worlds", type=int, default=0, help="play fair, over this many versions "
                        "of the hidden information (default: 0, cheat)")
    parser.add_argument("--jobs", type=int, default=4, help="games at once, one CPU core each")
    parser.add_argument("--timeout", type=float, default=1800.0, help="seconds per game")
    args = parser.parse_args(argv)
    if min(args.simulations, args.jobs, args.timeout) <= 0 or (args.limit or 1) < 1:
        parser.error("--limit, --simulations, --jobs and --timeout must be positive")
    if not 0 <= args.worlds <= args.simulations:
        parser.error("--worlds must be between 0 and --simulations")
    if Path(args.name).name != args.name or args.name in (".", ".."):
        parser.error("--name is a plain directory name, not a path")

    from agent.runner import FINISHED, GameRecord
    from agent.storage import RunStore
    from configs.config import RunConfig, load_config
    from eval.metrics import summarize
    from eval.report import format_summaries
    from eval.seeds import load_seeds

    raw = load_config().model_dump()
    raw["eval"]["seeds"] = args.seeds
    cfg = RunConfig.model_validate(raw)
    identity = {"kind": "search", "simulations": args.simulations, "boss_multiplier": _BOSS_MULTIPLIER}
    if args.worlds:
        identity["fair_worlds"] = args.worlds
    try:
        seeds = load_seeds(_REPO_ROOT / cfg.eval.seeds)[:args.limit]
        store = RunStore(_REPO_ROOT / cfg.eval.out_dir / args.name, cfg, policy=identity)
    except (ValueError, FileNotFoundError) as exc:
        raise SystemExit(f"error: {exc}") from None
    todo = [s for s in seeds if s not in store.done]
    print(f"{store.dir}: {len(seeds) - len(todo)} of {len(seeds)} games already played", flush=True)

    def save(seed: int, result: dict, seconds: float) -> None:
        store.append(GameRecord(seed=seed, status=FINISHED, **result, steps=0, invalid=0, fallbacks=0,
                                prompt_tokens=0, completion_tokens=0, wall_time=seconds), [])
        print(f"[{len(store.done)}] seed {seed}: floor {result['floor']}, {result['outcome']}, "
              f"{seconds:.0f} s", flush=True)

    try:
        failed = play_all(todo, (cfg.env.character, cfg.env.ascension, args.simulations,
                                 args.worlds),
                          args.jobs, args.timeout, save)
    except KeyboardInterrupt:
        print("\ninterrupted; run the same command again to resume", file=sys.stderr)
        raise SystemExit(130) from None

    if store.done:
        print("\n" + format_summaries([(args.name, summarize(store.games()))]))
    for seed, why in failed.items():
        print(f"warning: seed {seed} has no result: {why}")
    if failed:
        # The bot only reports at the end, so there is no floor to score these with.
        print(f"warning: the numbers above leave out {len(failed)} games, which biases them. The same "
              "command retries them; raise --timeout if they ran out of time")


if __name__ == "__main__":
    main()
