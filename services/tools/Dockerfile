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
USER app
EXPOSE 8003
CMD ["uvicorn", "services.tools.app:app", "--host", "0.0.0.0", "--port", "8003"]
