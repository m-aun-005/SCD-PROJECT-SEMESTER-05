"""M1/M2: the saved chat for one idea (the user's messages and the agents' replies)."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.common.models import Conversation, Run, Verdict
from services.common.schemas.idea_run import ACTION_SCOUT_ON_DEMAND


class ConversationRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_for_idea(self, idea_id: str) -> Conversation | None:
        return self.db.scalar(select(Conversation).where(Conversation.idea_id == idea_id))

    def add_turn(
        self, idea_id: str, *, role: str, kind: str, text: str, run_id: str | None = None
    ) -> None:
        """Append one message. ``run_id`` becomes the run the chat is currently following."""
        conversation = self.get_for_idea(idea_id)
        if conversation is None:
            conversation = Conversation(idea_id=idea_id, turns=[])
            self.db.add(conversation)
        turns = list(conversation.turns or [])
        turns.append(
            {
                "id": len(turns) + 1,
                "role": role,
                "kind": kind,
                "text": text,
                "run_id": run_id,
                "ts": datetime.now(UTC).isoformat(),
            }
        )
        conversation.turns = turns  # JSON column: reassign so the change is persisted
        if run_id:
            conversation.run_id = run_id
        self.db.commit()

    def record_run_state(self, run: Run) -> None:
        """The agents' side of the chat: written whenever a validation run stops."""
        if not run.idea_id or run.workflow_type != "validate":
            return
        message = self._agent_message(run)
        if message is not None:
            kind, text = message
            self.add_turn(run.idea_id, role="agent", kind=kind, text=text, run_id=run.id)

    def _agent_message(self, run: Run) -> tuple[str, str] | None:
        if run.status == "awaiting_answer":
            return "question", run.pending_question or "I need one more detail."
        if run.status == "awaiting_approval":
            cost = run.pending_approval_cost_usd or 0.0
            if run.pending_approval_action == ACTION_SCOUT_ON_DEMAND:
                return "approval_request", (
                    "The knowledge base has few cards about this idea. "
                    "May I search Hacker News and GitHub live?"
                )
            action = (run.pending_approval_action or "deep search").replace("_", " ")
            return "approval_request", f"May I run '{action}' (about ${cost:.4f})?"
        if run.status == "failed":
            return "error", str((run.payload or {}).get("error") or "The run failed.")
        if run.status == "stopped":
            return "stopped", "I stopped here because approval was declined."
        if run.status == "completed":
            verdict = self.db.scalar(
                select(Verdict)
                .where(Verdict.run_id == run.id)
                .order_by(Verdict.created_at.desc())
            )
            if verdict is None:
                return None
            label = verdict.verdict.replace("_", " ")
            score = (
                ""
                if verdict.verdict == "INSUFFICIENT_EVIDENCE"
                else f" ({verdict.score:.1f}/100)"
            )
            return "verdict", f"Verdict: {label}{score}. {verdict.summary_reason}".strip()
        return None
