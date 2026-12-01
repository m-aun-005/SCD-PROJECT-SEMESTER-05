FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/common ./services/common
COPY services/tools ./services/tools
COPY services/kb ./services/kb
COPY services/analyst ./services/analyst
COPY services/critic ./services/critic
COPY services/validators ./services/validators
COPY services/ideation ./services/ideation
COPY services/verdict ./services/verdict
COPY services/orchestrator ./services/orchestrator
COPY config ./config
COPY rubrics ./rubrics
COPY prompts ./prompts
USER app
EXPOSE 8002
CMD ["python", "-c", "import time; time.sleep(3600)"]
