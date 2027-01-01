"""Typed run configuration.

The other trust boundary worth validating: a YAML file a human edits by hand. A typo in
a key or a string where an int belongs should fail at startup with a message naming the
field, not forty minutes into a training run.

    from configs.config import load_config
    cfg = load_config()                      # configs/default.yaml
    cfg = load_config("configs/grpo.yaml")   # anything else
    cfg.env.seed, cfg.rollout.max_steps, ...

`extra="forbid"` means a key this file does not know about is an error rather than a
setting that silently does nothing - the failure mode that makes hand-edited YAML
miserable to debug.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

_REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = _REPO_ROOT / "configs" / "default.yaml"


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EnvConfig(_Section):
    character: str = "IRONCLAD"
    seed: int = 42
    ascension: int = Field(default=0, ge=0, le=20)
    reveal_draw_pile: bool = False      # hidden information; on only for debugging
    # What the prompt describes. Each one costs tokens; eval/metrics.md says how to
    # measure whether it pays for them.
    describe_hand: bool = True          # card text for the hand, in combat
    describe_deck: bool = True          # card text for the deck, out of combat
    route_summary: bool = True          # per-choice room counts on the map screen
    ascii_map: bool = False             # the engine's ASCII map, mostly for debugging


class RolloutConfig(_Section):
    episodes: int = Field(default=1, gt=0)
    max_steps: int = Field(default=2000, gt=0)      # per game; eval uses this one too
    max_battles: int | None = Field(default=None, gt=0)
    out_dir: Path = Path("data/rollouts")
    log_observations: bool = True       # write the full snapshot, not just the action


class PolicyConfig(_Section):
    kind: Literal["random", "first_legal", "llm"] = "random"
    seed: int = 0                       # the policy's own randomness, not the game's
    model: str = "Qwen/Qwen2.5-1.5B-Instruct"
    model_revision: str | None = None   # Hugging Face commit; None = whatever is newest there
    # LoRA directory from training/sft.py, played on top of `model`. Relative to the repo root;
    # None = the untrained model.
    adapter: str | None = None
    temperature: float = Field(default=1.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, gt=0)
    top_p: float = Field(default=1.0, gt=0.0, le=1.0)
    # Which prompt in agent/prompts.py. A Literal so a typo fails here, at startup.
    system_prompt: Literal["strategy", "no_strategy", "no_strategy_v2", "direct"] = "strategy"
    # Share of answers thrown away and replaced by a random legal move, on purpose. Only for
    # the control run described in agent/drop_answers.py.
    drop_rate: float = Field(default=0.0, ge=0.0, le=1.0)

    @property
    def asks_for_reasoning(self) -> bool:
        """Whether the user message asks for reasoning too; it has to match the system prompt."""
        return self.system_prompt != "direct"


class EvalConfig(_Section):
    seeds: Path = Path("configs/seeds/dev.txt")     # one game per seed, see eval/seeds.py
    out_dir: Path = Path("results")
    # Games at once, so also the policy's batch size. Only affects speed and memory.
    concurrency: int = Field(default=32, gt=0)
    step_timeout: float = Field(default=30.0, gt=0)     # seconds until the engine counts as hung
    # What happens to an answer that isn't a legal action. One rule so far; it is here so
    # that every run's config.yaml says which one it was played under.
    invalid_output: Literal["random_legal"] = "random_legal"


class TrainingConfig(_Section):
    algorithm: str = "sft"              # 'sft' | 'grpo' | 'ppo'
    learning_rate: float = Field(default=1e-5, gt=0)
    batch_size: int = Field(default=8, gt=0)
    epochs: int = Field(default=1, gt=0)
    output_dir: Path = Path("training/runs")


class RunConfig(_Section):
    env: EnvConfig = EnvConfig()
    rollout: RolloutConfig = RolloutConfig()
    policy: PolicyConfig = PolicyConfig()
    eval: EvalConfig = EvalConfig()
    training: TrainingConfig = TrainingConfig()


def load_config(path: str | Path | None = None) -> RunConfig:
    """Parse and validate a run config. An empty file is valid and means all defaults."""
    path = Path(path) if path is not None else DEFAULT_CONFIG
    if not path.is_absolute():
        path = _REPO_ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"no config at {path}")

    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: top level must be a mapping, got {type(raw).__name__}")

    try:
        return RunConfig.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"{path.name} is invalid\n{exc}") from None


if __name__ == "__main__":
    print(load_config().model_dump_json(indent=2))
