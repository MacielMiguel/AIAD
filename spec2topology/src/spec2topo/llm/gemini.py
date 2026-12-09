"""Backend for the Gemini API (Google AI Studio) - used here with Gemma 4.

Gemma 4 is hosted on the Gemini API under two names (2026):
    gemma-4-31b-it        dense 31B, best quality       (default here)
    gemma-4-26b-a4b-it    MoE 26B, ~4B active, faster
Both are free of charge on AI Studio, with per-model rate limits.

Get a key at https://aistudio.google.com/apikey and export it:
    export GEMINI_API_KEY=...
"""
from __future__ import annotations

import os
import random
import re
import time

from .base import LLMClient, LLMError, LLMResponse
from .ratelimit import RateLimiter, estimate_tokens


class GeminiClient(LLMClient):
    name = "gemini"

    def __init__(self, model: str = "gemma-4-31b-it", api_key: str | None = None,
                 limiter: RateLimiter | None = None, thinking_level: str | None = None,
                 max_retries: int = 6):
        try:
            from google import genai
            from google.genai import types
        except ImportError as e:  # pragma: no cover
            raise LLMError("pip install google-genai") from e
        key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise LLMError("Set GEMINI_API_KEY (create one at https://aistudio.google.com/apikey)")
        self._genai, self._types = genai, types
        self.client = genai.Client(api_key=key)
        self.model = model
        self.limiter = limiter or RateLimiter(key=f"gemini:{model}")
        self.thinking_level = thinking_level  # None | "minimal" | "low" | "high"
        self.max_retries = max_retries

    def _config(self, system: str, temperature: float, max_output_tokens: int, json_mode: bool):
        t = self._types
        kw = dict(system_instruction=system, temperature=temperature,
                  max_output_tokens=max_output_tokens)
        if json_mode:
            kw["response_mime_type"] = "application/json"
        if self.thinking_level:
            kw["thinking_config"] = t.ThinkingConfig(thinking_level=self.thinking_level.upper())
        return t.GenerateContentConfig(**kw)

    def generate(self, system, prompt, *, role="generic", temperature=0.2,
                 max_output_tokens=4096, json_mode=False) -> LLMResponse:
        need = estimate_tokens(system) + estimate_tokens(prompt)
        cfg = self._config(system, temperature, max_output_tokens, json_mode)
        last_err = None
        for attempt in range(self.max_retries):
            self.limiter.acquire(need)
            try:
                r = self.client.models.generate_content(model=self.model, contents=prompt, config=cfg)
                u = getattr(r, "usage_metadata", None)
                return LLMResponse(
                    text=r.text or "",
                    prompt_tokens=getattr(u, "prompt_token_count", 0) or 0,
                    output_tokens=getattr(u, "candidates_token_count", 0) or 0,
                    thought_tokens=getattr(u, "thoughts_token_count", 0) or 0,
                    model=self.model, raw=r)
            except Exception as e:  # google.genai.errors.APIError and network errors
                last_err = e
                code = getattr(e, "code", None)
                msg = str(e)
                if code == 400 and json_mode and "mime" in msg.lower():
                    # Some hosted open models reject JSON mode: fall back to plain text.
                    cfg = self._config(system, temperature, max_output_tokens, False)
                    json_mode = False
                    continue
                transient_net = code is None and (isinstance(e, OSError) or any(
                    k in type(e).__name__ for k in ("Timeout", "Connect", "Network", "Protocol")))
                if code in (429, 500, 502, 503, 504) or transient_net:
                    # Honour the server's retryDelay when present ("retryDelay": "17s").
                    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+)", msg)
                    delay = int(m.group(1)) + 1 if m else min(60, 2 ** attempt + random.random())
                    time.sleep(delay)
                    continue
                raise LLMError(f"Gemini API error ({code}): {msg[:500]}") from e
        raise LLMError(f"Gemini API failed after {self.max_retries} retries: {last_err}")
