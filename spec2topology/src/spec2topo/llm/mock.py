"""Replay backend: returns pre-written answers from a fixture directory.

Why?  To test the *plumbing* (parsing, tool calls, loops, reports) without
spending API quota and deterministically.  The same idea is used by
professional LLM projects ("record/replay" tests).

Fixture layout:  <dir>/<role>_<n>.txt   (n = 1, 2, ... per role)
If <role>_<n>.txt does not exist, the highest existing n for that role is
reused.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .base import LLMClient, LLMError, LLMResponse
from .ratelimit import estimate_tokens


class MockClient(LLMClient):
    name = "mock"

    def __init__(self, fixture_dir: str):
        self.dir = Path(fixture_dir)
        if not self.dir.is_dir():
            raise LLMError(f"mock fixture dir not found: {self.dir}")
        self.calls = defaultdict(int)

    def generate(self, system, prompt, *, role="generic", temperature=0.2,
                 max_output_tokens=4096, json_mode=False) -> LLMResponse:
        self.calls[role] += 1
        n = self.calls[role]
        f = self.dir / f"{role}_{n}.txt"
        if not f.exists():
            cands = sorted(self.dir.glob(f"{role}_*.txt"),
                           key=lambda p: int(re.findall(r"_(\d+)\.txt$", p.name)[0]))
            if not cands:
                raise LLMError(f"no fixture for role '{role}' in {self.dir}")
            f = cands[-1]
        text = f.read_text()
        return LLMResponse(text=text, prompt_tokens=estimate_tokens(system + prompt),
                           output_tokens=estimate_tokens(text), model=f"mock:{f.name}")
