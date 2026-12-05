# M10t fine-tuning results

Current results are from **`scorer-lora@v2`** (GitHub release `scorer-lora-v2`). The earlier
`scorer-lora@v1` run is kept in [`v1/`](v1/).

| File | What it holds |
|---|---|
| `comparison.md`, `comparison.json` | Base vs fine-tuned vs hosted table (Guide §6.3) |
| `raw_outputs.json` | Every model answer for the 65 test rows |
| `no_help_examples.json` | Rows where the fine-tuned model was worse than the base |
| `training_log_v2.md`, `trainer_state_v2.json` | Loss and eval curve of the v2 Kaggle run |

## Comparison (v2, 65 hand-checked test rows)

| Model | MAE | Within 1 pt | Valid JSON | Real evidence ids | Avg latency (ms) | Cost / score ($) |
|---|---:|---:|---:|---:|---:|---:|
| Base Qwen2.5-1.5B-Instruct | 3.750 | 27.7% | 67.7% | 0.0% | 22,491 | 0 |
| **Fine-tuned scorer-lora@v2** | **0.885** | **75.4%** | **100.0%** | **100.0%** | 15,875 | 0 |
| Hosted openai/gpt-oss-120b (Groq) | 1.871 | 20.0% | 47.7% | 0.0% | 1,275 | 0.000264 |

- **Setup.** The local models run as GGUF files with llama-cpp-python on a laptop CPU, so their
  latency is CPU time, not GPU time. The hosted model runs on Groq.
- **Rows.** The 65 rows of `jobs/finetune/data/test.jsonl` are split by idea from the 295
  training rows.
- **MAE.** Mean absolute error on the 0–5 rubric scale, counting only rows where the model
  returned a score.
- **The base model** often scores out of 10 and adds free-text "feedback" instead of the schema.
- **The hosted model** follows the rubric text but often invents its own JSON shape (for example
  `overall` and `criteria`) and never cites evidence ids.

### Compared with v1

v1 was measured on 63 rows before three template labels were replaced, so the two runs differ by
two rows.

| Run | Fine-tuned MAE | Within 1 pt | Valid JSON |
|---|---:|---:|---:|
| v1 | 1.698 | 39.7% | 100.0% |
| v2 | 0.885 | 75.4% | 100.0% |

## One case where fine-tuning did not help

Feasibility of "Pule – a single-file local-first sticky notes app" (`card_190062ea`):

| Answer | Score | Evidence cited |
|---|---:|---|
| Gold | 5.0 | `profile#hours`, `card_190062ea#c0`. A small app that fits ~120 hours with a wide margin |
| Base | 5 | none (free-text feedback, not the schema) |
| Fine-tuned | 2.5 | `card_190062ea#c0` only |

The fine-tuned reason says the app "could be built in days using existing tools", which argues
for a high score, yet the model gave 2.5. It also left out the profile's hours, which the rubric
needs for feasibility. The fine-tuned model learned the output format and how to cite evidence.
On this row its number did not follow its own reasoning. The other four rows in
`no_help_examples.json` are off by 1 point.

## Reproduce

Serve both GGUF files with `services/model_server`, then:

```bash
python -m jobs.finetune.evaluate_models --base-url http://localhost:8011/v1 --base-model base --finetuned-url http://localhost:8010/v1 --finetuned-model scorer-lora@v2 --limit 65 --resume
```

`--resume` continues after an interruption. If a local model server stops answering, the run
stops instead of scoring the failure. `--reuse base,fine_tuned` re-runs only the hosted model.
