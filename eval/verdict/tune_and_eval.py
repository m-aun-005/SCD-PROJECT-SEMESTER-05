"""Evaluate and tune M11 verdict thresholds against the hand-labelled set (Guide §10).

1. Only cases with a ``human_verdict`` are used; unlabelled cases are reported and skipped.
2. Inter-rater agreement between member_1_verdict and member_2_verdict (raw % and Cohen's kappa).
3. "Before" = the spec's starting rules (Project.pdf 5.3-5.4: T_go 70, T_no 50, floor 1.5, no
   added rules). A middle step shows the rules added in ADR-0005 at the spec thresholds, so the
   effect of the rules and of the thresholds can be read separately.
4. "After" = the rules file as deployed (config/verdict.yaml, the ConfigMap source).
5. Search T_go, T_no and floor on the ``tune`` split. A GO on a case humans marked NO-GO is the
   worst error, so it is penalised extra; ties prefer values closest to the current ones so the
   result does not overfit (Guide §10 step 4). Reported as a recommendation.
6. Every stage is reported on the tune split and, separately, on the ``holdout`` split that was
   not used for the search. Confusion matrices for each.

    python -m eval.verdict.tune_and_eval

The script never edits config/verdict.yaml; copy the recommended values yourself if you accept
them, then run scripts/sync_verdict_configmap.py.
"""

import argparse
import dataclasses
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    ALL_DIMENSIONS,
    FIRST_FIVE_DIMENSIONS,
    DimensionScoreSchema,
    GateInputs,
    VerdictLabel,
    VerdictRequest,
)
from services.verdict.config_loader import VerdictConfig, load_verdict_config
from services.verdict.engine import (
    _apply_challenges,
    _classify_score,
    _evaluate_gates,
    _is_abstained,
    _overall_confidence,
    _weighted_score,
    compute_verdict,
)

LABELS = (
    VerdictLabel.GO.value,
    VerdictLabel.PIVOT.value,
    VerdictLabel.NO_GO.value,
    VerdictLabel.INSUFFICIENT_EVIDENCE.value,
)
GO_ON_NOGO_PENALTY = 2.0  # one GO-on-NO-GO costs as much as two other mistakes

T_GO_GRID = [float(x) for x in range(62, 81)]
T_NO_GRID = [float(x) for x in range(42, 61)]
FLOOR_GRID = [1.0, 1.25, 1.5, 1.75, 2.0, 2.25]


def is_labelled(case: dict[str, Any]) -> bool:
    return str(case.get("human_verdict") or "").strip() in LABELS


def build_request(case: dict[str, Any]) -> VerdictRequest:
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
    return VerdictRequest(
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


def spec_config() -> VerdictConfig:
    """The spec's starting rules: built-in defaults, ignoring the rules file."""
    return load_verdict_config(path="__spec_defaults_no_file__.yaml")


def _config(t_go: float | None, t_no: float | None, floor: float | None) -> VerdictConfig:
    cfg = load_verdict_config()
    return dataclasses.replace(
        cfg,
        t_go=cfg.t_go if t_go is None else t_go,
        t_no=cfg.t_no if t_no is None else t_no,
        floor=cfg.floor if floor is None else floor,
    )


@dataclasses.dataclass
class _Prepared:
    """Everything about a case that does not depend on T_go, T_no or floor."""

    case: dict[str, Any]
    fixed_verdict: str | None  # failed gate or low confidence
    weighted: float
    score_map: dict[Any, DimensionScoreSchema]
    weights: dict[str, float]


def _prepare(case: dict[str, Any], cfg: VerdictConfig) -> _Prepared:
    """Mirror compute_verdict's order: gates, then confidence, then the threshold classification."""
    req = build_request(case)
    weights = cfg.weights[req.goal.value]
    adjusted = _apply_challenges(req.scores, req.challenge_objections, cfg)
    score_map = {s.dimension: s for s in adjusted}
    _, gate_verdict, _ = _evaluate_gates(req.gate_inputs, score_map, cfg)
    fixed: str | None = gate_verdict.value if gate_verdict is not None else None
    confidence = _overall_confidence(adjusted, req.gate_inputs.n_sources)
    mean_dim_conf = round(sum(s.confidence for s in adjusted) / len(adjusted), 4)
    low_confidence = (
        confidence < cfg.min_confidence
        or mean_dim_conf < cfg.min_mean_dimension_confidence
        or any(_is_abstained(score_map[d], cfg) for d in FIRST_FIVE_DIMENSIONS)
    )
    if fixed is None and low_confidence:
        fixed = VerdictLabel.INSUFFICIENT_EVIDENCE.value
    return _Prepared(case, fixed, _weighted_score(score_map, weights), score_map, weights)


def _predict(p: _Prepared, cfg: VerdictConfig) -> str:
    if p.fixed_verdict is not None:
        return p.fixed_verdict
    return _classify_score(p.weighted, p.score_map, p.weights, cfg)[0].value


def _score(prepared: list[_Prepared], cfg: VerdictConfig) -> dict[str, Any]:
    matrix: dict[str, Counter[str]] = {lbl: Counter() for lbl in LABELS}
    correct = 0
    go_on_nogo = 0
    for p in prepared:
        gold = str(p.case["human_verdict"])
        pred = _predict(p, cfg)
        matrix[gold][pred] += 1
        correct += gold == pred
        go_on_nogo += gold == VerdictLabel.NO_GO.value and pred == VerdictLabel.GO.value
    total = max(1, len(prepared))
    return {
        "thresholds": {"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor},
        "total": len(prepared),
        "correct": correct,
        "agreement": round(correct / total, 4),
        "go_on_nogo_errors": go_on_nogo,
        "confusion_matrix": {k: dict(v) for k, v in matrix.items()},
    }


def evaluate_labelled_set(
    cases: list[dict[str, Any]],
    *,
    t_go: float | None = None,
    t_no: float | None = None,
    floor: float | None = None,
) -> dict[str, Any]:
    """Agreement and confusion matrix on the labelled cases (unlabelled ones are skipped).

    Thresholds default to the current rules file.
    """
    cfg = _config(t_go, t_no, floor)
    labelled = [c for c in cases if is_labelled(c)]
    return _score([_prepare(c, cfg) for c in labelled], cfg)


def evaluate_with(cases: list[dict[str, Any]], cfg: VerdictConfig) -> dict[str, Any]:
    labelled = [c for c in cases if is_labelled(c)]
    return _score([_prepare(c, cfg) for c in labelled], cfg)


def engine_verdicts(cases: list[dict[str, Any]], cfg: VerdictConfig) -> list[str]:
    """Slow path through the real engine; used to prove the fast search path is identical."""
    return [compute_verdict(build_request(c), config=cfg).verdict.value for c in cases]


def fast_verdicts(cases: list[dict[str, Any]], cfg: VerdictConfig) -> list[str]:
    return [_predict(_prepare(c, cfg), cfg) for c in cases]


def inter_rater(cases: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [
        (str(c["member_1_verdict"]), str(c["member_2_verdict"]))
        for c in cases
        if str(c.get("member_1_verdict") or "") in LABELS
        and str(c.get("member_2_verdict") or "") in LABELS
    ]
    if not pairs:
        return {"pairs": 0, "raw_agreement": None, "cohen_kappa": None, "disagreements": []}
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    c1 = Counter(a for a, _ in pairs)
    c2 = Counter(b for _, b in pairs)
    expected = sum((c1[lbl] / n) * (c2[lbl] / n) for lbl in LABELS)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 1.0
    disagreements = [
        {
            "idea_id": c["idea_id"],
            "member_1": c["member_1_verdict"],
            "member_2": c["member_2_verdict"],
        }
        for c in cases
        if str(c.get("member_1_verdict") or "") in LABELS
        and str(c.get("member_2_verdict") or "") in LABELS
        and c["member_1_verdict"] != c["member_2_verdict"]
    ]
    return {
        "pairs": n,
        "raw_agreement": round(observed, 4),
        "cohen_kappa": round(kappa, 4),
        "disagreements": disagreements,
    }


def search_thresholds(tune_cases: list[dict[str, Any]], base: VerdictConfig) -> VerdictConfig:
    prepared = [_prepare(c, base) for c in tune_cases]
    best: tuple[float, float, VerdictConfig] | None = None
    for t_go in T_GO_GRID:
        for t_no in T_NO_GRID:
            if t_no >= t_go - 5:
                continue
            for floor in FLOOR_GRID:
                cfg = dataclasses.replace(base, t_go=t_go, t_no=t_no, floor=floor)
                res = _score(prepared, cfg)
                mistakes = res["total"] - res["correct"]
                errors = mistakes + GO_ON_NOGO_PENALTY * res["go_on_nogo_errors"]
                # Prefer the smallest move away from the current values (anti-overfitting)
                distance = (
                    abs(t_go - base.t_go) + abs(t_no - base.t_no) + 10 * abs(floor - base.floor)
                )
                key = (errors, distance)
                if best is None or key < (best[0], best[1]):
                    best = (errors, distance, cfg)
    assert best is not None
    return best[2]


def _matrix_md(title: str, res: dict[str, Any]) -> str:
    head = "| Human \\ System | " + " | ".join(LABELS) + " |"
    lines = [f"**{title}** — agreement {res['agreement'] * 100:.1f}% "
             f"({res['correct']}/{res['total']}), GO-on-NO-GO errors: {res['go_on_nogo_errors']}",
             "", head, "|---|" + "---:|" * len(LABELS)]
    for gold in LABELS:
        row = res["confusion_matrix"].get(gold, {})
        lines.append(f"| {gold} | " + " | ".join(str(row.get(p, 0)) for p in LABELS) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate and tune verdict thresholds.")
    parser.add_argument("--input", default="eval/verdict/labelled_ideas.json")
    parser.add_argument("--out-dir", default="eval/verdict")
    args = parser.parse_args(argv)

    cases = json.loads(Path(args.input).read_text(encoding="utf-8"))["cases"]
    labelled = [c for c in cases if is_labelled(c)]
    unlabelled = [c["idea_id"] for c in cases if not is_labelled(c)]
    tune = [c for c in labelled if c.get("split", "tune") == "tune"]
    holdout = [c for c in labelled if c.get("split") == "holdout"]
    if not tune:
        print(f"No labelled tune cases yet ({len(unlabelled)} unlabelled). Nothing to tune.")
        return 1

    spec = spec_config()
    current = _config(None, None, None)
    rules_only = dataclasses.replace(current, t_go=spec.t_go, t_no=spec.t_no, floor=spec.floor)
    tuned = search_thresholds(tune, current)
    stages = {"before": spec, "rules_at_spec_thresholds": rules_only, "after": current}

    def _rules(cfg: VerdictConfig) -> dict[str, Any]:
        return {
            "T_go": cfg.t_go,
            "T_no": cfg.t_no,
            "floor": cfg.floor,
            "risk_score_blocker_max": cfg.risk_score_blocker_max,
            "min_mean_dimension_confidence": cfg.min_mean_dimension_confidence,
        }

    report: dict[str, Any] = {
        "labelled": len(labelled),
        "unlabelled": unlabelled,
        "inter_rater": inter_rater(cases),
        **{
            name: {
                "rules": _rules(cfg),
                "tune": evaluate_with(tune, cfg),
                "holdout": evaluate_with(holdout, cfg),
            }
            for name, cfg in stages.items()
        },
        "recommended": {"T_go": tuned.t_go, "T_no": tuned.t_no, "floor": tuned.floor},
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tuning_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    def _desc(cfg: VerdictConfig) -> str:
        added = (
            "risk-score blocker and mean-confidence abstain on"
            if cfg.risk_score_blocker_max >= 0 or cfg.min_mean_dimension_confidence > 0
            else "no added rules"
        )
        return f"T_go={cfg.t_go:g}, T_no={cfg.t_no:g}, floor={cfg.floor:g}; {added}"

    ir = report["inter_rater"]
    same = (tuned.t_go, tuned.t_no, tuned.floor) == (current.t_go, current.t_no, current.floor)
    md = [
        "# Verdict Tuning Report (Guide §10)",
        "",
        f"- Labelled cases: {len(labelled)} ({len(tune)} tune, {len(holdout)} holdout); "
        f"unlabelled (skipped): {len(unlabelled)}",
        f"- Inter-rater agreement: {ir['raw_agreement']} raw, Cohen's kappa {ir['cohen_kappa']} "
        f"over {ir['pairs']} independently labelled case(s)",
        f"- Before (spec starting rules): {_desc(spec)}",
        f"- Added rules only (ADR-0005): {_desc(rules_only)}",
        f"- After (config/verdict.yaml): {_desc(current)}",
        f"- Threshold search on the tune split recommends T_go={tuned.t_go:g}, "
        f"T_no={tuned.t_no:g}, floor={tuned.floor:g}"
        + (" (same as the rules file)" if same else " (differs from the rules file)"),
        "",
        "Rules ADR-0005 added were chosen after looking at holdout errors, so the holdout is no "
        "longer fully independent for them; the thresholds were searched on the tune split only.",
        "",
        "## Before (spec starting rules)",
        "",
        _matrix_md("Tune split", report["before"]["tune"]),
        _matrix_md("Holdout split", report["before"]["holdout"]),
        "## Added rules at the spec thresholds",
        "",
        _matrix_md("Tune split", report["rules_at_spec_thresholds"]["tune"]),
        _matrix_md("Holdout split", report["rules_at_spec_thresholds"]["holdout"]),
        "## After (config/verdict.yaml)",
        "",
        _matrix_md("Tune split", report["after"]["tune"]),
        _matrix_md("Holdout split (not used for the threshold search)", report["after"]["holdout"]),
    ]
    (out_dir / "tuning_report.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
