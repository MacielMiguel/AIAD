"""LLM backends behind one tiny interface (see base.py)."""
from __future__ import annotations

from .base import LLMClient, LLMError, LLMResponse
from .ratelimit import RateLimiter, estimate_tokens


def make_client(provider: str, model: str | None = None, *, rpm: int = 30, tpm: int = 16000,
                rpd: int = 14400, thinking_level: str | None = None, fixtures: str | None = None,
                ollama_host: str | None = None) -> LLMClient:
    """Build the backend selected on the command line.

    gemini  - Google AI Studio / Gemini API (default model: gemma-4-31b-it)
    ollama  - local model served by Ollama (no quota, nothing leaves the machine)
    mock    - replays recorded answers from a fixture directory (tests, demos)
    """
    provider = provider.lower()
    if provider in ("gemini", "gemma", "aistudio"):
        from .gemini import GeminiClient
        m = model or "gemma-4-31b-it"
        return GeminiClient(model=m, thinking_level=thinking_level,
                            limiter=RateLimiter(rpm=rpm, tpm=tpm, rpd=rpd, key=f"gemini:{m}"))
    if provider == "ollama":
        from .ollama import OllamaClient
        return OllamaClient(model=model or "gemma4", host=ollama_host)
    if provider == "mock":
        from .mock import MockClient
        if not fixtures:
            raise LLMError("--fixtures DIR is required with --provider mock")
        return MockClient(fixtures)
    raise LLMError(f"unknown provider '{provider}' (gemini | ollama | mock)")


__all__ = ["LLMClient", "LLMError", "LLMResponse", "RateLimiter", "estimate_tokens", "make_client"]
