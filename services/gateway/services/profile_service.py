from sqlalchemy.orm import Session

from services.common.exceptions import NotFoundError
from services.common.models import Profile
from services.common.schemas.profile import (
    ComputeType,
    GoalType,
    StudentProfileIn,
    StudentProfileOut,
)
from services.gateway.repositories.user_repo import UserRepository


def to_profile_out(profile: Profile) -> StudentProfileOut:
    return StudentProfileOut(
        user_id=profile.user_id,
        skills=list(profile.skills or []),
        hours_per_week=profile.hours_per_week,
        weeks_available=profile.weeks_available,
        team_size=profile.team_size,
        compute=ComputeType(profile.compute),
        goal=GoalType(profile.goal),
        interests=list(profile.interests or []),
        version=profile.version,
        updated_at=profile.updated_at,
    )


class ProfileService:
    def __init__(self, db: Session) -> None:
        self.repo = UserRepository(db)

    def get_profile(self, user_id: str) -> StudentProfileOut:
        profile = self.repo.get_profile(user_id)
        if profile is None:
            raise NotFoundError("Profile not found")
        return to_profile_out(profile)

    def update_profile(self, user_id: str, data: StudentProfileIn) -> StudentProfileOut:
        profile = self.repo.upsert_profile(user_id, data)
        return to_profile_out(profile)
