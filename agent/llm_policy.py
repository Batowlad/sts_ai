"""LLM-as-policy wrapper. TODO."""
import sys
from pathlib import Path

# Run this file directly and sys.path[0] is its own directory, so the `env.` /
# `agent.` package imports below would not resolve. Same shim as env/game_interface.py.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


import json
import random

from vllm import LLM, SamplingParams

from agent.prompts import SYSTEM_PROMPTS
from agent.interface import Completion, Query

_DUMP_PATH = _REPO_ROOT / "data" / "state_dump.jsonl"

class LLMPolicy:
    def __init__(self, cfg):
        self.cfg = cfg
        self.system_prompt = SYSTEM_PROMPTS[self.cfg.policy.system_prompt]
        self.model = LLM(model=self.cfg.policy.model,
                    revision=self.cfg.policy.model_revision,
                    tokenizer_revision=self.cfg.policy.model_revision,
                    dtype="bfloat16",
                    trust_remote_code=True,
#                   quantization="bitsandbytes" - for now commented out, not sure if it will be necessary tbh
                    gpu_memory_utilization=0.7
                    )
        self.tokenizer = self.model.get_tokenizer()


    def tokenize_state(self, state: str) -> list[int]:
        return self.tokenizer.apply_chat_template(
            [{"role": "system", "content": self.system_prompt},
            {"role": "user", "content": state}],
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
        )["input_ids"]


    def _sampling_params(self, q: Query) -> SamplingParams:
        rng = random.Random(f"{self.cfg.policy.seed}:{q.seed}:{q.step}")
        return SamplingParams(
            temperature=self.cfg.policy.temperature,
            top_p=self.cfg.policy.top_p,
            max_tokens=self.cfg.policy.max_tokens,
            seed=rng.getrandbits(32),
        )


    def dump_state(self, state: str, **meta) -> list[int]:
        _DUMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(_DUMP_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"state": state, "tokens": len(self.tokenize_state(state)), **meta}, ensure_ascii=False) + "\n")

    def act_batch(self, queries: list[Query]) -> list[Completion]:
        tokenized = [self.tokenize_state(q.prompt) for q in queries]
        sampling_params = [self._sampling_params(q) for q in queries]
        results = self.model.generate(tokenized, sampling_params, use_tqdm=False)

        return [
            Completion(
                text=r.outputs[0].text,
                prompt_tokens=len(r.prompt_token_ids),
                completion_tokens=len(r.outputs[0].token_ids),
                finish_reason=r.outputs[0].finish_reason,
            )
            for r in results]

if __name__ == "__main__":
    import argparse
    from agent.runner import Game
    from configs.config import load_config
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=None,
                        help="path to a YAML config (default: configs/default.yaml)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    policy = LLMPolicy(cfg)
    query = Game(cfg.env.seed, cfg).turn().query
    print(policy.act_batch([query])[0])
