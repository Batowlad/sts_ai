"""The frozen baseline setups must not change: configs/frozen/ (git tag baseline-v1) and
configs/frozen_v2/ (baseline-v2, the current one, which also pins the state text).

    python tests/test_frozen.py

If this fails, undo the edit. A new setup gets new files and a new tag, not a new hash here.
"""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.random_policy import RandomPolicy
from agent.runner import run_episode
from agent.storage import differences, experiment
from configs.config import load_config

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
FROZEN = {
    "frozen/random.yaml": "a16285ced239",
    "frozen/direct.yaml": "cdad9bba222e",
    "frozen/direct_drop.yaml": "63cb4de18ac6",
    "frozen/no_strategy.yaml": "223e1773666e",
    "frozen_v2/direct.yaml": "8fe0b13009ed",
    "frozen_v2/direct_drop.yaml": "d14f6422e08f",
    "frozen_v2/no_strategy.yaml": "bed9f4ea44c2",
    "seeds/dev.txt": "f6f5a995a907",
    "seeds/test.txt": "1208d2a5ab8b",
}
# Of every prompt in the first random games of PROMPT_SEEDS, as baseline-v2 renders them.
PROMPTS_V2 = "a8f2060efa0f"
PROMPT_SEEDS = range(3_000, 3_010)


def _load(name, folder="frozen"):
    return experiment(load_config(CONFIGS / folder / f"{name}.yaml"))


def test_files_are_unchanged():
    for name, sha in FROZEN.items():
        data = (CONFIGS / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(data).hexdigest()[:12] == sha, name


def test_every_frozen_config_is_covered():
    for folder in ("frozen", "frozen_v2"):
        assert {f"{folder}/{p.name}" for p in (CONFIGS / folder).iterdir()} <= set(FROZEN)


def test_runs_differ_only_where_they_should():
    base = _load("no_strategy")
    assert differences(base, _load("direct")) == ["policy.system_prompt: no_strategy -> direct"]
    assert differences(_load("direct"), _load("direct_drop")) == ["policy.drop_rate: 0.0 -> 0.077"]
    assert differences(base, _load("random")) == ["policy.kind: llm -> random"]


def test_v2_only_changed_the_state_text():
    for name in ("direct", "direct_drop", "no_strategy"):
        assert _load(name) == _load(name, "frozen_v2")


def test_state_text_is_unchanged():
    """The settings can all match while env/ or game_data/ changes what the model reads."""
    digest = hashlib.sha256()
    for seed in PROMPT_SEEDS:
        _, steps = run_episode(seed, RandomPolicy(), load_config(CONFIGS / "frozen_v2" / "direct.yaml"))
        for s in steps:
            digest.update(s.prompt.encode())
    assert digest.hexdigest()[:12] == PROMPTS_V2, digest.hexdigest()[:12]


def test_same_settings_as_the_dev_runs():
    """Except for the seeds and the pinned model, this is what was chosen on the dev seeds."""
    dev = experiment(load_config())
    changed = {d.split(":")[0] for d in differences(dev, _load("no_strategy"))}
    assert changed == {"policy.kind", "policy.model_revision", "eval.seeds"}


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all frozen setup tests passed")


if __name__ == "__main__":
    main()
