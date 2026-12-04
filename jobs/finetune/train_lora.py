"""Reproducible QLoRA/LoRA fine-tuning script for M10t (run on Colab/Kaggle GPU, NOT 8GB laptop)."""

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml


def load_finetune_config(path: str | Path = "config/finetune.yaml") -> dict[str, Any]:
    return dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train 1B-3B LoRA scorer on cloud GPU")
    parser.add_argument("--config", default="config/finetune.yaml")
    parser.add_argument("--train-file", default="jobs/finetune/data/train.jsonl")
    parser.add_argument("--eval-file", default="jobs/finetune/data/test.jsonl")
    parser.add_argument("--output-dir", default="models/scorer-lora")
    parser.add_argument("--merge", action="store_true", help="Merge LoRA adapter into base model")
    args = parser.parse_args(argv)

    # Heavy ML libraries imported lazily so local 8GB laptop never requires GPU packages
    try:
        import torch
        import transformers
        from datasets import load_dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            TrainingArguments,
        )
        from trl import SFTTrainer
    except ImportError as exc:
        print(
            "Cloud GPU ML dependencies missing (transformers, peft, trl, datasets, bitsandbytes). "
            f"Run this script on Google Colab or Kaggle T4 GPU. Missing: {exc}"
        )
        return 1

    cfg = load_finetune_config(args.config)
    model_name = str(cfg["base_model"])
    lora_cfg = cfg["lora"]
    train_cfg = cfg["training"]

    tokenizer = AutoTokenizer.from_pretrained(model_name)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    # Precision: bf16 only on GPUs that really support it (A100/L4/H100); T4 and P100 use fp16.
    use_bf16 = bool(train_cfg.get("bf16", False)) and torch.cuda.is_bf16_supported()
    compute_dtype = torch.bfloat16 if use_bf16 else torch.float16
    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=compute_dtype,
    )
    # Load non-quantised weights in the same dtype as the mixed-precision mode. Newer transformers
    # default to bfloat16, which breaks the fp16 gradient scaler ("not implemented for BFloat16").
    major, minor = (int(x) for x in transformers.__version__.split(".")[:2])
    dtype_kw = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
    model = AutoModelForCausalLM.from_pretrained(
        model_name,
        quantization_config=bnb_config,
        device_map="auto",
        **{dtype_kw: compute_dtype},
    )
    model = prepare_model_for_kbit_training(model)

    peft_config = LoraConfig(
        r=int(lora_cfg["r"]),
        lora_alpha=int(lora_cfg["lora_alpha"]),
        lora_dropout=float(lora_cfg["lora_dropout"]),
        target_modules=list(lora_cfg["target_modules"]),
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, peft_config)
    # Standard QLoRA: trainable LoRA weights stay in float32 so the gradient scaler can unscale them
    for param in model.parameters():
        if param.requires_grad:
            param.data = param.data.float()
    model.print_trainable_parameters()

    dataset = load_dataset(
        "json",
        data_files={"train": args.train_file, "validation": args.eval_file},
    )

    training_args = TrainingArguments(
        output_dir=args.output_dir,
        num_train_epochs=float(train_cfg["num_train_epochs"]),
        learning_rate=float(train_cfg["learning_rate"]),
        per_device_train_batch_size=int(train_cfg["per_device_train_batch_size"]),
        gradient_accumulation_steps=int(train_cfg["gradient_accumulation_steps"]),
        warmup_steps=int(train_cfg.get("warmup_steps", 10)),
        eval_strategy=str(train_cfg["eval_strategy"]),
        save_strategy=str(train_cfg["save_strategy"]),
        fp16=not use_bf16,
        bf16=use_bf16,
        logging_steps=10,
        seed=int(cfg.get("seed", 42)),
    )

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=dataset["train"],
        eval_dataset=dataset["validation"],
        args=training_args,
    )
    trainer.train()

    adapter_dir = Path(args.output_dir) / "adapter"
    trainer.model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    print(f"Saved LoRA adapter to {adapter_dir}")

    if args.merge:
        merged = trainer.model.merge_and_unload()
        merged_dir = Path(args.output_dir) / "merged"
        merged.save_pretrained(merged_dir)
        tokenizer.save_pretrained(merged_dir)
        print(f"Saved merged model to {merged_dir}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
