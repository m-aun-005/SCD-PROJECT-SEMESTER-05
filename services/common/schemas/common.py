from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str


class ReadyResponse(BaseModel):
    status: str
    service: str
    checks: dict[str, bool] = {}
