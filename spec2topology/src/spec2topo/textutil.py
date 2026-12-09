"""Parsing LLM answers and compressing tool logs.

We ask every agent for a fixed answer format (a ```json block and/or fenced
code blocks tagged with ``file=<name>``) and parse it defensively: small
open models add prose, forget closing fences or wrap JSON in fences.
"""
from __future__ import annotations

import json
import re

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*(?:file\s*=\s*([^\s`]+))?[ \t]*\n(.*?)```", re.S)
_OPEN_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[ \t]*(?:file\s*=\s*(\S+))?[ \t]*\n(.*)$", re.S)


def extract_code_blocks(text: str) -> list[tuple[str, str | None, str]]:
    """Return ``[(lang, filename_or_None, code)]`` for every fenced block."""
    out = [(m.group(1).lower(), m.group(2), m.group(3).rstrip() + "\n") for m in _FENCE.finditer(text)]
    # An unterminated last fence (model hit max tokens) is still worth keeping.
    tail_start = 0
    for m in _FENCE.finditer(text):
        tail_start = m.end()
    m = _OPEN_FENCE.search(text, tail_start)
    if m and "```" not in m.group(3):
        out.append((m.group(1).lower(), m.group(2), m.group(3).rstrip() + "\n"))
    return out


def files_from_answer(text: str) -> dict[str, str]:
    """Map ``file=<name>`` fenced blocks to their content."""
    return {fn.split("/")[-1]: code for _, fn, code in extract_code_blocks(text) if fn}


def pick_code(text: str, *, filename: str | None = None, langs: tuple[str, ...] = ()) -> str | None:
    blocks = extract_code_blocks(text)
    if filename:
        for _, fn, code in blocks:
            if fn and fn.split("/")[-1] == filename:
                return code
    for lang, fn, code in blocks:
        if lang in langs:
            return code
    return None


def extract_json(text: str):
    """Return the first JSON object found in the text (fenced or bare)."""
    for lang, fn, code in extract_code_blocks(text):
        if lang in ("json", "") and not fn:
            try:
                return json.loads(code)
            except json.JSONDecodeError:
                pass
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError("no valid JSON object found in the model answer")


_IMPORTANT = re.compile(r"error|warning|fail|singular|converge|timestep|abort|fatal|unknown|undefined|"
                        r"not found|traceback|exception|=", re.I)


def compress_log(log: str, max_lines: int = 50, max_chars: int = 3000) -> str:
    """Keep the lines a debugger needs (errors, warnings, measurements) plus a short tail.

    The free Gemma 4 tier caps input at roughly 16k tokens per minute, so a
    full simulator log can never be pasted into a prompt.
    """
    lines = [l.rstrip() for l in log.splitlines() if l.strip()]
    keep, seen = [], set()
    for l in lines:
        if _IMPORTANT.search(l) and l not in seen:
            keep.append(l)
            seen.add(l)
    tail = [l for l in lines[-8:] if l not in seen]
    out = keep[: max(0, max_lines - len(tail))] + tail
    s = "\n".join(out)
    return s if len(s) <= max_chars else s[: max_chars // 2] + "\n...[truncated]...\n" + s[-max_chars // 2:]
