# M10 Fine-Tuning Comparison Table

| Model | N | MAE | Within 1 pt | Valid JSON | Real Evidence IDs | Avg Latency (ms) | Cost / Score ($) |
|---|---:|---:|---:|---:|---:|---:|---:|
| base | 63 | 6.224 | 25.4% | 60.3% | 0.0% | 20916.4 | 0.000000 |
| fine_tuned | 63 | 1.698 | 39.7% | 100.0% | 100.0% | 18109.4 | 0.000000 |
| hosted_llm | 63 | 1.931 | 23.8% | 46.0% | 0.0% | 1275.1 | 0.000268 |

5 example(s) where fine-tuning did not help are in `no_help_examples.json` (pick one for the report).
