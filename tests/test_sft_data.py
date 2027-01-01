"""Tests for training/sft_data.py. Needs neither the engine nor the recorded data.

    python tests/test_sft_data.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.prompts import SYSTEM_PROMPTS
from training.sft_data import VAL_FROM, keep, load_examples, to_chat


def _example(seed=1, step=0, scores=(9000, 8000)):
    return {"seed": seed, "step": step, "prompt": f"state {seed}/{step}", "answer": '{"action": "a"}',
            "key": "end_turn", "scores": {f"k{i}": s for i, s in enumerate(scores)}}


def test_keeps_only_clear_choices_in_winnable_fights():
    assert keep(_example(scores=(9000, 8900))) and keep(_example(scores=(9000,)))
    assert not keep(_example(scores=(9000, 8901)))
    assert not keep(_example(scores=(999, 10)))


def test_split_is_by_game_and_repeatable():
    rows = [_example(seed, step) for seed in range(VAL_FROM - 5, VAL_FROM + 5) for step in range(4)]
    rows.append(_example(1, 0, scores=(9000, 8999)))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "steps.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        train, val = load_examples(path)
        assert len(train) == len(val) == 20
        assert max(x["seed"] for x in train) < VAL_FROM <= min(x["seed"] for x in val)
        small, _ = load_examples(path, n_train=3)
        assert len(small) == 3 and small == load_examples(path, n_train=3)[0] == train[:3]


def test_potion_share_changes_only_the_training_mix():
    rows = [{**_example(seed, step), "key": "use_potion:X" if step == 0 else "end_turn"}
            for seed in range(VAL_FROM - 20, VAL_FROM + 5) for step in range(10)]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "steps.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        plain, val = load_examples(path, n_train=40, n_val=10)
        mixed, same_val = load_examples(path, n_train=40, n_val=10, potion_share=0.25)
        assert len(mixed) == 40 and sum(x["key"] == "use_potion:X" for x in mixed) == 10
        assert len({(x["seed"], x["step"]) for x in mixed}) == 40       # nothing twice
        assert val == same_val and len(plain) == 40
        for kwargs in ({"n_train": 40, "potion_share": 0.9}, {"potion_share": 0.1}):
            try:
                load_examples(path, **kwargs)
            except ValueError:
                continue
            raise AssertionError(kwargs)


def test_chat_has_the_eval_prompt_and_only_the_answer_as_completion():
    chat = to_chat(_example())
    assert [m["role"] for m in chat["prompt"]] == ["system", "user"]
    assert chat["prompt"][0]["content"] == SYSTEM_PROMPTS["direct"]
    assert chat["completion"] == [{"role": "assistant", "content": '{"action": "a"}'}]


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"  ok  {name}")
    print("all SFT data tests passed")


if __name__ == "__main__":
    main()
