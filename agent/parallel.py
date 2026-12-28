"""Plays many games at once: one worker process per game, one policy call per round.

    play_seeds(seeds, policy, cfg, store)

        main process                              worker process (x concurrency)
        Episode: parse, log   -- seed or key -->  Game: the engine
        policy, RunStore      <----- Turn ------

Batching, because an LLM answers 32 prompts in little more time than one. All games move
in lockstep: collect every pending query, call the policy once, send every key out.
Forced moves (one legal key) are played while collecting and never reach the policy.

Processes, because the engine can hang inside a C++ call, which Python can't interrupt
from within. A process can be killed from outside. Everything needed to record the game
is on this side of the pipe, so a dead worker loses nothing.

Workers are spawned, never forked: forking a process that has initialised CUDA breaks.
Spawning re-imports the main script in every worker, so a script that calls this must
import vLLM inside main(), not at the top, or 32 workers will each load it.
"""
from __future__ import annotations

import faulthandler
import multiprocessing as mp
import os
import signal
import time
import traceback
from collections import deque
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass

from agent.interface import Policy
from agent.runner import ENGINE_ERROR, TIMEOUT, Episode, Game, GameRecord, Turn
from agent.storage import RunStore
from configs.config import RunConfig

# Python plus the engine and the card tables, times 32 at once on a few cores.
_STARTUP_TIMEOUT = 180.0
_READY = "ready"


def play_seeds(seeds: Iterable[int], policy: Policy, cfg: RunConfig, store: RunStore, *,
               concurrency: int = 32, step_timeout: float = 30.0,
               on_game: Callable[[GameRecord], None] | None = None,
               game_type: type[Game] = Game) -> None:
    """Play every seed `store` doesn't have yet, saving each game as it ends.

    Games are saved in the order they end, not in seed order. `on_game` is called with each
    one once it is saved. `game_type` is for tests.
    """
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, not {concurrency}")
    # dict.fromkeys: a repeated seed is one game, not two.
    todo = deque(s for s in dict.fromkeys(seeds) if s not in store.done)
    idle: list[_Worker] = []
    live: dict[_Worker, Episode] = {}
    try:
        for _ in range(min(concurrency, len(todo))):
            idle.append(_Worker(cfg, step_timeout, game_type))

        while todo or live:
            # 1. Give every idle worker a game.
            while idle and todo:
                worker = idle.pop()
                live[worker] = Episode(todo.popleft())
                worker.wait_until_ready()
                worker.send(live[worker].seed)

            # 2. Hear back from all of them. They work at the same time, so they share
            #    one deadline; waiting for a slow one costs the others nothing.
            deadline = time.monotonic() + step_timeout
            for worker, episode in list(live.items()):
                try:
                    episode.update(worker.receive(deadline))
                    # Here rather than in 3, so the game doesn't sit out a policy call.
                    while episode.forced:
                        worker.send(episode.play_forced())
                        episode.update(worker.receive(time.monotonic() + step_timeout))
                except _Hung:
                    episode.abort(TIMEOUT, f"no answer from the engine in {step_timeout:g} s")
                except _Died as exc:
                    episode.abort(ENGINE_ERROR, str(exc))
                if episode.over:
                    record = episode.record()
                    store.append(record, episode.steps)
                    if on_game is not None:
                        on_game(record)
                    del live[worker]
                    if worker.usable:
                        idle.append(worker)
                    else:
                        worker.kill()
                        if todo:
                            idle.append(_Worker(cfg, step_timeout, game_type))

            # 3. One policy call for every game still going.
            if live:
                batch = list(live.items())
                completions = policy.act_batch([episode.query for _, episode in batch])
                for (worker, episode), completion in zip(batch, completions, strict=True):
                    worker.send(episode.answer(completion))
    finally:
        for worker in [*idle, *live]:
            worker.kill()


class _Hung(Exception):
    """The worker is alive but didn't answer in time."""


class _Died(Exception):
    """The worker process is gone, e.g. a segfault in the engine."""


@dataclass(frozen=True)
class _Bug:
    """An exception Game didn't handle: our code or the config is wrong, not the engine."""

    traceback: str


class _Worker:
    """The main process's handle on one worker."""

    def __init__(self, cfg: RunConfig, step_timeout: float, game_type: type[Game]):
        ctx = mp.get_context("spawn")
        self._conn, theirs = ctx.Pipe()
        # daemon: if this process exits without cleaning up, take the worker along.
        self._process = ctx.Process(target=_worker_main, daemon=True,
                                    args=(theirs, cfg, step_timeout, game_type))
        self._process.start()
        # Only the worker may hold its end, or its death wouldn't close the pipe.
        theirs.close()
        self._ready = False
        self.usable = True

    def wait_until_ready(self) -> None:
        """Startup gets its own, longer timeout, and failing it is a broken setup rather
        than a game result, so it raises."""
        if self._ready:
            return
        try:
            self.receive(time.monotonic() + _STARTUP_TIMEOUT)
        except (_Hung, _Died) as exc:
            raise RuntimeError(f"a game worker failed to start: {exc or 'timed out'}") from None
        self._ready = True

    def send(self, message: int | str) -> None:
        """A seed starts a new game; a key plays it. A dead worker shows up in receive()."""
        with suppress(OSError):
            self._conn.send(message)

    def receive(self, deadline: float) -> Turn | str:
        try:
            # At a passed deadline this still picks up an answer that is already there.
            if not self._conn.poll(max(0.0, deadline - time.monotonic())):
                self.usable = False
                raise _Hung
            message = self._conn.recv()
        except (EOFError, OSError):
            self.usable = False
            self._process.join(5)
            raise _Died(f"the engine process died (exit code {self._process.exitcode})") from None
        if isinstance(message, _Bug):
            raise RuntimeError(f"a game worker failed:\n{message.traceback}")
        return message

    def kill(self) -> None:
        # No polite shutdown: a worker holds nothing worth saving, and may be hung.
        self._process.kill()
        self._process.join()
        self._conn.close()


def _worker_main(conn, cfg: RunConfig, step_timeout: float, game_type: type[Game]) -> None:
    """Runs in the worker process until the pipe closes."""
    # Ctrl-C reaches the whole console group. The main process decides what it means.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    devnull = open(os.devnull, "w")
    game = None
    try:
        conn.send(_READY)
        while True:
            message = conn.recv()
            # If the main process is killed outright, nobody is left to kill a hung worker
            # and it would burn a core forever. This timer is a C thread, so unlike
            # anything written in Python it still fires while the engine is stuck.
            faulthandler.dump_traceback_later(2 * step_timeout, exit=True, file=devnull)
            if isinstance(message, int):
                game = game_type(message, cfg)
                turn = game.turn()
            else:
                turn = game.play(message)
            faulthandler.cancel_dump_traceback_later()
            conn.send(turn)
    except (EOFError, OSError):     # the main process is gone
        pass
    except Exception:
        with suppress(OSError):
            conn.send(_Bug(traceback.format_exc()))
