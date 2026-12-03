FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
# M3 runs the agents (M8/M9) in-process and calls M6/M7/M11/M12/M13 over HTTP (SERVICE_MODE=http).
# It shares the M2 Postgres with the gateway, so it also needs the gateway repositories.
COPY services/__init__.py ./services/__init__.py
COPY services/common ./services/common
COPY services/gateway ./services/gateway
COPY services/tools ./services/tools
COPY services/kb ./services/kb
COPY services/analyst ./services/analyst
COPY services/critic ./services/critic
COPY services/validators ./services/validators
COPY services/ideation ./services/ideation
COPY services/verdict ./services/verdict
COPY services/orchestrator ./services/orchestrator
COPY services/scouts ./services/scouts
# The nightly evaluation Job reuses this image (python -m eval.run_nightly)
COPY eval ./eval
COPY jobs ./jobs
COPY config ./config
COPY rubrics ./rubrics
COPY prompts ./prompts
RUN mkdir -p /app/traces /app/eval/results && chown -R app:app /app/traces /app/eval/results
USER app
EXPOSE 8002
CMD ["uvicorn", "services.orchestrator.app:app", "--host", "0.0.0.0", "--port", "8002"]
