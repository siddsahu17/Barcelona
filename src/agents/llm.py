"""Swappable LLM backends: Gemini Flash (google-genai) or a local Ollama server."""

import asyncio
import logging
from typing import Protocol

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from src.config import Settings, get_settings

log = logging.getLogger("agents.llm")


class LLM(Protocol):
    name: str

    async def generate(self, system: str, prompt: str) -> str: ...


class GeminiLLM:
    """Gemini with per-call timeout, retry on transient errors, and an ordered model fallback chain."""

    ATTEMPTS_PER_MODEL = 2

    def __init__(self, api_key: str, models: list[str], thinking_level: str | None = None,
                 timeout_s: float = 45.0) -> None:
        self.models = models
        self.name = f"gemini:{models[0]}"
        self._client = genai.Client(api_key=api_key)
        self._thinking_level = thinking_level
        self._timeout = timeout_s

    def _config(self, system: str, thinking: bool) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system, temperature=0.9, max_output_tokens=4096,  # includes thinking tokens
            thinking_config=types.ThinkingConfig(thinking_level=self._thinking_level)
            if thinking and self._thinking_level else None,
        )

    async def generate(self, system: str, prompt: str) -> str:
        failures: list[str] = []
        for model in self.models:
            thinking = True
            for attempt in range(1, self.ATTEMPTS_PER_MODEL + 1):
                try:
                    resp = await asyncio.wait_for(self._client.aio.models.generate_content(
                        model=model, contents=prompt, config=self._config(system, thinking)), self._timeout)
                    self.name = f"gemini:{model}"
                    finish = resp.candidates[0].finish_reason if resp.candidates else None
                    if finish == types.FinishReason.MAX_TOKENS:
                        reason = "truncated at max_output_tokens"   # partial text: retry, don't return it
                    else:
                        return resp.text or ""
                except (genai_errors.ServerError, TimeoutError) as exc:      # 5xx / overloaded / slow
                    reason = "timeout" if isinstance(exc, TimeoutError) else f"{exc.code} {exc.status}"
                except genai_errors.ClientError as exc:
                    if exc.code == 429:
                        reason = "429 rate limited"
                    elif exc.code == 400 and "hinking" in str(exc.message) and thinking:
                        thinking = False                                    # model rejects the level
                        reason = "thinking level unsupported"
                    else:
                        failures.append(f"{model}: {exc.code} {exc.status}")
                        log.warning("gemini model=%s unusable: %s %s", model, exc.code, exc.message)
                        break                                               # 404/403/400: next model
                failures.append(f"{model}#{attempt}: {reason}")
                log.warning("gemini model=%s attempt=%d failed: %s", model, attempt, reason)
                await asyncio.sleep(2 * attempt)
        raise RuntimeError(f"all Gemini models failed: {failures}")


class OllamaLLM:
    def __init__(self, base_url: str, model: str, timeout_s: float = 120.0) -> None:
        self.name = f"ollama:{model}"
        self._url = f"{base_url.rstrip('/')}/api/chat"
        self._model = model
        self._timeout = timeout_s

    async def generate(self, system: str, prompt: str) -> str:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(self._url, json={
                "model": self._model, "stream": False, "options": {"temperature": 0.9},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            })
        if resp.status_code != 200:
            log.error("ollama chat failed status=%s body=%r", resp.status_code, resp.text[:200])
            resp.raise_for_status()
        return resp.json()["message"]["content"]


def make_llm(settings: Settings | None = None) -> LLM:
    s = settings or get_settings()
    provider = s.llm_provider
    if provider == "auto":
        provider = "gemini" if s.gemini_api_key else "ollama"
    if provider == "gemini":
        if not s.gemini_api_key:
            raise RuntimeError("LLM_PROVIDER=gemini but GEMINI_API_KEY is not set")
        models = [s.gemini_model, *(m for m in s.gemini_fallback_models if m != s.gemini_model)]
        return GeminiLLM(s.gemini_api_key, models, s.gemini_thinking_level, s.gemini_timeout_s)
    return OllamaLLM(s.ollama_base_url, s.ollama_model)
