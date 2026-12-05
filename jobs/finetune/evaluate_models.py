"""Evaluate Base vs Fine-Tuned vs Hosted models on hand-checked test examples (Guide §6.3)."""

import argparse
import json
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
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
    def __init__(
        self, client: LLMClient, name: str, *, local: bool = False, url: str = ""
    ) -> None:
        self.client = client
        self.name = name
        self.local = local  # self-hosted model: no per-call API cost
        self.url = url

    def server_down(self) -> bool:
        """True when a self-hosted model server does not answer at all.

        A failed call on a server that is down says nothing about the model, so the run stops
        instead of scoring it as invalid output.
        """
        if not self.url:
            return False
        try:
            httpx.get(f"{self.url.rstrip('/')}/models", timeout=10.0).raise_for_status()
        except httpx.HTTPError:
            return True
        return False

    def run(self, system_prompt: str, user_prompt: str) -> tuple[str, float, float]:
        t0 = time.perf_counter()
        resp = self.client.chat(
            system_prompt=system_prompt, user_prompt=user_prompt, json_mode=True
        )
        # Exclude time spent waiting out provider rate limits: it is not model latency
        ms = (time.perf_counter() - t0) * 1000 - resp.rate_limit_wait_ms
        return resp.content, max(ms, 0.0), 0.0 if self.local else resp.cost_usd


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


def _gold_and_pred(row: dict[str, Any], raw: str) -> tuple[float, float | None]:
    gold = float(json.loads(str(row["messages"][2]["content"]))["score"])
    parsed = extract_json_object(raw)
    try:
        pred = float(parsed["score"]) if parsed and "score" in parsed else None
    except (TypeError, ValueError):
        pred = None
    return gold, pred


def find_no_help_cases(
    rows: list[dict[str, Any]],
    base_outputs: list[str],
    tuned_outputs: list[str],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Examples where the fine-tuned model was worse than (or no better than a wrong) base."""
    cases: list[dict[str, Any]] = []
    for row, b_raw, t_raw in zip(rows, base_outputs, tuned_outputs, strict=True):
        gold, b_pred = _gold_and_pred(row, b_raw)
        _, t_pred = _gold_and_pred(row, t_raw)
        b_err = abs(b_pred - gold) if b_pred is not None else 5.0
        t_err = abs(t_pred - gold) if t_pred is not None else 5.0
        if t_err >= b_err and t_err > 0.5:
            cases.append(
                {
                    "system": row["messages"][0]["content"],
                    "user": str(row["messages"][1]["content"])[:1500],
                    "gold": row["messages"][2]["content"],
                    "base_output": b_raw[:800],
                    "finetuned_output": t_raw[:800],
                    "base_abs_error": round(b_err, 2),
                    "finetuned_abs_error": round(t_err, 2),
                }
            )
    cases.sort(key=lambda c: c["finetuned_abs_error"] - c["base_abs_error"], reverse=True)
    return cases[:limit]


def _local_client(url: str, model: str) -> LLMClient:
    """OpenAI-compatible local server (llama.cpp / llama-cpp-python), e.g. http://localhost:8010/v1"""
    return LLMClient(
        provider="local", model=model, api_key="local", base_url=url, max_retries=1,
        timeout_seconds=300,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate base vs fine-tuned vs hosted scorers on hand-checked test JSONL."
    )
    parser.add_argument("--test-file", default="jobs/finetune/data/test.jsonl")
    parser.add_argument("--out-dir", default="eval/finetune")
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--base-url", default="", help="OpenAI-compatible URL serving the base")
    parser.add_argument("--base-model", default="qwen2.5-1.5b-instruct-base")
    parser.add_argument("--finetuned-url", default="", help="URL serving the fine-tuned model")
    parser.add_argument("--finetuned-model", default="scorer-lora@v1")
    parser.add_argument("--skip-hosted", action="store_true")
    parser.add_argument(
        "--reuse",
        default="",
        help="comma list of backends (base,fine_tuned) to take from the previous run in --out-dir "
        "instead of re-running them (e.g. to redo only the hosted model)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="continue from partial_<backend>.json in --out-dir after an interrupted run",
    )
    args = parser.parse_args(argv)

    rows = load_checked_rows(Path(args.test_file))[: args.limit]
    if not rows:
        print("No evaluation rows found.")
        return 1

    backends: list[HostedBackend] = []
    if args.base_url:
        backends.append(
            HostedBackend(
                _local_client(args.base_url, args.base_model), "base", local=True,
                url=args.base_url,
            )
        )
    if args.finetuned_url:
        backends.append(
            HostedBackend(
                _local_client(args.finetuned_url, args.finetuned_model),
                "fine_tuned",
                local=True,
                url=args.finetuned_url,
            )
        )
    if not args.skip_hosted:
        backends.append(HostedBackend(LLMClient(), name="hosted_llm"))
    if not backends and not args.reuse:
        print("Nothing to evaluate: pass --base-url/--finetuned-url or drop --skip-hosted.")
        return 1

    results: list[ModelEvalMetrics] = []
    raw_by_backend: dict[str, list[str]] = {}
    out_dir = Path(args.out_dir)
    reuse = {b.strip() for b in args.reuse.split(",") if b.strip()}
    if reuse:
        prev_metrics = {
            m["model_name"]: m
            for m in json.loads((out_dir / "comparison.json").read_text(encoding="utf-8"))
        }
        prev_raw = json.loads((out_dir / "raw_outputs.json").read_text(encoding="utf-8"))
        for name in sorted(reuse, key=lambda n: ["base", "fine_tuned", "hosted_llm"].index(n)):
            if len(prev_raw.get(name, [])) != len(rows):
                print(f"Cannot reuse '{name}': previous run has a different number of rows.")
                return 1
            results.append(ModelEvalMetrics(**prev_metrics[name]))
            raw_by_backend[name] = prev_raw[name]
        backends = [b for b in backends if b.name not in reuse]

    out_dir.mkdir(parents=True, exist_ok=True)
    for backend in backends:
        # Saved after every row, so an interrupted run resumes where it stopped (--resume)
        partial_path = out_dir / f"partial_{backend.name}.json"
        done: dict[str, list[Any]] = {"outputs": [], "latencies": [], "costs": []}
        if args.resume and partial_path.exists():
            done = json.loads(partial_path.read_text(encoding="utf-8"))
            print(f"[{backend.name}] resuming after {len(done['outputs'])} of {len(rows)} rows")
        outputs: list[str] = list(done["outputs"])
        latencies: list[float] = list(done["latencies"])
        costs: list[float] = list(done["costs"])
        for idx, row in enumerate(rows):
            if idx < len(outputs):
                continue
            msgs = row["messages"]
            try:
                txt, ms, cost = backend.run(str(msgs[0]["content"]), str(msgs[1]["content"]))
            except Exception as exc:  # count as invalid output, keep evaluating
                if backend.server_down():
                    print(
                        f"[{backend.name}] model server at {backend.url} is not answering "
                        f"(row {idx + 1}: {exc}). Progress is saved: restart the server and "
                        "run again with --resume.",
                        flush=True,
                    )
                    return 2
                txt, ms, cost = f"ERROR: {exc}", 0.0, 0.0
            outputs.append(txt)
            latencies.append(ms)
            costs.append(cost)
            partial_path.write_text(
                json.dumps({"outputs": outputs, "latencies": latencies, "costs": costs}),
                encoding="utf-8",
            )
            print(f"[{backend.name}] {idx + 1}/{len(rows)}", flush=True)
        raw_by_backend[backend.name] = outputs
        results.append(
            compute_metrics_for_predictions(
                model_name=backend.name,
                rows=rows,
                raw_outputs=outputs,
                latencies_ms=latencies,
                costs_usd=costs,
            )
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "comparison.json").write_text(
        json.dumps([asdict(m) for m in results], indent=2), encoding="utf-8"
    )
    (out_dir / "raw_outputs.json").write_text(
        json.dumps(raw_by_backend, indent=2), encoding="utf-8"
    )
    report = format_comparison_markdown(results)
    if "base" in raw_by_backend and "fine_tuned" in raw_by_backend:
        no_help = find_no_help_cases(rows, raw_by_backend["base"], raw_by_backend["fine_tuned"])
        (out_dir / "no_help_examples.json").write_text(
            json.dumps(no_help, indent=2), encoding="utf-8"
        )
        report += (
            f"\n{len(no_help)} example(s) where fine-tuning did not help are in "
            "`no_help_examples.json` (pick one for the report).\n"
        )
    (out_dir / "comparison.md").write_text(report, encoding="utf-8")
    for backend in backends:
        (out_dir / f"partial_{backend.name}.json").unlink(missing_ok=True)
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
