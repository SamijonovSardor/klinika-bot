"""LLM qatlami: bitta interfeys, ikkita provayder (Gemini API yoki serverdagi Ollama).

Tarix formati: [{"role": "user" | "assistant", "text": "..."}]
"""
import asyncio
import logging

import httpx

from .config import Config

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class GeminiProvider:
    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, api_key: str, model: str, fallback_model: str, client: httpx.AsyncClient):
        self.api_key, self.client = api_key, client
        # Asosiy model band bo'lsa (503) yoki javob bermasa, zaxira modelga o'tiladi.
        self.models = [m for m in (model, fallback_model) if m]

    async def chat(self, system: str, history: list[dict]) -> str:
        payload: dict = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["text"]}]}
                for m in history
            ],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 800},
        }
        last_error: LLMError | None = None
        for model in self.models:
            try:
                data = await _post_json(
                    self.client, self.URL.format(model=model), payload,
                    headers={"x-goog-api-key": self.api_key}, retries=1, timeout=15.0,
                )
                return self._text(data)
            except LLMError as e:
                log.warning("Gemini %s ishlamadi: %s", model, str(e)[:200])
                last_error = e
        raise last_error or LLMError("Gemini modeli sozlanmagan")

    @staticmethod
    def _text(data: dict) -> str:
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts).strip()
        except (KeyError, IndexError):
            raise LLMError(f"Gemini bo'sh javob qaytardi: {str(data)[:300]}")
        if not text:
            raise LLMError("Gemini bo'sh matn qaytardi")
        return text


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str, model: str, client: httpx.AsyncClient):
        self.url, self.model, self.client = url, model, client

    async def chat(self, system: str, history: list[dict]) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": 0.3},
            "messages": [{"role": "system", "content": system}]
            + [{"role": m["role"], "content": m["text"]} for m in history],
        }
        data = await _post_json(self.client, f"{self.url}/api/chat", payload)
        text = (data.get("message") or {}).get("content", "").strip()
        if not text:
            raise LLMError(f"Ollama bo'sh javob qaytardi: {str(data)[:300]}")
        return text


async def _post_json(client: httpx.AsyncClient, url: str, payload: dict,
                     headers: dict | None = None, retries: int = 2,
                     timeout: float | None = None) -> dict:
    for attempt in range(retries + 1):
        try:
            r = await client.post(url, json=payload, headers=headers,
                                  timeout=timeout if timeout else httpx.USE_CLIENT_DEFAULT)
        except httpx.HTTPError as e:
            err = f"tarmoq xatosi: {e!r}"
        else:
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code not in (429, 500, 502, 503, 504):
                raise LLMError(err)
        if attempt < retries:
            log.warning("LLM so'rovi qayta urinadi (%d/%d): %s", attempt + 1, retries, err[:200])
            await asyncio.sleep(1.5 * (attempt + 1))
    raise LLMError(err)


def make_provider(cfg: Config, client: httpx.AsyncClient):
    if cfg.llm_provider == "ollama":
        return OllamaProvider(cfg.ollama_url, cfg.ollama_model, client)
    if cfg.llm_provider == "gemini":
        return GeminiProvider(cfg.gemini_api_key, cfg.gemini_model, cfg.gemini_fallback_model, client)
    raise SystemExit(f"Noma'lum LLM_PROVIDER: {cfg.llm_provider}")
