from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from services.common.models import DimensionScore, Idea, IdeaVersion, Verdict
from services.common.schemas.verdict import VerdictResponse


class IdeaRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_idea_with_version(
        self,
        *,
        user_id: str,
        title: str,
        source: str,
        text: str,
        structured_data: dict[str, Any],
    ) -> tuple[Idea, IdeaVersion]:
        idea = Idea(user_id=user_id, title=title, source=source)
        self.db.add(idea)
        self.db.flush()

        version = IdeaVersion(
            idea_id=idea.id,
            version=1,
            text=text,
            structured_data=structured_data,
        )
        self.db.add(version)
        self.db.commit()
        self.db.refresh(idea)
        self.db.refresh(version)
        return idea, version

    def create_next_version(
        self,
        *,
        idea: Idea,
        text: str,
        structured_data: dict[str, Any],
    ) -> IdeaVersion:
        latest = self.get_latest_version(idea.id)
        next_num = (latest.version + 1) if latest else 1
        version = IdeaVersion(
            idea_id=idea.id,
            version=next_num,
            text=text,
            structured_data=structured_data,
        )
        self.db.add(version)
        self.db.commit()
        self.db.refresh(version)
        return version

    def get_idea_for_user(self, idea_id: str, user_id: str) -> Idea | None:
        stmt = (
            select(Idea)
            .where(Idea.id == idea_id, Idea.user_id == user_id)
            .options(selectinload(Idea.versions))
        )
        return self.db.scalar(stmt)

    def list_ideas_for_user(self, user_id: str) -> list[Idea]:
        stmt = (
            select(Idea)
            .where(Idea.user_id == user_id)
            .options(selectinload(Idea.versions).selectinload(IdeaVersion.verdicts))
            .order_by(Idea.created_at.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_latest_version(self, idea_id: str) -> IdeaVersion | None:
        stmt = (
            select(IdeaVersion)
            .where(IdeaVersion.idea_id == idea_id)
            .options(
                selectinload(IdeaVersion.verdicts).selectinload(Verdict.dimension_scores)
            )
            .execution_options(populate_existing=True)
            .order_by(IdeaVersion.version.desc())
        )
        return self.db.scalar(stmt)

    def get_versions(self, idea_id: str) -> list[IdeaVersion]:
        stmt = (
            select(IdeaVersion)
            .where(IdeaVersion.idea_id == idea_id)
            .options(
                selectinload(IdeaVersion.verdicts).selectinload(Verdict.dimension_scores)
            )
            .execution_options(populate_existing=True)
            .order_by(IdeaVersion.version.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_version(self, idea_id: str, version: int) -> IdeaVersion | None:
        stmt = (
            select(IdeaVersion)
            .where(IdeaVersion.idea_id == idea_id, IdeaVersion.version == version)
            .options(
                selectinload(IdeaVersion.verdicts).selectinload(Verdict.dimension_scores)
            )
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(stmt)

    def get_idea(self, idea_id: str) -> Idea | None:
        return self.db.get(Idea, idea_id)

    def merge_structured_data(self, version: IdeaVersion, updates: dict[str, Any]) -> None:
        data = dict(version.structured_data or {})
        data.update(updates)
        version.structured_data = data
        self.db.add(version)
        self.db.commit()

    def save_verdict(
        self,
        *,
        version_id: str,
        run_id: str | None,
        result: VerdictResponse,
    ) -> Verdict:
        verdict = Verdict(
            version_id=version_id,
            run_id=run_id,
            verdict=result.verdict.value,
            stability=result.stability.value,
            score=result.score,
            confidence=result.confidence,
            gates=result.gates.model_dump(),
            weights=result.weights,
            thresholds=result.thresholds,
            weakest_dimension=result.weakest_dimension.value if result.weakest_dimension else None,
            what_would_make_go=[o.model_dump() for o in result.what_would_make_go],
            sensitivity=result.sensitivity.model_dump(),
            versions=result.versions.model_dump(),
            summary_reason=result.summary_reason,
        )
        self.db.add(verdict)
        self.db.flush()

        for dim_score in result.scores:
            ds = DimensionScore(
                verdict_id=verdict.id,
                dimension=dim_score.dimension.value,
                score=dim_score.score,
                confidence=dim_score.confidence,
                evidence_ids=dim_score.evidence_ids,
                features=dim_score.features,
                reason=dim_score.reason,
                rubric_version=dim_score.rubric_version,
                model=dim_score.model,
            )
            self.db.add(ds)

        self.db.commit()
        self.db.refresh(verdict)
        return verdict
