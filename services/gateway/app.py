from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.gateway.rate_limit import RateLimitMiddleware
from services.gateway.routes import auth, health, ideas, profile, runs


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(service_name="gateway", level=settings.log_level)

    application = FastAPI(
        title="Idea Generator with Go / No-Go — API Gateway (M1)",
        version="0.1.0",
        description="API Gateway and Persistence Layer (M1/M2).",
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(
        RateLimitMiddleware, limit_per_minute=settings.rate_limit_per_minute
    )
    register_exception_handlers(application)

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(profile.router)
    application.include_router(runs.router)
    application.include_router(ideas.router)
    return application


app = create_app()
