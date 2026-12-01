# M10t Cloud GPU Fine-Tuning Guide (Kaggle Notebooks)

Never run 1B–3B LLM training on your 8 GB laptop. Run training on a **free Kaggle GPU Notebook** (T4 x2 or P100):

## Step 1 — Generate the Dataset Locally (CPU, Fast, Zero GPU Needed)
Run in your WSL2 terminal inside `/home/aoun/SCD PROJECT SEMESTER 5`:
```bash
.venv/bin/python -m jobs.finetune.build_dataset --target 360 --use-llm
```
*(If Groq rate-limits during drafting, omit `--use-llm` first or draft in smaller batches, then inspect/edit.)*

This creates:
- `jobs/finetune/data/train.jsonl` (80% of ideas)
- `jobs/finetune/data/test.jsonl` (20% of ideas — zero idea overlap with train)

## Step 2 — Hand-Check at Least 60 Test Examples (Required by Guide §6.1)
1. Open `jobs/finetune/data/test.jsonl` in VS Code.
2. Review **at least 60 lines** (covering all 6 dimensions and scores 0–5), fix any `score` / `evidence_ids` / `reason` values that need correction, and change `"checked": false` to `"checked": true`.

## Step 3 — Train on Kaggle (Free GPU)
1. Go to [kaggle.com](https://www.kaggle.com) → **Create → New Notebook**.
2. In the right-hand **Notebook Options** panel:
   - **Accelerator**: select **GPU T4 x2** (or **GPU P100**).
   - **Internet**: toggle **ON** (needed to download Hugging Face packages and `Qwen/Qwen2.5-1.5B-Instruct`).
   - *(Optional)* **Persistence**: enable **Files only** so outputs under `/kaggle/working` are preserved.
3. Upload your training files (`config/finetune.yaml`, `jobs/finetune/train_lora.py`, `jobs/finetune/data/train.jsonl`, `jobs/finetune/data/test.jsonl`) via **+ Add Input → Upload** (create a private Kaggle Dataset named e.g. `cs4032-finetune-data`, which mounts at `/kaggle/input/cs4032-finetune-data/`).
4. In Cell 1 of your Kaggle Notebook, install the ML packages:
   ```bash
   !pip install -q torch transformers peft trl datasets bitsandbytes accelerate pyyaml
   ```
5. In Cell 2, run training + merge the LoRA adapter into `/kaggle/working/scorer-lora`:
   ```bash
   !python /kaggle/input/cs4032-finetune-data/train_lora.py \
     --config /kaggle/input/cs4032-finetune-data/finetune.yaml \
     --train-file /kaggle/input/cs4032-finetune-data/train.jsonl \
     --eval-file /kaggle/input/cs4032-finetune-data/test.jsonl \
     --output-dir /kaggle/working/scorer-lora \
     --merge
   ```
6. Record the training & validation loss per epoch from the Kaggle output, then download `/kaggle/working/scorer-lora/merged` (or push it to Hugging Face Hub / a GitHub Release asset — **never** commit large weights directly to Git).

## Step 4 — Evaluate Base vs Fine-Tuned vs Hosted (`Project_Guide.pdf` §6.3)
Run evaluation on your hand-checked `test.jsonl` (using your Kaggle GPU for base & fine-tuned models, and `jobs/finetune/evaluate_models.py` for the hosted model) and record all 6 metrics in `eval/finetune/comparison.md` (plus 1 concrete failure example where fine-tuning did not help).
