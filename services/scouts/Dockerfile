FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/__init__.py ./services/__init__.py
COPY services/common ./services/common
COPY services/tools ./services/tools
COPY services/scouts ./services/scouts
# --ingest runs M6i (needs M6) and then rebuilds niches (M7) and the drift report (M13)
COPY services/kb ./services/kb
COPY services/analyst ./services/analyst
COPY services/agentops ./services/agentops
COPY jobs ./jobs
USER app
ENTRYPOINT ["python", "-m", "services.scouts.cli"]
