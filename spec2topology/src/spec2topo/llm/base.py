"""Common interface for every LLM backend.

Why an interface?  The agent logic (prompts, loops, tools) must not depend on
WHICH model answers.  Today it is Gemma 4 through Google AI Studio; tomorrow it
may be a local model through Ollama, or a paid model.  Keeping one tiny
contract (`generate`) makes the backend swappable from the command line.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    model: str = ""
    raw: Optional[object] = field(default=None, repr=False)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.output_tokens + self.thought_tokens


class LLMError(RuntimeError):
    """Raised when a backend cannot produce an answer after its retries."""


class LLMClient:
    """Minimal contract: one system prompt + one user prompt -> text.

    We deliberately keep the agents *stateless per call* (no long chat
    history).  Each call receives exactly the context it needs.  This keeps
    the prompt small, which matters a lot with the free tier of Gemma 4 on
    AI Studio (a tokens-per-minute cap of roughly 16k).
    """

    name: str = "base"

    def generate(
        self,
        system: str,
        prompt: str,
        *,
        role: str = "generic",
        temperature: float = 0.2,
        max_output_tokens: int = 4096,
        json_mode: bool = False,
    ) -> LLMResponse:  # pragma: no cover - interface
        raise NotImplementedError
