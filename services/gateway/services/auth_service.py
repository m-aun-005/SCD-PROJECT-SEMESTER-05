from sqlalchemy.orm import Session

from services.common.config import get_settings
from services.common.exceptions import ConflictError, UnauthorizedError
from services.common.schemas.auth import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from services.gateway.repositories.user_repo import UserRepository
from services.gateway.security import create_access_token, hash_password, verify_password


class AuthService:
    def __init__(self, db: Session) -> None:
        self.repo = UserRepository(db)

    def register(self, payload: RegisterRequest) -> UserResponse:
        existing = self.repo.get_by_email(payload.email)
        if existing is not None:
            raise ConflictError("An account with this email already exists")
        user = self.repo.create_user(
            email=payload.email,
            password_hash=hash_password(payload.password),
        )
        return UserResponse(id=user.id, email=user.email, created_at=user.created_at)

    def login(self, payload: LoginRequest) -> TokenResponse:
        user = self.repo.get_by_email(payload.email)
        if user is None or not verify_password(payload.password, user.password_hash):
            raise UnauthorizedError("Invalid email or password")

        settings = get_settings()
        token = create_access_token(user.id)
        return TokenResponse(
            access_token=token,
            expires_in_minutes=settings.jwt_expire_minutes,
        )
