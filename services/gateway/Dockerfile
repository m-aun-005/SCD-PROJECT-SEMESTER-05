FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
# On Kubernetes the gateway runs with SERVICE_MODE=http and hands runs to the orchestrator.
# The agent packages are included so `docker compose up gateway` also works in-process.
COPY services/__init__.py ./services/__init__.py
COPY services/common ./services/common
COPY services/gateway ./services/gateway
COPY services/verdict ./services/verdict
COPY services/critic ./services/critic
COPY services/tools ./services/tools
COPY services/analyst ./services/analyst
COPY services/kb ./services/kb
COPY services/validators ./services/validators
COPY services/ideation ./services/ideation
COPY services/orchestrator ./services/orchestrator
COPY config ./config
COPY rubrics ./rubrics
COPY prompts ./prompts
COPY alembic.ini ./
COPY alembic ./alembic
RUN mkdir -p /app/traces && chown app:app /app/traces
USER app
EXPOSE 8000
CMD ["uvicorn", "services.gateway.app:app", "--host", "0.0.0.0", "--port", "8000"]
