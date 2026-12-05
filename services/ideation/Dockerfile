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
COPY services/critic ./services/critic
COPY services/analyst ./services/analyst
COPY services/ideation ./services/ideation
COPY prompts ./prompts
USER app
EXPOSE 8011
CMD ["uvicorn", "services.ideation.app:app", "--host", "0.0.0.0", "--port", "8011"]
