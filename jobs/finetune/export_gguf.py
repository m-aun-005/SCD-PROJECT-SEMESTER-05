"""Merge the LoRA adapter into the base model and export a quantised GGUF for CPU serving.

Run where there is enough RAM (Kaggle/Colab; ~8 GB for a 1.5B model). Needs the ML extras:
    pip install torch transformers peft
and a llama.cpp checkout for the conversion step:
    git clone --depth 1 https://github.com/ggml-org/llama.cpp
    pip install -r llama.cpp/requirements.txt

Example:
    python -m jobs.finetune.export_gguf --adapter scorer-lora/adapter \\
        --llama-cpp ./llama.cpp --out-dir export --quant q4_k_m

Produces export/merged/ (HF weights), export/scorer-lora-f16.gguf and
export/scorer-lora-<quant>.gguf. Upload the quantised file as a GitHub release asset (never commit
weights); the k8s model-import Job downloads it into the model PVC. Pass --base-only to export the
untuned base model the same way (needed for the base vs fine-tuned comparison).
"""

import argparse
import subprocess
import sys
from pathlib import Path

import yaml


def _run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def merge_adapter(base_model: str, adapter_dir: Path | None, merged_dir: Path) -> None:
    import torch
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
    )

    model = AutoModelForCausalLM.from_pretrained(base_model, torch_dtype=torch.float16)
    tokenizer = AutoTokenizer.from_pretrained(base_model)
    if adapter_dir is not None:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, str(adapter_dir)).merge_and_unload()
    merged_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(merged_dir, safe_serialization=True)
    tokenizer.save_pretrained(merged_dir)
    print(f"Saved merged model to {merged_dir}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", default="config/finetune.yaml")
    parser.add_argument("--adapter", default="scorer-lora/adapter")
    parser.add_argument("--base-only", action="store_true", help="export the untuned base")
    parser.add_argument("--llama-cpp", default="llama.cpp", help="path to a llama.cpp checkout")
    parser.add_argument("--out-dir", default="export")
    parser.add_argument("--name", default="")
    parser.add_argument("--quant", default="q4_k_m")
    args = parser.parse_args(argv)

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    base_model = str(cfg["base_model"])
    name = args.name or ("base" if args.base_only else "scorer-lora")
    out = Path(args.out_dir)
    merged_dir = out / f"{name}-merged"
    merge_adapter(base_model, None if args.base_only else Path(args.adapter), merged_dir)

    llama = Path(args.llama_cpp)
    f16 = out / f"{name}-f16.gguf"
    final = out / f"{name}-{args.quant}.gguf"
    _run([sys.executable, str(llama / "convert_hf_to_gguf.py"), str(merged_dir),
          "--outfile", str(f16), "--outtype", "f16"])
    quantize = next(
        (p for p in [llama / "build/bin/llama-quantize", llama / "llama-quantize"] if p.exists()),
        None,
    )
    if quantize is None:
        print(f"llama-quantize not built; serve {f16} or build llama.cpp (cmake -B build && "
              "cmake --build build -t llama-quantize) and re-run.")
        return 0
    _run([str(quantize), str(f16), str(final), args.quant.upper()])
    print(f"GGUF ready: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
