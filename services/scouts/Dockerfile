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
COPY services/scouts ./services/scouts
COPY jobs ./jobs
USER app
ENTRYPOINT ["python", "-m", "services.scouts.cli"]
