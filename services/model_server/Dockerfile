# M10 model server: serves the fine-tuned scorer (GGUF, CPU) behind an OpenAI-compatible API.
# The M10 scorer service calls it via M10_MODEL_URL=http://model-server:8010/v1 and falls back to
# the hosted model when it is down or returns invalid JSON. Weights are NOT baked into the image:
# the k8s model-import Job downloads the GGUF release asset into the model PVC mounted at /models.
FROM python:3.12-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake \
    && rm -rf /var/lib/apt/lists/*
COPY services/model_server/requirements.txt .
RUN CMAKE_ARGS="-DGGML_NATIVE=OFF" pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* && useradd -m app
WORKDIR /app
COPY --from=build /install /usr/local
USER app
ENV MODEL_PATH=/models/scorer-lora-q4_k_m.gguf \
    MODEL_ALIAS=scorer-lora@v1 \
    N_CTX=2048 \
    N_THREADS=2
EXPOSE 8010
CMD ["sh", "-c", "python -m llama_cpp.server --model \"$MODEL_PATH\" --model_alias \"$MODEL_ALIAS\" --n_ctx \"$N_CTX\" --n_threads \"$N_THREADS\" --host 0.0.0.0 --port 8010"]
