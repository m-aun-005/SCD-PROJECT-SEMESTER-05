from sqlalchemy import select
from sqlalchemy.orm import Session

from services.common.models import Profile, User
from services.common.schemas.profile import StudentProfileIn


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.lower())
        return self.db.scalar(stmt)

    def create_user(self, email: str, password_hash: str) -> User:
        user = User(email=email.lower(), password_hash=password_hash)
        self.db.add(user)
        self.db.flush()

        profile = Profile(
            user_id=user.id,
            skills=[],
            hours_per_week=10.0,
            weeks_available=12,
            team_size=1,
            compute="laptop",
            goal="portfolio",
            interests=[],
            version=1,
        )
        self.db.add(profile)
        self.db.commit()
        self.db.refresh(user)
        return user

    def get_profile(self, user_id: str) -> Profile | None:
        stmt = select(Profile).where(Profile.user_id == user_id)
        return self.db.scalar(stmt)

    def upsert_profile(self, user_id: str, data: StudentProfileIn) -> Profile:
        profile = self.get_profile(user_id)
        if profile is None:
            profile = Profile(
                user_id=user_id,
                skills=data.skills,
                hours_per_week=data.hours_per_week,
                weeks_available=data.weeks_available,
                team_size=data.team_size,
                compute=data.compute.value,
                goal=data.goal.value,
                interests=data.interests,
                version=1,
            )
            self.db.add(profile)
        else:
            profile.skills = data.skills
            profile.hours_per_week = data.hours_per_week
            profile.weeks_available = data.weeks_available
            profile.team_size = data.team_size
            profile.compute = data.compute.value
            profile.goal = data.goal.value
            profile.interests = data.interests
            profile.version += 1

        self.db.commit()
        self.db.refresh(profile)
        return profile
