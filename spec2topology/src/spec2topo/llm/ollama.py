"""Backend for a local model served by Ollama (https://ollama.com).

Free, offline, no quota: useful when the AI Studio daily budget is spent or
when the specification is confidential (nothing leaves your machine).
    ollama pull gemma4:31b      # or a smaller tag that fits your GPU/RAM
    python -m spec2topo run spec.md --provider ollama --model gemma4:31b
Only the standard library is used (urllib), so no extra dependency.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .base import LLMClient, LLMError, LLMResponse


class OllamaClient(LLMClient):
    name = "ollama"

    def __init__(self, model: str = "gemma4", host: str | None = None, num_ctx: int = 16384):
        self.model = model
        self.host = (host or os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        self.num_ctx = num_ctx

    def generate(self, system, prompt, *, role="generic", temperature=0.2,
                 max_output_tokens=4096, json_mode=False) -> LLMResponse:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_output_tokens,
                        "num_ctx": self.num_ctx},
        }
        if json_mode:
            body["format"] = "json"
        req = urllib.request.Request(f"{self.host}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=900) as resp:
                data = json.loads(resp.read())
        except Exception as e:
            raise LLMError(f"Ollama call failed ({self.host}): {e}") from e
        return LLMResponse(text=data.get("message", {}).get("content", ""),
                           prompt_tokens=data.get("prompt_eval_count", 0),
                           output_tokens=data.get("eval_count", 0), model=self.model)
