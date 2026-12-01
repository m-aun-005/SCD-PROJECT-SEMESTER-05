from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class ComputeType(StrEnum):
    LAPTOP = "laptop"
    FREE_GPU = "free_gpu"
    PAID = "paid"


class GoalType(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class StudentProfileIn(BaseModel):
    skills: list[str] = Field(default_factory=list)
    hours_per_week: float = Field(gt=0, le=168)
    weeks_available: int = Field(ge=1, le=104)
    team_size: int = Field(ge=1, le=20)
    compute: ComputeType = ComputeType.LAPTOP
    goal: GoalType = GoalType.PORTFOLIO
    interests: list[str] = Field(default_factory=list)


class StudentProfileOut(StudentProfileIn):
    user_id: str
    version: int
    updated_at: datetime | None = None

    @property
    def total_available_hours(self) -> float:
        return self.hours_per_week * self.weeks_available * self.team_size
