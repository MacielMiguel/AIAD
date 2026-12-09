"""Shared plumbing for the stages (A2, A3, A4, A10).

A stage = role-specific prompt + retrieved knowledge (A1) + LLM call +
parser + deterministic validation + bounded repair loop.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..knowledge import KnowledgeBase
from ..llm import LLMClient
from ..textutil import extract_json
from ..trace import Trace

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class StageError(RuntimeError):
    """A stage could not produce a valid output within its repair budget."""


@dataclass
class Context:
    llm: LLMClient
    trace: Trace
    kb: KnowledgeBase
    run_dir: Path
    max_repairs: int = 3
    pdk: dict | None = None
    sources: dict = field(default_factory=dict)   # stage -> knowledge citations used


def call(ctx: Context, role: str, system: str, prompt: str, **kw) -> str:
    t = time.time()
    r = ctx.llm.generate(system, prompt, role=role, **kw)
    ctx.trace.llm(role, r, time.time() - t, len(system) + len(prompt))
    return r.text


def with_knowledge(ctx: Context, stage: str, system: str, query: str, k: int = 4, max_chars: int = 3000) -> str:
    notes, cites = ctx.kb.context(query, k=k, max_chars=max_chars)
    ctx.sources[stage] = cites
    return f"{system}\n\nREFERENCE NOTES (retrieved from the team knowledge base):\n{notes}"


def ask_json(ctx: Context, role: str, system: str, prompt: str,
             validate: Callable[[dict], list[str]], *, temperature: float = 0.1,
             max_output_tokens: int = 6000) -> dict:
    """Ask for a JSON object; on parse or validation errors, show them to the model and retry."""
    text = call(ctx, role, system, prompt, temperature=temperature, max_output_tokens=max_output_tokens)
    for attempt in range(ctx.max_repairs + 1):
        try:
            obj = extract_json(text)
            errors = validate(obj)
        except ValueError as e:
            obj, errors = None, [str(e)]
        if not errors:
            return obj
        problem = "; ".join(errors)[:2000]
        if attempt == ctx.max_repairs:
            raise StageError(f"{role}: no valid answer after {ctx.max_repairs} repairs: {problem}")
        ctx.trace.note(f"{role}: answer rejected, asking for a repair", problem=problem)
        text = call(ctx, role, system,
                    f"{prompt}\n\nYOUR PREVIOUS ANSWER:\n{text[:6000]}\n\nPROBLEMS FOUND BY THE CHECKER:\n{problem}\n"
                    "Return the corrected answer in the same format, complete.",
                    temperature=0.0, max_output_tokens=max_output_tokens)
    raise StageError("unreachable")


def compact(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)
