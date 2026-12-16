"""The held-out game seeds, and the line that keeps training away from them.

    configs/seeds/dev.txt    50 seeds, for iterating on prompts and encodings
    configs/seeds/test.txt   300 seeds, for writeup numbers only

Generated once with `write_seed_files()` and frozen. Changing a seed makes every earlier
result incomparable; tuning anything on test.txt makes its numbers meaningless.
"""
from __future__ import annotations

import random
from pathlib import Path

SEED_DIR = Path(__file__).resolve().parents[1] / "configs" / "seeds"
DEV_SEEDS = SEED_DIR / "dev.txt"
TEST_SEEDS = SEED_DIR / "test.txt"

# Eval seeds are at or above this, training seeds below it.
EVAL_SEED_MIN = 1_000_000
_EVAL_SEED_MAX = 1_000_000_000

_HEADERS = {
    DEV_SEEDS: "Dev seeds: iterate on these. Frozen, do not edit (eval/seeds.py).",
    TEST_SEEDS: "Test seeds: writeup numbers only, never tune on them. Frozen, do not edit (eval/seeds.py).",
}


def load_seeds(path: str | Path) -> list[int]:
    """One seed per line; blank lines and '#' comments are skipped."""
    seeds = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        try:
            seeds.append(int(line))
        except ValueError:
            raise ValueError(f"{path}, line {number}: {line!r} is not a seed") from None
    if not seeds:
        raise ValueError(f"{path} has no seeds")
    if len(set(seeds)) != len(seeds):
        raise ValueError(f"{path} repeats a seed")
    return seeds


def draw_seeds() -> dict[Path, list[int]]:
    """The draw behind the committed files. One sample, split in two, so they can't overlap."""
    seeds = random.Random("sts_ai eval seeds v1").sample(range(EVAL_SEED_MIN, _EVAL_SEED_MAX), 350)
    return {DEV_SEEDS: seeds[:50], TEST_SEEDS: seeds[50:]}


def write_seed_files() -> None:
    """Refuses to overwrite: see the module docstring."""
    for path, seeds in draw_seeds().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.write(f"# {_HEADERS[path]}\n" + "".join(f"{s}\n" for s in seeds))


if __name__ == "__main__":
    write_seed_files()
