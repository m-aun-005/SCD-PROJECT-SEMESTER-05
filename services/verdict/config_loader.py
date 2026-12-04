from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class VerdictConfig:
    engine_version: str
    rubric_bundle_version: str
    profile_weights_version: str
    t_go: float
    t_no: float
    floor: float
    min_confidence: float
    min_mean_dimension_confidence: float
    sensitivity_weight_delta_pct: float
    sensitivity_score_delta: float
    min_sources: int
    min_platforms: int
    min_differentiation_for_duplicate: float
    risk_score_blocker_max: float
    score_penalty_per_objection: float
    max_score_penalty_per_dimension: float
    confidence_penalty_per_objection: float
    weights: dict[str, dict[str, float]]


DEFAULT_CONFIG_DICT: dict[str, Any] = {
    "engine_version": "m11@v1",
    "rubric_bundle_version": "r1",
    "profile_weights_version": "w1",
    "thresholds": {
        "T_go": 70.0,
        "T_no": 50.0,
        "floor": 1.5,
        "min_confidence": 0.5,
        # Extra abstain guard: mean of the scorers' own confidences (0.0 = off)
        "min_mean_dimension_confidence": 0.0,
        "sensitivity_weight_delta_pct": 0.20,
        "sensitivity_score_delta": 1.0,
    },
    "gates": {
        "min_sources": 3,
        "min_platforms": 2,
        "min_differentiation_for_duplicate": 3.0,
        # A risk score at or below this fails the Risk gate even without a named blocker
        # (rubric anchor 1 = serious exposure without mitigation). -1.0 = off.
        "risk_score_blocker_max": -1.0,
    },
    "challenge": {
        "score_penalty_per_objection": 0.5,
        "max_score_penalty_per_dimension": 1.0,
        "confidence_penalty_per_objection": 0.1,
    },
    "weights": {
        "startup": {
            "demand_pain": 25.0,
            "competition": 20.0,
            "differentiation": 20.0,
            "feasibility": 15.0,
            "risk": 15.0,
            "learning": 5.0,
        },
        "portfolio": {
            "demand_pain": 15.0,
            "competition": 15.0,
            "differentiation": 15.0,
            "feasibility": 25.0,
            "risk": 10.0,
            "learning": 20.0,
        },
        "course_project": {
            "demand_pain": 10.0,
            "competition": 10.0,
            "differentiation": 15.0,
            "feasibility": 35.0,
            "risk": 10.0,
            "learning": 20.0,
        },
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_verdict_config(
    path: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> VerdictConfig:
    """Load verdict rules and validate weight sums.

    Without an explicit ``path`` the rules come from ``VERDICT_CONFIG_PATH``: on Kubernetes that is
    the ``verdict-config`` ConfigMap mounted at /etc/verdict/verdict.yaml, locally
    ``config/verdict.yaml``. The file is read on every call, so a ConfigMap change takes effect
    without rebuilding the image.
    """
    from services.common.config import get_settings

    data = dict(DEFAULT_CONFIG_DICT)
    file_path = Path(path if path is not None else get_settings().verdict_config_path)
    if file_path.exists():
        loaded = yaml.safe_load(file_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = _deep_merge(data, loaded)
    if overrides:
        data = _deep_merge(data, overrides)

    weights: dict[str, dict[str, float]] = {
        goal: {dim: float(val) for dim, val in dim_map.items()}
        for goal, dim_map in data["weights"].items()
    }
    for goal, dim_map in weights.items():
        total = sum(dim_map.values())
        if abs(total - 100.0) > 1e-6:
            raise ValueError(f"Weights for goal '{goal}' must sum to 100, got {total}")

    thresholds = data["thresholds"]
    gates = data["gates"]
    challenge = data["challenge"]

    return VerdictConfig(
        engine_version=str(data["engine_version"]),
        rubric_bundle_version=str(data["rubric_bundle_version"]),
        profile_weights_version=str(data["profile_weights_version"]),
        t_go=float(thresholds["T_go"]),
        t_no=float(thresholds["T_no"]),
        floor=float(thresholds["floor"]),
        min_confidence=float(thresholds["min_confidence"]),
        min_mean_dimension_confidence=float(thresholds["min_mean_dimension_confidence"]),
        sensitivity_weight_delta_pct=float(thresholds["sensitivity_weight_delta_pct"]),
        sensitivity_score_delta=float(thresholds["sensitivity_score_delta"]),
        min_sources=int(gates["min_sources"]),
        min_platforms=int(gates["min_platforms"]),
        min_differentiation_for_duplicate=float(gates["min_differentiation_for_duplicate"]),
        risk_score_blocker_max=float(gates["risk_score_blocker_max"]),
        score_penalty_per_objection=float(challenge["score_penalty_per_objection"]),
        max_score_penalty_per_dimension=float(challenge["max_score_penalty_per_dimension"]),
        confidence_penalty_per_objection=float(challenge["confidence_penalty_per_objection"]),
        weights=weights,
    )
