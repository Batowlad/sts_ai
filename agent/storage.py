"""Crash-safe results on disk: one directory per run, one JSON line per game.

    store = RunStore("results/random-dev", cfg, policy={"kind": "random"})
    play_seeds(seeds, policy, cfg, store)       # skips whatever is already in there

    <run_dir>/
      config.yaml     the resolved RunConfig
      meta.json       the policy, plus code and hardware versions for every session
      games.jsonl     one GameRecord per game
      steps.jsonl     every StepRecord of those games

A game counts once its line is in games.jsonl, and its steps are written before that. So
a crash can only leave a tail that belongs to no game, which the next open cuts off. That
assumes one writer: don't open the same run from two processes at once.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import yaml

from agent.runner import GameRecord, StepRecord
from configs.config import RunConfig, load_config

_REPO_ROOT = Path(__file__).resolve().parents[1]
# The MSYS2 shell the engine needs on Windows doesn't have Git for Windows on its PATH.
_GIT = shutil.which("git") or r"C:\Program Files\Git\cmd\git.exe"


class RunStore:
    def __init__(self, run_dir: str | Path, cfg: RunConfig, policy: dict):
        """Start a run, or resume the one in `run_dir`.

        `policy` is whatever identifies the policy beyond the config (dtype, checkpoint...),
        JSON-able. Resuming with a different config or policy raises:
        half the games would come from another experiment.
        """
        self.dir = Path(run_dir).resolve()
        self.dir.mkdir(parents=True, exist_ok=True)
        self._config = self.dir / "config.yaml"
        self._meta = self.dir / "meta.json"
        self._games = self.dir / "games.jsonl"
        self._steps = self.dir / "steps.jsonl"

        self._check_identity(cfg, policy)
        self._done = self._recover()

    @property
    def done(self) -> frozenset[int]:
        """Seeds already recorded, whatever their status."""
        return frozenset(self._done)

    def append(self, game: GameRecord, steps: list[StepRecord]) -> None:
        if game.seed in self._done:
            raise ValueError(f"seed {game.seed} is already recorded in {self.dir}")
        _append(self._steps, steps)
        _append(self._games, [game])        # the commit: must come after the steps
        self._done.add(game.seed)

    def games(self) -> list[GameRecord]:
        return [GameRecord(**row) for row in _rows(self._games)]

    def steps(self) -> list[StepRecord]:
        return [StepRecord(**row) for row in _rows(self._steps)]

    def _check_identity(self, cfg: RunConfig, policy: dict) -> None:
        policy = json.loads(json.dumps(policy))     # compare as it reads back from disk
        if self._config.exists() and self._meta.exists():
            changed = differences(experiment(load_config(self._config)), experiment(cfg))
            if changed:
                raise ValueError(f"{self.dir} was started with a different config "
                                 f"({', '.join(changed)}); use a new run directory")
            meta = json.loads(self._meta.read_text(encoding="utf-8"))
            if meta["policy"] != policy:
                raise ValueError(f"{self.dir} was started with a different policy "
                                 f"({meta['policy']}, now {policy}); use a new run directory")
        elif self._games.exists():
            raise ValueError(f"{self.dir} has games but no config.yaml/meta.json, "
                             "so there is no telling what produced them")
        else:
            meta = {"policy": policy, "sessions": []}
            _replace(self._config, yaml.safe_dump(cfg.model_dump(mode="json"), sort_keys=False))

        now = _versions()
        if now["git_sha"] is None:
            # The Docker image is built without .git; mounting the checkout brings it back.
            print("warning: can't tell which commit this is, so the run won't be traceable to one")
        if meta["sessions"]:
            last = {k: v for k, v in meta["sessions"][-1].items() if k != "started"}
            changed = sorted(k for k in now if now[k] != last.get(k))
            if changed:
                # Not an error: committing a doc change shouldn't strand a run. But the
                # games now span two versions, so say it and keep both on record.
                print(f"warning: resuming {self.dir.name} with a different {', '.join(changed)}")
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        meta["sessions"].append({"started": started, **now})
        _replace(self._meta, json.dumps(meta, indent=2))

    def _recover(self) -> set[int]:
        """Cut off whatever an interrupted append left behind; return the seeds that count."""
        _truncate(self._games, _complete_length(self._games))
        done = {row["seed"] for row in _rows(self._games)}

        # Appends are sequential, so steps of an unrecorded game can only be at the end.
        keep = 0
        if self._steps.exists():
            complete = _complete_length(self._steps)
            with self._steps.open("rb") as f:
                while f.tell() < complete:
                    if json.loads(f.readline())["seed"] not in done:
                        break
                    keep = f.tell()
        _truncate(self._steps, keep)
        return done


def experiment(cfg: RunConfig) -> dict[str, object]:
    """The settings that decide how games turn out, flat: {'env.ascension': 0, ...}.

    Leaves out what only affects speed or where files go, so a run can be resumed with a
    lower concurrency after running out of memory.
    """
    sections = cfg.model_dump(mode="json", include={
        "env": True, "policy": True, "rollout": {"max_steps"},
        "eval": {"seeds", "step_timeout", "invalid_output"},
    })
    return {f"{name}.{key}": value for name, section in sections.items()
            for key, value in section.items()}


def differences(a: dict, b: dict) -> list[str]:
    """['env.ascension: 0 -> 5', ...]"""
    return [f"{k}: {a.get(k)} -> {b.get(k)}" for k in {**a, **b} if a.get(k) != b.get(k)]


@dataclass(frozen=True)
class SavedRun:
    """A run as read back for analysis."""

    name: str
    games: list[GameRecord]
    config: RunConfig
    meta: dict


def read_run(run_dir: str | Path) -> SavedRun:
    """Read a run without touching it, which makes it safe on one that is still going."""
    run_dir = Path(run_dir).resolve()
    games = run_dir / "games.jsonl"
    if not games.exists():
        raise FileNotFoundError(f"no games in {run_dir}")
    data = games.read_bytes()
    lines = data[:data.rfind(b"\n") + 1].splitlines()       # the last one may be half-written
    return SavedRun(
        name=run_dir.name,
        games=[GameRecord(**json.loads(line)) for line in lines],
        config=load_config(run_dir / "config.yaml"),
        meta=json.loads((run_dir / "meta.json").read_text(encoding="utf-8")),
    )


def _append(path: Path, records: list) -> None:
    data = "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in records)
    with path.open("ab") as f:
        f.write(data.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())        # survive a power cut, not just a dead process


def _rows(path: Path):
    if path.exists():
        with path.open("rb") as f:
            for line in f:
                yield json.loads(line)


def _complete_length(path: Path) -> int:
    """Bytes up to and including the last newline; what follows is a half-written line."""
    if not path.exists():
        return 0
    length = 0
    with path.open("rb") as f:
        for line in f:
            if line.endswith(b"\n"):
                length += len(line)
    return length


def _truncate(path: Path, length: int) -> None:
    if path.exists() and path.stat().st_size > length:
        os.truncate(path, length)


def _replace(path: Path, text: str) -> None:
    """Write a whole file so that a crash leaves either the old one or the new one."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _versions() -> dict:
    """What produced these games. None means it could not be determined."""
    status = _git(_REPO_ROOT, "status", "--porcelain")
    try:
        vllm = version("vllm")
    except PackageNotFoundError:
        vllm = None
    return {
        "git_sha": _git(_REPO_ROOT, "rev-parse", "HEAD"),
        "git_dirty": None if status is None else bool(status),
        "engine_sha": _git(_REPO_ROOT / "sts_lightspeed", "rev-parse", "HEAD"),
        "vllm": vllm,
        "gpu": _output("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"),
        "python": platform.python_version(),
        "platform": platform.platform(),
    }


def _git(repo: Path, *args: str) -> str | None:
    # Without its own .git, a submodule directory would answer with the parent's sha.
    if not (repo / ".git").exists():
        return None
    # safe.directory: in Docker the mounted checkout belongs to another user.
    # autocrlf: or Windows line endings make the same checkout look dirty from Docker.
    return _output(_GIT, "-c", "safe.directory=*", "-c", "core.autocrlf=input",
                   "-C", str(repo), *args)


def _output(*cmd: str) -> str | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=True,
                              timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
