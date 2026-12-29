"""Throws away a share of a policy's answers, as if they had been unusable.

A control for comparing prompts: the reasoning prompts lose about 8% of their choices to
random fallback moves and the answer-only one almost none. Giving the second the same
handicap shows how much of the gap comes from that. Set with `policy.drop_rate`.
"""
from __future__ import annotations

import random
from dataclasses import replace

from agent.interface import Completion, Policy, Query

DROPPED = "dropped"                 # finish_reason of a thrown away answer


class DropAnswers:
    def __init__(self, policy: Policy, rate: float, seed: int = 0):
        self.policy = policy
        self.rate = rate
        self.seed = seed

    def act_batch(self, queries: list[Query]) -> list[Completion]:
        # Emptied rather than swapped for a random key, so the runner's own fallback plays
        # the move and counts it, exactly like a real unusable answer.
        return [replace(c, text="", finish_reason=DROPPED) if self._drops(q) else c
                for q, c in zip(queries, self.policy.act_batch(queries), strict=True)]

    def _drops(self, q: Query) -> bool:
        # Seeded per decision, so it doesn't depend on which games share a batch.
        return random.Random(f"drop:{self.seed}:{q.seed}:{q.step}").random() < self.rate
