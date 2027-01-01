"""LoRA SFT on the recorded fights.   python -m training.sft"""
from pathlib import Path

import torch
from peft import LoraConfig
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

from configs.config import load_config
from training.sft_data import load_data

_REPO_ROOT = Path(__file__).resolve().parents[1]
_OUTPUT_PATH = _REPO_ROOT / "data" / "sft" / "output" / "sft-v1"


def main():
    policy = load_config("configs/frozen_v2/direct.yaml").policy     # same model as the baseline
    model = AutoModelForCausalLM.from_pretrained(
        policy.model, revision=policy.model_revision, dtype=torch.bfloat16)
    tokenizer = AutoTokenizer.from_pretrained(policy.model, revision=policy.model_revision)

    train, val = load_data(n_train=5_000, n_val=200)

    args = SFTConfig(
        output_dir=str(_OUTPUT_PATH),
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
    trainer.save_model(str(_OUTPUT_PATH))


if __name__ == "__main__":
    main()
