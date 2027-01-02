"""LoRA SFT on the recorded fights. The adapter goes to data/sft/output/<name>.

    python -m training.sft --name sft-v1
    python -m training.sft --name sft-v2 --potion-share 0.1
    python -m training.sft --name sft-v3 --potion-share 0.1 --n-train 20000
"""
import argparse
from pathlib import Path

import torch
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

from configs.config import load_config
from training.sft_data import load_data

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OUTPUT_DIR = _REPO_ROOT / "data" / "sft" / "output"


def main():
    parser = argparse.ArgumentParser(prog="python -m training.sft")
    parser.add_argument("--name", required=True, help="new directory under data/sft/output")
    parser.add_argument("--n-train", type=int, default=5_000, help="number of training examples")
    parser.add_argument("--potion-share", type=float, default=None, help="part of the training "
                        "examples that uses a potion (default: as recorded, about 0.03)")
    cli = parser.parse_args()
    output = _OUTPUT_DIR / cli.name
    if output.exists():
        parser.error(f"{output} already exists; pick another --name")

    policy = load_config("configs/frozen_v2/direct.yaml").policy     # same model as the baseline
    model = AutoModelForCausalLM.from_pretrained(
        policy.model, revision=policy.model_revision, dtype=torch.bfloat16)
    tokenizer = AutoTokenizer.from_pretrained(policy.model, revision=policy.model_revision)

    train, val = load_data(n_train=cli.n_train, n_val=200, potion_share=cli.potion_share)

    args = SFTConfig(
        output_dir=str(output),
        max_length=2600,
        num_train_epochs=1,
        per_device_train_batch_size=2,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=4,      # 2 x 4 = 8 examples per update
        gradient_checkpointing=True,
        bf16=True,
        learning_rate=1e-4,
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=100,
        save_steps=100,
        save_total_limit=3,
        report_to="none",
    )
    peft_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules="all-linear",
        task_type="CAUSAL_LM",
    )
    trainer = SFTTrainer(model=model, args=args, train_dataset=train, eval_dataset=val,
                         processing_class=tokenizer, peft_config=peft_config)
    trainer.train()
    trainer.save_model(str(output))


if __name__ == "__main__":
    main()
