"""Tests for the system prompts.

    python tests/test_prompts.py
"""
import hashlib
import re
import sys
from pathlib import Path
from typing import get_args

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.prompts import SYSTEM_PROMPTS
from agent.runner import Game
from configs.config import PolicyConfig, RunConfig
from env.action_parser import parse_decision

# Prompts with results on record (results/NOTES.md). Changing one orphans its results.
EVALUATED = {
    "strategy": "b69a6188d57a",
    "no_strategy": "d90375c5f1d7",
    "no_strategy_v2": "e237424c6344",
    "direct": "841776244f51",
}


def test_config_knows_every_prompt():
    assert set(get_args(PolicyConfig.model_fields["system_prompt"].annotation)) == set(SYSTEM_PROMPTS)


def test_evaluated_prompts_are_frozen():
    for name, sha in EVALUATED.items():
        assert hashlib.sha256(SYSTEM_PROMPTS[name].encode()).hexdigest()[:12] == sha, name


def test_example_replies_parse():
    for name, prompt in SYSTEM_PROMPTS.items():
        replies = re.findall(r"^Reply:\n(.*?)(?=\n\nExample|\n</examples>)", prompt, re.M | re.S)
        assert len(replies) == 3, name
        for reply in replies:
            parse_decision(reply)
            assert (reply.startswith("{")) == (name == "direct"), reply


def test_direct_never_asks_for_reasoning():
    assert "reasoning" not in SYSTEM_PROMPTS["direct"].lower()
    for name in SYSTEM_PROMPTS:
        cfg = RunConfig.model_validate({"policy": {"system_prompt": name}})
        prompt = Game(42, cfg).turn().query.prompt
        assert ("your reasoning" in prompt) == (name != "direct")
        assert prompt.endswith('as JSON: {"action": "<key>"}')


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all prompt tests passed")


if __name__ == "__main__":
    main()
