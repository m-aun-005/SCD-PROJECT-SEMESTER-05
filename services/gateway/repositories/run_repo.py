from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.common.models import Approval, Run, TraceIndex, Verdict
from services.gateway.repositories.conversation_repo import ConversationRepository


class RunRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_run(
        self,
        *,
        user_id: str,
        idea_id: str | None,
        workflow_type: str,
        budget_usd: float,
        payload: dict[str, Any],
        status: str = "running",
    ) -> Run:
        run = Run(
            user_id=user_id,
            idea_id=idea_id,
            workflow_type=workflow_type,
            status=status,
            current_step="intake",
            budget_usd=budget_usd,
            cost_usd=0.0,
            payload=payload,
            events=[],
        )
        self.db.add(run)
        self.db.flush()

        trace_idx = TraceIndex(
            run_id=run.id,
            cost_usd=0.0,
            latency_ms=0,
            status="running",
            steps_count=0,
        )
        self.db.add(trace_idx)
        self.db.commit()
        self.db.refresh(run)
        return run

    def get_run_for_user(self, run_id: str, user_id: str) -> Run | None:
        stmt = select(Run).where(Run.id == run_id, Run.user_id == user_id)
        return self.db.scalar(stmt)

    def append_event(
        self,
        run: Run,
        *,
        agent: str,
        step: str,
        message: str,
        cost_delta: float = 0.0,
    ) -> None:
        events = list(run.events or [])
        events.append(
            {
                "step_id": len(events) + 1,
                "agent": agent,
                "step": step,
                "message": message,
                "cost_usd": round(run.cost_usd + cost_delta, 6),
                "ts": datetime.now(UTC).isoformat(),
            }
        )
        run.events = events
        run.current_step = step
        run.cost_usd = round(run.cost_usd + cost_delta, 6)
        if run.trace_index is not None:
            run.trace_index.cost_usd = run.cost_usd
            run.trace_index.steps_count = len(events)
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)

    def update_run_state(
        self,
        run: Run,
        *,
        status: str,
        current_step: str,
        pending_question: str | None = None,
        pending_approval_action: str | None = None,
        pending_approval_cost_usd: float | None = None,
        latency_ms: int = 0,
    ) -> Run:
        run.status = status
        run.current_step = current_step
        run.pending_question = pending_question
        run.pending_approval_action = pending_approval_action
        run.pending_approval_cost_usd = pending_approval_cost_usd
        if run.trace_index is not None:
            run.trace_index.status = status
            if latency_ms > 0:
                run.trace_index.latency_ms = latency_ms
        self.db.add(run)
        self.db.commit()
        ConversationRepository(self.db).record_run_state(run)
        self.db.refresh(run)
        return run

    def update_payload(self, run: Run, updates: dict[str, Any]) -> Run:
        """Merge keys into run.payload (JSON column: reassign so the change is persisted)."""
        payload = dict(run.payload or {})
        payload.update(updates)
        run.payload = payload
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def set_cost(self, run: Run, cost_usd: float) -> None:
        run.cost_usd = round(cost_usd, 6)
        if run.trace_index is not None:
            run.trace_index.cost_usd = run.cost_usd
        self.db.add(run)
        self.db.commit()

    def get_run(self, run_id: str) -> Run | None:
        return self.db.get(Run, run_id)

    def record_approval(
        self,
        *,
        run_id: str,
        action: str,
        estimated_cost_usd: float,
        decision: str,
    ) -> Approval:
        approval = Approval(
            run_id=run_id,
            action=action,
            estimated_cost_usd=estimated_cost_usd,
            decision=decision,
        )
        self.db.add(approval)
        self.db.commit()
        self.db.refresh(approval)
        return approval

    def get_metrics_snapshot(self) -> dict[str, Any]:
        runs_total = self.db.scalar(select(func.count(Run.id))) or 0
        verdicts_total = self.db.scalar(select(func.count(Verdict.id))) or 0
        total_cost = (
            self.db.scalar(select(func.coalesce(func.sum(TraceIndex.cost_usd), 0.0))) or 0.0
        )
        avg_latency = (
            self.db.scalar(select(func.coalesce(func.avg(TraceIndex.latency_ms), 0.0))) or 0.0
        )

        rows = self.db.execute(
            select(Verdict.verdict, func.count(Verdict.id)).group_by(Verdict.verdict)
        ).all()
        dist = {str(label): int(count) for label, count in rows}

        return {
            "runs_total": int(runs_total),
            "verdicts_total": int(verdicts_total),
            "total_cost_usd": round(float(total_cost), 6),
            "avg_latency_ms": round(float(avg_latency), 2),
            "verdict_distribution": dist,
        }
