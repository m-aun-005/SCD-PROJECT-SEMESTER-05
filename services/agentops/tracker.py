import json
import re
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.common.models import Approval, Card, Niche, TraceIndex, Verdict
from services.common.schemas.idea_run import TraceRecordSchema


def append_trace_record(record: TraceRecordSchema, traces_dir: str = "traces") -> None:
    out_dir = Path(traces_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{record.run_id}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record.model_dump(mode="json"), default=str) + "\n")


def read_trace_records(run_id: str, traces_dir: str = "traces") -> list[TraceRecordSchema]:
    path = Path(traces_dir) / f"{run_id}.jsonl"
    if not path.exists():
        return []
    records: list[TraceRecordSchema] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(TraceRecordSchema(**json.loads(line)))
    return records


def compute_drift_report(
    db: Session,
    *,
    baseline_distribution: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute data freshness, niche coverage, and verdict distribution shift."""
    total_cards = int(db.scalar(select(func.count(Card.id))) or 0)
    newest_pub: date | None = db.scalar(select(func.max(Card.published_at)))
    total_niches = int(db.scalar(select(func.count(Niche.id))) or 0)
    covered_niches = int(
        db.scalar(select(func.count(Niche.id)).where(Niche.size > 0)) or 0
    )

    freshness_days: int | None = None
    if newest_pub is not None:
        freshness_days = max(0, (datetime.now(UTC).date() - newest_pub).days)

    rows = db.execute(
        select(Verdict.verdict, func.count(Verdict.id)).group_by(Verdict.verdict)
    ).all()
    verdict_counts = {str(v): int(c) for v, c in rows}
    total_verdicts = sum(verdict_counts.values())

    current_dist: dict[str, float] = (
        {k: round(v / total_verdicts, 4) for k, v in verdict_counts.items()}
        if total_verdicts > 0
        else {}
    )

    baseline = baseline_distribution or {
        "GO": 0.30,
        "PIVOT": 0.40,
        "NO-GO": 0.20,
        "INSUFFICIENT_EVIDENCE": 0.10,
    }
    shift: dict[str, float] = {}
    all_labels = set(baseline) | set(current_dist)
    for label in sorted(all_labels):
        shift[label] = round(current_dist.get(label, 0.0) - baseline.get(label, 0.0), 4)

    max_abs_shift = max((abs(v) for v in shift.values()), default=0.0)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "total_cards": total_cards,
        "newest_card_published_at": newest_pub.isoformat() if newest_pub else None,
        "freshness_age_days": freshness_days,
        "total_niches": total_niches,
        "covered_niches": covered_niches,
        "verdict_counts": verdict_counts,
        "current_distribution": current_dist,
        "baseline_distribution": baseline,
        "distribution_shift": shift,
        "drift_alert": max_abs_shift > 0.25 and total_verdicts >= 5,
    }


_BLOCKED_RE = re.compile(r"blocked_injections=(\d+)")


def compute_dashboard_summary(db: Session, traces_dir: str = "traces") -> dict[str, Any]:
    """Aggregate cost per verdict, latency per agent, cache hits, fallbacks, and approvals."""
    verdicts_total = int(db.scalar(select(func.count(Verdict.id))) or 0)
    total_cost = float(db.scalar(select(func.coalesce(func.sum(TraceIndex.cost_usd), 0.0))) or 0.0)
    approvals_total = int(db.scalar(select(func.count(Approval.id))) or 0)

    agent_latencies: dict[str, list[int]] = {}
    cache_hits = 0
    total_steps = 0
    errors_count = 0
    fallbacks = 0
    blocked_injections = 0

    trace_path = Path(traces_dir)
    if trace_path.exists():
        for file in trace_path.glob("*.jsonl"):
            for line in file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                total_steps += 1
                agent = str(rec.get("agent", "unknown"))
                agent_latencies.setdefault(agent, []).append(int(rec.get("latency_ms", 0)))
                if rec.get("cache_hit"):
                    cache_hits += 1
                if rec.get("error"):
                    errors_count += 1
                output = str(rec.get("output", ""))
                if "fallback_used=True" in output:
                    fallbacks += 1
                match = _BLOCKED_RE.search(output)
                if match:
                    blocked_injections += int(match.group(1))

    avg_latency_by_agent = {
        ag: round(sum(vals) / max(1, len(vals)), 2)
        for ag, vals in sorted(agent_latencies.items())
    }
    verdict_rows = db.execute(select(Verdict.verdict)).scalars().all()
    verdict_dist = dict(Counter(str(v) for v in verdict_rows))

    return {
        "verdicts_total": verdicts_total,
        "total_cost_usd": round(total_cost, 6),
        "cost_per_verdict_usd": round(total_cost / max(1, verdicts_total), 6),
        "approvals_total": approvals_total,
        "total_trace_steps": total_steps,
        "cache_hit_rate": round(cache_hits / max(1, total_steps), 4),
        "trace_errors_count": errors_count,
        "fallbacks_total": fallbacks,
        "blocked_injections_total": blocked_injections,
        "avg_latency_ms_by_agent": avg_latency_by_agent,
        "verdict_distribution": verdict_dist,
    }
