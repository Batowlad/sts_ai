"""Uniformly random legal play: the floor every other policy has to beat."""
from __future__ import annotations

import json
import random

from agent.interface import Completion, Query


class RandomPolicy:
    """Answers in the same JSON the LLM has to produce, so random games exercise the
    real parser on every step."""

    def __init__(self, policy_seed: int = 0):
        self.policy_seed = policy_seed

    def act_batch(self, queries: list[Query]) -> list[Completion]:
        return [Completion(json.dumps({"action": self._pick(q)})) for q in queries]

    def _pick(self, q: Query) -> str:
        # Seeded per decision rather than from one running stream, so a game plays out
        # the same whichever other games share its batch.
        rng = random.Random(f"{self.policy_seed}:{q.seed}:{q.step}")
        # sorted: set order changes between processes (string hashing is salted).
        return rng.choice(sorted(q.legal_keys))
