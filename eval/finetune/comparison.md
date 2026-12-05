# M10 Fine-Tuning Comparison Table

| Model | N | MAE | Within 1 pt | Valid JSON | Real Evidence IDs | Avg Latency (ms) | Cost / Score ($) |
|---|---:|---:|---:|---:|---:|---:|---:|
| base | 65 | 3.750 | 27.7% | 67.7% | 0.0% | 22490.5 | 0.000000 |
| fine_tuned | 65 | 0.885 | 75.4% | 100.0% | 100.0% | 15874.7 | 0.000000 |
| hosted_llm | 65 | 1.871 | 20.0% | 47.7% | 0.0% | 1274.9 | 0.000264 |

5 example(s) where fine-tuning did not help are in `no_help_examples.json` (pick one for the report).
