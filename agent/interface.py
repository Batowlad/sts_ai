"""What the runner asks a policy, and what it gets back.

Kept free of vLLM, torch and the engine, so the random policy and the tests can use it
without a GPU. Batched even when the batch is one game: the LLM needs that for speed, and
changing the interface later would mean changing every caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Query:
    """One game's pending decision."""

    seed: int
    step: int
    state_text: str                 # render(obs)
    legal_text: str                 # the legal-action block, keys included
    legal_keys: frozenset[str]

    @property
    def prompt(self) -> str:
        """The user message. The system prompt belongs to the policy, not the game."""
        return f"{self.state_text}\n{self.legal_text}"


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    finish_reason: str | None = None    # vLLM's; 'length' means cut off at max_tokens


class Policy(Protocol):
    def act_batch(self, queries: list[Query]) -> list[Completion]:
        """One completion per query, in the same order."""
        ...
