FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/common ./services/common
COPY services/verdict ./services/verdict
COPY config ./config
USER app
EXPOSE 8001
CMD ["uvicorn", "services.verdict.app:app", "--host", "0.0.0.0", "--port", "8001"]
