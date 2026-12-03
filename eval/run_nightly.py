"""Nightly evaluation (Jenkins TimerTrigger -> k8s eval Job): retrieval quality, verdict agreement
on the labelled set (with the live ConfigMap thresholds), and agent behaviour. Compares every
number with eval/baseline.json and exits non-zero on any regression, which fails the Job and the
Jenkins stage.

    python -m eval.run_nightly --out-dir eval/results
"""

import argparse
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.common.config import get_settings
from services.common.database import Base, create_db_engine
from services.verdict.config_loader import load_verdict_config
from sqlalchemy.orm import sessionmaker

from eval.behaviour.run_behaviour_eval import run_all as run_behaviour
from eval.retrieval.evaluate import seed_and_evaluate
from eval.verdict.tune_and_eval import evaluate_labelled_set


def run_retrieval() -> dict[str, float]:
    with tempfile.TemporaryDirectory() as tmp:
        engine = create_db_engine(f"sqlite:///{Path(tmp) / 'retrieval.db'}")
        import services.common.models  # noqa: F401

        Base.metadata.create_all(bind=engine)
        with sessionmaker(bind=engine)() as db:
            metrics = seed_and_evaluate(db)
        engine.dispose()
    return metrics


def run_verdict(labelled_path: str) -> dict[str, Any]:
    cfg = load_verdict_config(get_settings().verdict_config_path)
    cases = json.loads(Path(labelled_path).read_text(encoding="utf-8"))["cases"]
    return evaluate_labelled_set(cases, t_go=cfg.t_go, t_no=cfg.t_no, floor=cfg.floor)


def compare(report: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    r, v, b = report["retrieval"], report["verdict"], report["behaviour"]
    if r["recall_at_5"] < baseline["retrieval"]["recall_at_5_min"]:
        problems.append(f"retrieval recall@5 {r['recall_at_5']} below baseline")
    if r["mrr"] < baseline["retrieval"]["mrr_min"]:
        problems.append(f"retrieval MRR {r['mrr']} below baseline")
    if v["agreement"] < baseline["verdict"]["agreement_min"]:
        problems.append(f"verdict agreement {v['agreement']} below baseline")
    if v["go_on_nogo_errors"] > baseline["verdict"]["go_on_nogo_errors_max"]:
        problems.append(f"{v['go_on_nogo_errors']} GO-on-NO-GO error(s) (worst error type)")
    if b["pass_rate"] < baseline["behaviour"]["pass_rate_min"]:
        failed = [s["name"] for s in b["scenarios"] if not s["passed"]]
        problems.append(f"behaviour scenarios failed: {failed}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Nightly evaluation vs stored baseline.")
    parser.add_argument("--baseline", default="eval/baseline.json")
    parser.add_argument("--labelled", default="eval/verdict/labelled_ideas.json")
    parser.add_argument("--out-dir", default="eval/results")
    args = parser.parse_args(argv)

    report: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "retrieval": run_retrieval(),
        "verdict": run_verdict(args.labelled),
        "behaviour": run_behaviour(),
    }
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    problems = compare(report, baseline)
    report["regressions"] = problems
    report["status"] = "fail" if problems else "pass"

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    text = json.dumps(report, indent=2)
    (out_dir / f"nightly-{stamp}.json").write_text(text, encoding="utf-8")
    (out_dir / "nightly-latest.json").write_text(text, encoding="utf-8")

    print(
        f"retrieval recall@5={report['retrieval']['recall_at_5']} mrr={report['retrieval']['mrr']}"
    )
    print(
        f"verdict agreement={report['verdict']['agreement']} "
        f"GO-on-NO-GO={report['verdict']['go_on_nogo_errors']}"
    )
    print(f"behaviour {report['behaviour']['passed']}/{report['behaviour']['total']}")
    if problems:
        print("REGRESSIONS:\n- " + "\n- ".join(problems))
        return 1
    print("Nightly evaluation passed (no regression vs baseline).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
