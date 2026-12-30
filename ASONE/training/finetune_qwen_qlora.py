"""4-bit QLoRA fine-tuning script for ASONE tuned for 6 GB VRAM (RTX 3050 Laptop)."""

from __future__ import annotations

import argparse
import inspect
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Fine-tune Qwen for ASONE with 4-bit QLoRA.")
    parser.add_argument(
        "--base-model",
        default="Qwen/Qwen2.5-1.5B-Instruct",
        help="HuggingFace model ID (1.5B or 3B recommended for 6GB VRAM).",
    )
    parser.add_argument("--dataset", type=Path, default=root / "data" / "asone_sft_dataset.jsonl")
    parser.add_argument("--output-dir", type=Path, default=root / "outputs" / "asone-qlora")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--max-seq-len", type=int, default=1024)
    parser.add_argument("--lr", type=float, default=2e-4)
    args = parser.parse_args()

    if not args.dataset.exists():
        raise FileNotFoundError(f"Dataset not found: {args.dataset}. Run training/prepare_dataset.py first.")

    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    use_cuda = torch.cuda.is_available()
    print(f"[QLoRA] CUDA available: {use_cuda}" + (f" ({torch.cuda.get_device_name(0)})" if use_cuda else ""))

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.float16,
    )

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        args.base_model,
        quantization_config=bnb_config if use_cuda else None,
        device_map="auto" if use_cuda else None,
        trust_remote_code=True,
    )
    model.config.use_cache = False

    lora_config = LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )

    dataset = load_dataset("json", data_files=str(args.dataset), split="train")

    def format_row(example: dict) -> dict:
        text = tokenizer.apply_chat_template(example["messages"], tokenize=False, add_generation_prompt=False)
        return {"text": text}

    formatted_ds = dataset.map(format_row)

    sft_kwargs: dict = {
        "output_dir": str(args.output_dir),
        "num_train_epochs": args.epochs,
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": 4,
        "learning_rate": args.lr,
        "fp16": use_cuda,
        "logging_steps": 1,
        "save_strategy": "no",
        "gradient_checkpointing": use_cuda,
        "report_to": "none",
    }
    sig_params = inspect.signature(SFTConfig.__init__).parameters
    if "max_length" in sig_params:
        sft_kwargs["max_length"] = args.max_seq_len
    elif "max_seq_length" in sig_params:
        sft_kwargs["max_seq_length"] = args.max_seq_len
    if "dataset_text_field" in sig_params:
        sft_kwargs["dataset_text_field"] = "text"

    sft_config = SFTConfig(**sft_kwargs)

    trainer_kwargs: dict = {
        "model": model,
        "args": sft_config,
        "train_dataset": formatted_ds,
        "peft_config": lora_config,
    }
    trainer_params = inspect.signature(SFTTrainer.__init__).parameters
    if "processing_class" in trainer_params:
        trainer_kwargs["processing_class"] = tokenizer
    else:
        trainer_kwargs["tokenizer"] = tokenizer

    trainer = SFTTrainer(**trainer_kwargs)
    train_result = trainer.train()
    print(f"[QLoRA] Training complete. Metrics: {train_result.metrics}")

    adapter_dir = args.output_dir / "adapter"
    trainer.model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)

    modelfile = args.output_dir / "Modelfile"
    modelfile.write_text(
        f"FROM {args.base_model}\n"
        f"ADAPTER {adapter_dir}\n"
        'SYSTEM "You are ASONE, the user\'s personal automated AI assistant."\n',
        encoding="utf-8",
    )
    print(f"[QLoRA] Saved adapter to {adapter_dir}")
    print(f"[QLoRA] Generated Ollama Modelfile template at {modelfile}")


if __name__ == "__main__":
    main()
