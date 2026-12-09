"""Run trace: every LLM call and every tool call, with tokens and time.

The trace (``trace.json``) is what lets you compare agent strategies:
success rate, repairs, tokens per successful block, wall time.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Event:
    kind: str            # "llm" | "tool" | "note"
    name: str            # stage/role or tool name
    t: float
    seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    ok: bool | None = None
    detail: dict = field(default_factory=dict)


class Trace:
    def __init__(self, run_dir: Path, verbose: bool = True):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.events: list[Event] = []
        self.t0 = time.time()
        self.verbose = verbose

    def llm(self, role, resp, seconds, prompt_chars):
        self.events.append(Event("llm", role, time.time() - self.t0, seconds, resp.prompt_tokens,
                                 resp.output_tokens + resp.thought_tokens,
                                 detail={"model": resp.model, "prompt_chars": prompt_chars}))
        if self.verbose:
            print(f"  [llm:{role}] {resp.prompt_tokens}+{resp.output_tokens} tokens, {seconds:.1f}s")

    def tool(self, name: str, ok: bool, seconds: float, **detail):
        self.events.append(Event("tool", name, time.time() - self.t0, seconds, ok=ok, detail=detail))
        if self.verbose:
            print(f"  [{name}] {'OK' if ok else 'FAIL'} {detail.get('summary', '')}")

    def note(self, text: str, **detail):
        self.events.append(Event("note", text, time.time() - self.t0, detail=detail))
        if self.verbose:
            print(f"* {text}")

    def totals(self) -> dict:
        llm = [e for e in self.events if e.kind == "llm"]
        return {"llm_calls": len(llm), "tokens_in": sum(e.tokens_in for e in llm),
                "tokens_out": sum(e.tokens_out for e in llm),
                "llm_seconds": round(sum(e.seconds for e in llm), 1),
                "tool_calls": sum(1 for e in self.events if e.kind == "tool"),
                "wall_seconds": round(time.time() - self.t0, 1)}

    def save(self):
        (self.run_dir / "trace.json").write_text(json.dumps(
            {"totals": self.totals(), "events": [asdict(e) for e in self.events]}, indent=1, default=str))
