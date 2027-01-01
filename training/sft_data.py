"""The recorded fights (training/record_sft.py) as train and validation sets for SFTTrainer.

    from training.sft_data import load_data
    train, val = load_data(n_train=5_000, n_val=500)
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from agent.prompts import SYSTEM_PROMPTS

_REPO_ROOT = Path(__file__).resolve().parents[1]
FULL = _REPO_ROOT / "data" / "sft" / "full" / "steps.jsonl"

# Split by game: two decisions from one fight have almost the same prompt, so splitting by
# example would put near copies of the training data into validation.
VAL_FROM = 200_950          # the last 50 of the 1,000 recorded games


def keep(example: dict) -> bool:
    """Only fights the bot expects to win, and moves that beat the next best by 1 HP or more.

    100 points are 1 HP at the end of a won fight. Below 1,000 the bot found a win in few or
    none of its versions of the fight, and there the scores are on another scale.
    """
    best, *others = example["scores"].values()      # best first
    return best >= 1000 and (not others or best - others[0] >= 100)


def to_chat(example: dict) -> dict:
    """With prompt and completion apart, TRL computes the loss on the completion only."""
    return {
        "prompt": [
            {"role": "system", "content": SYSTEM_PROMPTS["direct"]},
            {"role": "user", "content": example["prompt"]},
        ],
        "completion": [{"role": "assistant", "content": example["answer"]}],
    }


def load_examples(path: str | Path = FULL, n_train: int | None = None, n_val: int | None = None,
                  seed: int = 0, potion_share: float | None = None) -> tuple[list[dict], list[dict]]:
    """(train, validation), filtered. n_train and n_val pick that many at random; None: all.

    `potion_share` sets which part of the training examples uses a potion (about 3% otherwise).
    Validation never changes, so runs with different shares can be compared on it.
    """
    if potion_share is not None and n_train is None:
        raise ValueError("potion_share needs n_train")
    train, val = [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            example = json.loads(line)
            if keep(example):
                (val if example["seed"] >= VAL_FROM else train).append(example)
    rng = random.Random(seed)
    for examples, n in ((train, n_train), (val, n_val)):
        rng.shuffle(examples)
        if examples is train and potion_share is not None:
            _set_potion_share(examples, n, potion_share)
        if n is not None:
            del examples[n:]
    return train, val


def _set_potion_share(examples: list[dict], n: int, share: float) -> None:
    """Cut the shuffled `examples` to n: the first ones of each kind, still in shuffled order."""
    left = {True: round(n * share)}
    left[False] = n - left[True]
    picked = []
    for example in examples:
        uses_potion = example["key"].startswith("use_potion")
        if left[uses_potion]:
            left[uses_potion] -= 1
            picked.append(example)
    if len(picked) < n:
        raise ValueError(f"not enough examples for {n} with a potion share of {share}")
    examples[:] = picked


def load_data(path: str | Path = FULL, n_train: int | None = None, n_val: int | None = None,
              seed: int = 0, potion_share: float | None = None):
    """The same as two `datasets.Dataset`s, ready for SFTTrainer."""
    from datasets import Dataset        # only in Docker

    train, val = load_examples(path, n_train, n_val, seed, potion_share)
    return tuple(Dataset.from_list([to_chat(x) for x in examples]) for examples in (train, val))
