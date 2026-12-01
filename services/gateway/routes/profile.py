from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from services.common.database import get_db
from services.common.models import User
from services.common.schemas.profile import StudentProfileIn, StudentProfileOut
from services.gateway.security import get_current_user
from services.gateway.services.profile_service import ProfileService

router = APIRouter(tags=["profile"])


@router.get("/profile", response_model=StudentProfileOut)
def get_profile(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StudentProfileOut:
    return ProfileService(db).get_profile(current_user.id)


@router.put("/profile", response_model=StudentProfileOut)
def update_profile(
    payload: StudentProfileIn,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StudentProfileOut:
    return ProfileService(db).update_profile(current_user.id, payload)
