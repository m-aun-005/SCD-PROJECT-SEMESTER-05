# M10 fine-tuning run v2 (Kaggle T4, 2026-12-04)

Base `Qwen/Qwen2.5-1.5B-Instruct`, QLoRA 4-bit NF4, r=16, alpha=32, dropout 0.05, lr 2e-4, 3 epochs,
batch 4 x grad-accum 4, warmup 10 steps, fp16 with float32 adapter weights. 295 train / 65 test rows,
57 optimizer steps. Source: `trainer_state_v2.json`.

| Step | Epoch | Train loss | Eval loss | Eval token accuracy |
|---:|---:|---:|---:|---:|
| 10 | 0.54 | 2.518 | | |
| 19 | 1 | | **1.438** | 72.3% |
| 20 | 1.05 | 1.616 | | |
| 30 | 1.59 | 1.305 | | |
| 38 | 2 | | **1.255** | 74.5% |
| 40 | 2.11 | 1.228 | | |
| 50 | 2.65 | 1.174 | | |
| 57 | 3 | | **1.222** | 75.0% |
