import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from services.common.config import get_settings
from services.common.exceptions import ExternalServiceError

# Approximate USD per 1M tokens for cost tracking (configurable/overridable)
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "gemini-2.5-flash": (0.15, 0.60),
    "gpt-4o-mini": (0.15, 0.60),
    "grok-3-mini": (0.30, 0.50),
}


@dataclass
class LLMResponse:
    content: str
    parsed_json: dict[str, Any] | None
    model: str
    provider: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    retries: int
    fallback_used: bool = False


def estimate_cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model, (0.20, 0.60))
    cost = (tokens_in / 1_000_000) * in_rate + (tokens_out / 1_000_000) * out_rate
    return round(cost, 6)


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Parse JSON directly or extract the first JSON object block from markdown/prose."""
    text = raw_text.strip()
    if not text:
        return None
    try:
        loaded = json.loads(text)
        return loaded if isinstance(loaded, dict) else None
    except ValueError:
        pass

    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        loaded = json.loads(match.group(0))
        return loaded if isinstance(loaded, dict) else None
    except ValueError:
        return None


def load_prompt_template(name: str, version: str = "v1", prompts_dir: str = "prompts") -> str:
    path = Path(prompts_dir) / f"{name}@{version}.txt"
    if not path.exists():
        raise FileNotFoundError(f"Prompt template not found: {path}")
    return path.read_text(encoding="utf-8").strip()


class LLMClient:
    """OpenAI-compatible hosted LLM client with retries, timeouts, cost tracking, and fallback."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        fallback_model: str | None = None,
        fallback_api_key: str | None = None,
        fallback_base_url: str | None = None,
        timeout_seconds: int | None = None,
        max_retries: int | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        s = get_settings()
        self.provider = provider or s.llm_provider
        self.model = model or s.llm_model
        self.api_key = api_key if api_key is not None else s.llm_api_key
        self.base_url = (base_url if base_url is not None else s.llm_base_url).rstrip("/")
        if not self.base_url:
            self.base_url = "https://api.openai.com/v1"

        self.fallback_model = fallback_model
        self.fallback_api_key = fallback_api_key
        self.fallback_base_url = (fallback_base_url or "").rstrip("/")

        self.timeout_seconds = timeout_seconds or s.llm_timeout_seconds
        self.max_retries = max_retries if max_retries is not None else s.llm_max_retries
        self._http_client = http_client

    def _call_endpoint(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        json_mode: bool,
        temperature: float,
    ) -> tuple[str, int, int]:
        if not api_key:
            raise ExternalServiceError("LLM_API_KEY is not configured")

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        owns = self._http_client is None
        client = self._http_client or httpx.Client(timeout=float(self.timeout_seconds))
        try:
            resp = client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=float(self.timeout_seconds),
            )
            if resp.status_code >= 400:
                raise ExternalServiceError(f"LLM HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            content = str(data["choices"][0]["message"]["content"])
            usage = data.get("usage", {})
            tokens_in = int(usage.get("prompt_tokens", 0))
            tokens_out = int(usage.get("completion_tokens", 0))
            return content, tokens_in, tokens_out
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"LLM network/timeout error: {exc}") from exc
        finally:
            if owns:
                client.close()

    def chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
        temperature: float = 0.2,
    ) -> LLMResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        t0 = time.perf_counter()
        retries = 0
        last_err: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                content, t_in, t_out = self._call_endpoint(
                    base_url=self.base_url,
                    api_key=self.api_key,
                    model=self.model,
                    messages=messages,
                    json_mode=json_mode,
                    temperature=temperature,
                )
                parsed = extract_json_object(content) if json_mode else None
                if json_mode and parsed is None and attempt < self.max_retries:
                    retries += 1
                    continue
                latency = max(1, int((time.perf_counter() - t0) * 1000))
                return LLMResponse(
                    content=content,
                    parsed_json=parsed,
                    model=self.model,
                    provider=self.provider,
                    tokens_in=t_in,
                    tokens_out=t_out,
                    cost_usd=estimate_cost_usd(self.model, t_in, t_out),
                    latency_ms=latency,
                    retries=retries,
                    fallback_used=False,
                )
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    retries += 1
                    time.sleep(0.15 * (2**attempt))

        # Provider fallback if configured
        if self.fallback_base_url and self.fallback_api_key and self.fallback_model:
            content, t_in, t_out = self._call_endpoint(
                base_url=self.fallback_base_url,
                api_key=self.fallback_api_key,
                model=self.fallback_model,
                messages=messages,
                json_mode=json_mode,
                temperature=temperature,
            )
            parsed = extract_json_object(content) if json_mode else None
            latency = max(1, int((time.perf_counter() - t0) * 1000))
            return LLMResponse(
                content=content,
                parsed_json=parsed,
                model=self.fallback_model,
                provider="fallback",
                tokens_in=t_in,
                tokens_out=t_out,
                cost_usd=estimate_cost_usd(self.fallback_model, t_in, t_out),
                latency_ms=latency,
                retries=retries,
                fallback_used=True,
            )

        raise ExternalServiceError(f"LLM call failed after {retries} retries: {last_err}")


class ReplayLLMClient(LLMClient):
    """Deterministic record/replay LLM double for offline tests (zero API cost)."""

    def __init__(self, responses: list[str | Exception]) -> None:
        super().__init__(provider="replay", model="replay-v1", api_key="replay", max_retries=1)
        self._queue = list(responses)
        self.calls: list[dict[str, str]] = []

    def chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
        temperature: float = 0.2,
    ) -> LLMResponse:
        self.calls.append({"system": system_prompt, "user": user_prompt})
        if not self._queue:
            raise ExternalServiceError("ReplayLLMClient queue exhausted")

        retries = 0
        for attempt in range(self.max_retries + 1):
            if not self._queue:
                break
            nxt = self._queue.pop(0)
            if isinstance(nxt, Exception):
                if attempt < self.max_retries:
                    retries += 1
                    continue
                raise nxt
            parsed = extract_json_object(nxt) if json_mode else None
            if json_mode and parsed is None and attempt < self.max_retries:
                retries += 1
                continue
            return LLMResponse(
                content=nxt,
                parsed_json=parsed,
                model="replay-v1",
                provider="replay",
                tokens_in=len(user_prompt.split()),
                tokens_out=len(nxt.split()),
                cost_usd=0.0,
                latency_ms=1,
                retries=retries,
                fallback_used=False,
            )
        raise ExternalServiceError("ReplayLLMClient failed to produce valid response")
