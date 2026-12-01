FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/common ./services/common
COPY services/scorer ./services/scorer
USER app
EXPOSE 8005
CMD ["uvicorn", "services.scorer.app:app", "--host", "0.0.0.0", "--port", "8005"]
