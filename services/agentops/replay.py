"""Replay a stored run from traces/<run_id>.jsonl without making LLM or network calls."""

import argparse
import json
import sys

from services.agentops.tracker import read_trace_records


def replay_run(run_id: str, traces_dir: str = "traces") -> dict[str, object]:
    records = read_trace_records(run_id, traces_dir=traces_dir)
    if not records:
        return {"run_id": run_id, "found": False, "steps": 0}

    total_cost = round(sum(r.cost_usd for r in records), 6)
    total_tokens = sum(r.tokens_in + r.tokens_out for r in records)
    agents = [r.agent for r in records]
    errors = [r.error for r in records if r.error]
    return {
        "run_id": run_id,
        "found": True,
        "steps": len(records),
        "agents": agents,
        "total_cost_usd": total_cost,
        "total_tokens": total_tokens,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay stored M13 run trace offline.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--traces-dir", default="traces")
    args = parser.parse_args(argv)

    summary = replay_run(args.run_id, traces_dir=args.traces_dir)
    print(json.dumps(summary, indent=2))
    return 0 if summary["found"] else 1


if __name__ == "__main__":
    sys.exit(main())
