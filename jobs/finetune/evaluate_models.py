"""Evaluate Base vs Fine-Tuned vs Hosted models on hand-checked test examples (Guide §6.3)."""

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from services.common.llm.client import LLMClient, extract_json_object

_EVIDENCE_ID_RE = re.compile(r"\[(card_[a-z0-9]+#c\d+|profile#[a-z]+)\]")


class ScoringBackend(Protocol):
    name: str
    cost_per_call_usd: float

    def predict(self, system_prompt: str, user_prompt: str) -> str: ...


@dataclass
class ModelEvalMetrics:
    model_name: str
    examples: int
    mae: float
    within_1_point_rate: float
    valid_json_rate: float
    real_evidence_id_rate: float
    avg_latency_ms: float
    cost_per_score_usd: float


def compute_metrics_for_predictions(
    *,
    model_name: str,
    rows: list[dict[str, Any]],
    raw_outputs: list[str],
    latencies_ms: list[float],
    costs_usd: list[float],
) -> ModelEvalMetrics:
    abs_errors: list[float] = []
    within_1 = 0
    valid_json = 0
    real_evidence_ok = 0

    for row, raw in zip(rows, raw_outputs, strict=True):
        msgs = row["messages"]
        prompt_text = str(msgs[1]["content"])
        prompt_ids = set(_EVIDENCE_ID_RE.findall(prompt_text)) | {"profile#hours", "profile#goal"}

        gold = json.loads(str(msgs[2]["content"]))
        gold_score = float(gold["score"])

        parsed = extract_json_object(raw)
        if parsed is None or "score" not in parsed:
            continue
        try:
            pred_score = float(parsed["score"])
        except (TypeError, ValueError):
            continue

        valid_json += 1
        err = abs(pred_score - gold_score)
        abs_errors.append(err)
        if err <= 1.0:
            within_1 += 1

        ev_ids = [str(x) for x in parsed.get("evidence_ids", [])]
        if ev_ids and all(eid in prompt_ids for eid in ev_ids):
            real_evidence_ok += 1

    total = max(1, len(rows))
    valid_n = max(1, len(abs_errors))
    return ModelEvalMetrics(
        model_name=model_name,
        examples=len(rows),
        mae=round(sum(abs_errors) / valid_n, 4) if abs_errors else 5.0,
        within_1_point_rate=round(within_1 / total, 4),
        valid_json_rate=round(valid_json / total, 4),
        real_evidence_id_rate=round(real_evidence_ok / total, 4),
        avg_latency_ms=round(sum(latencies_ms) / total, 2),
        cost_per_score_usd=round(sum(costs_usd) / total, 6),
    )


class HostedBackend:
    def __init__(self, client: LLMClient, name: str) -> None:
        self.client = client
        self.name = name

    def run(self, system_prompt: str, user_prompt: str) -> tuple[str, float, float]:
        t0 = time.perf_counter()
        resp = self.client.chat(
            system_prompt=system_prompt, user_prompt=user_prompt, json_mode=True
        )
        ms = (time.perf_counter() - t0) * 1000
        return resp.content, ms, resp.cost_usd


def format_comparison_markdown(results: list[ModelEvalMetrics]) -> str:
    header = (
        "| Model | N | MAE | Within 1 pt | Valid JSON | Real Evidence IDs "
        "| Avg Latency (ms) | Cost / Score ($) |"
    )
    lines = [
        "# M10 Fine-Tuning Comparison Table",
        "",
        header,
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r.model_name} | {r.examples} | {r.mae:.3f} | "
            f"{r.within_1_point_rate * 100:.1f}% | {r.valid_json_rate * 100:.1f}% | "
            f"{r.real_evidence_id_rate * 100:.1f}% | {r.avg_latency_ms:.1f} | "
            f"{r.cost_per_score_usd:.6f} |"
        )
    return "\n".join(lines) + "\n"


def load_checked_rows(test_file: Path, *, require_checked: bool = True) -> list[dict[str, Any]]:
    rows = [
        json.loads(line)
        for line in test_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if require_checked:
        checked = [r for r in rows if r.get("checked") is True]
        if checked:
            return checked
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate hosted/local scorer on test JSONL.")
    parser.add_argument("--test-file", default="jobs/finetune/data/test.jsonl")
    parser.add_argument("--out-dir", default="eval/finetune")
    parser.add_argument("--limit", type=int, default=60)
    args = parser.parse_args(argv)

    rows = load_checked_rows(Path(args.test_file))[: args.limit]
    if not rows:
        print("No evaluation rows found.")
        return 1

    hosted = HostedBackend(LLMClient(), name="hosted_llm")
    outputs: list[str] = []
    latencies: list[float] = []
    costs: list[float] = []
    for row in rows:
        msgs = row["messages"]
        txt, ms, cost = hosted.run(str(msgs[0]["content"]), str(msgs[1]["content"]))
        outputs.append(txt)
        latencies.append(ms)
        costs.append(cost)

    metrics = compute_metrics_for_predictions(
        model_name=hosted.name,
        rows=rows,
        raw_outputs=outputs,
        latencies_ms=latencies,
        costs_usd=costs,
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.json").write_text(
        json.dumps([asdict(metrics)], indent=2), encoding="utf-8"
    )
    (out_dir / "comparison.md").write_text(
        format_comparison_markdown([metrics]), encoding="utf-8"
    )
    print(format_comparison_markdown([metrics]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
