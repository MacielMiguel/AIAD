"""Client-side rate limiter for free-tier APIs.

The Gemini API (Google AI Studio) enforces three independent quotas per
project and per model:
  * RPM  - requests per minute
  * TPM  - input tokens per minute
  * RPD  - requests per day (reset at midnight Pacific time)
If any one is exceeded the server answers HTTP 429 RESOURCE_EXHAUSTED.

Rather than hammering the server and parsing 429s, we *predict* the quota
locally (sliding 60 s window + a persisted daily counter) and sleep just
long enough.  The 429 handler in gemini.py is the safety net, not the plan.

Default values follow what users observed for Gemma 4 on the free tier in
2026 (30 RPM, ~16k TPM, 14.4k RPD).  The live numbers are shown in AI
Studio for your own project: override them with --rpm/--tpm/--rpd.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path


def estimate_tokens(text: str) -> int:
    """Cheap token estimate (~3.5 chars/token for code + English)."""
    return max(1, int(len(text) / 3.5))


def _pacific_day() -> str:
    # The daily quota resets at midnight US Pacific time.  UTC-8 is close
    # enough for bookkeeping (we ignore daylight saving on purpose).
    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


class RateLimiter:
    def __init__(self, rpm: int = 30, tpm: int = 16000, rpd: int = 14400,
                 state_file: str | os.PathLike | None = None, key: str = "default"):
        self.rpm, self.tpm, self.rpd = rpm, tpm, rpd
        self.key = key
        self._req = deque()   # timestamps of requests in the last 60 s
        self._tok = deque()   # (timestamp, tokens) in the last 60 s
        self._lock = threading.Lock()
        self.state_file = Path(state_file or Path.home() / ".spec2topo" / "usage.json")
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

    # ---- daily counter (persisted so that several runs share it) ----------
    def _load(self) -> dict:
        try:
            return json.loads(self.state_file.read_text())
        except Exception:
            return {}

    def _save(self, data: dict) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(self.state_file)

    def used_today(self) -> int:
        return self._load().get(self.key, {}).get(_pacific_day(), 0)

    def _bump_day(self) -> None:
        data = self._load()
        day = _pacific_day()
        per_key = data.setdefault(self.key, {})
        # keep only the current day to avoid unbounded growth
        data[self.key] = {day: per_key.get(day, 0) + 1}
        self._save(data)

    # ---- the actual gate ----------------------------------------------------
    def acquire(self, tokens: int) -> float:
        """Block until a request of `tokens` input tokens fits. Returns wait (s)."""
        if self.used_today() >= self.rpd:
            raise RuntimeError(
                f"Daily request budget reached ({self.rpd} RPD for '{self.key}'). "
                "Wait for the reset (midnight Pacific) or switch provider/model.")
        if tokens > self.tpm:
            # A single prompt bigger than the per-minute budget can never pass.
            raise RuntimeError(
                f"Prompt of ~{tokens} tokens exceeds the TPM budget ({self.tpm}). "
                "Shorten the context (compress logs, send only the failing module).")
        waited = 0.0
        while True:
            with self._lock:
                now = time.monotonic()
                while self._req and now - self._req[0] > 60:
                    self._req.popleft()
                while self._tok and now - self._tok[0][0] > 60:
                    self._tok.popleft()
                used_tok = sum(t for _, t in self._tok)
                if len(self._req) < self.rpm and used_tok + tokens <= self.tpm:
                    self._req.append(now)
                    self._tok.append((now, tokens))
                    self._bump_day()
                    return waited
                # time until the oldest entry leaves the window
                candidates = []
                if self._req:
                    candidates.append(self._req[0])
                if self._tok:
                    candidates.append(self._tok[0][0])
                oldest = min(candidates) if candidates else now
                sleep_for = max(0.5, 60 - (now - oldest) + 0.1)
            time.sleep(sleep_for)
            waited += sleep_for
