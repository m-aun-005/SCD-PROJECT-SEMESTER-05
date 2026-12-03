"""Hands a stored run to the M3 orchestrator.

In-process mode runs it as a FastAPI background task inside the gateway; http mode POSTs to the
orchestrator container so agents never run inside the API pod.
"""

import logging

import httpx
from fastapi import BackgroundTasks

from services.common.config import get_settings
from services.common.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)


def dispatch_run(run_id: str, background: BackgroundTasks | None) -> None:
    settings = get_settings()
    if settings.uses_http_services:
        url = f"{settings.orchestrator_service_url.rstrip('/')}/execute/{run_id}"
        try:
            with httpx.Client(timeout=settings.service_timeout_seconds) as client:
                resp = client.post(url)
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"Orchestrator unreachable: {exc}") from exc
        if resp.status_code >= 400:
            raise ExternalServiceError(f"Orchestrator rejected run {run_id}: {resp.status_code}")
        return

    from services.orchestrator.executor import execute_run

    if background is not None:
        background.add_task(execute_run, run_id)
    else:
        execute_run(run_id)
