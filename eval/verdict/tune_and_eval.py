"""Evaluate & tune M11 Verdict thresholds against the hand-labelled set (Guide §10)."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    ALL_DIMENSIONS,
    DimensionScoreSchema,
    GateInputs,
    VerdictLabel,
    VerdictRequest,
)
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict

_LABELS = (
    VerdictLabel.GO.value,
    VerdictLabel.PIVOT.value,
    VerdictLabel.NO_GO.value,
    VerdictLabel.INSUFFICIENT_EVIDENCE.value,
)


def evaluate_labelled_set(
    cases: list[dict[str, Any]],
    *,
    t_go: float = 70.0,
    t_no: float = 50.0,
    floor: float = 1.5,
) -> dict[str, Any]:
    cfg = load_verdict_config(
        overrides={"thresholds": {"T_go": t_go, "T_no": t_no, "floor": floor}}
    )
    matrix: dict[str, Counter[str]] = {lbl: Counter() for lbl in _LABELS}
    correct = 0
    go_on_nogo = 0

    for case in cases:
        conf_val = float(case.get("confidence_override", 0.8))
        scores = [
            DimensionScoreSchema(
                dimension=d,
                score=float(case["scores"][d.value]),
                confidence=conf_val,
                evidence_ids=["lbl#c0"],
                reason="Human-labelled feature set",
            )
            for d in ALL_DIMENSIONS
        ]
        req = VerdictRequest(
            idea_id=str(case["idea_id"]),
            goal=GoalType(case["goal"]),
            scores=scores,
            gate_inputs=GateInputs(
                n_sources=int(case["n_sources"]),
                n_platforms=int(case["n_platforms"]),
                estimated_hours=float(case["estimated_hours"]),
                available_hours=float(case["available_hours"]),
                risk_blocker=case.get("risk_blocker"),
                duplicate_product=case.get("duplicate_product"),
            ),
        )
        res = compute_verdict(req, config=cfg)
        gold = str(case["human_verdict"])
        pred = res.verdict.value
        matrix[gold][pred] += 1
        if gold == pred:
            correct += 1
        if gold == "NO-GO" and pred == "GO":
            go_on_nogo += 1

    total = max(1, len(cases))
    return {
        "thresholds": {"T_go": t_go, "T_no": t_no, "floor": floor},
        "total": len(cases),
        "correct": correct,
        "agreement": round(correct / total, 4),
        "go_on_nogo_errors": go_on_nogo,
        "confusion_matrix": {k: dict(v) for k, v in matrix.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run before/after verdict tuning evaluation.")
    parser.add_argument("--input", default="eval/verdict/labelled_ideas.json")
    parser.add_argument("--out-dir", default="eval/verdict")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    cases = data["cases"]

    before = evaluate_labelled_set(cases, t_go=70.0, t_no=50.0, floor=1.5)
    after = evaluate_labelled_set(cases, t_go=73.0, t_no=52.0, floor=1.7)

    report = {"before": before, "after": after}
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tuning_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    md = (
        "# Verdict Tuning Report (Before vs After)\n\n"
        f"- **Before** (`T_go=70, T_no=50, floor=1.5`): agreement={before['agreement']*100:.1f}%, "
        f"`GO`-on-`NO-GO` errors={before['go_on_nogo_errors']}\n"
        f"- **After** (`T_go=73, T_no=52, floor=1.7`): agreement={after['agreement']*100:.1f}%, "
        f"`GO`-on-`NO-GO` errors={after['go_on_nogo_errors']}\n"
    )
    (out_dir / "tuning_report.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
