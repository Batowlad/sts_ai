"""The frozen baseline setup (configs/frozen/, git tag baseline-v1) must not change.

    python tests/test_frozen.py

If this fails, undo the edit. A new setup gets new files and a new tag, not a new hash here.
"""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.storage import differences, experiment
from configs.config import load_config

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
FROZEN = {
    "frozen/random.yaml": "a16285ced239",
    "frozen/direct.yaml": "cdad9bba222e",
    "frozen/direct_drop.yaml": "63cb4de18ac6",
    "frozen/no_strategy.yaml": "223e1773666e",
    "seeds/dev.txt": "f6f5a995a907",
    "seeds/test.txt": "1208d2a5ab8b",
}


def _load(name):
    return experiment(load_config(CONFIGS / "frozen" / f"{name}.yaml"))


def test_files_are_unchanged():
    for name, sha in FROZEN.items():
        data = (CONFIGS / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(data).hexdigest()[:12] == sha, name


def test_every_frozen_config_is_covered():
    assert {f"frozen/{p.name}" for p in (CONFIGS / "frozen").iterdir()} <= set(FROZEN)


def test_runs_differ_only_where_they_should():
    base = _load("no_strategy")
    assert differences(base, _load("direct")) == ["policy.system_prompt: no_strategy -> direct"]
    assert differences(_load("direct"), _load("direct_drop")) == ["policy.drop_rate: 0.0 -> 0.077"]
    assert differences(base, _load("random")) == ["policy.kind: llm -> random"]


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
